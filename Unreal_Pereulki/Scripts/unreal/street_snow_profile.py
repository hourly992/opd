"""Find mapped curb edges and build conforming snow in static-mesh tiles."""

from collections import Counter, defaultdict
from math import ceil, cos, dist, floor, hypot, pi, sin
from pathlib import Path
import argparse
import gzip
import json

from courtyard5_curb_profile import RUNS, blend, smooth, unit
from transfer_format import MeshData, matrix, read_json, transform_point


MATERIALS = {
    "lawn": {"Lawn ground", "Court 7 island autumn", "Playground lawn autumn", "Raised lawn ground",
             "SoilAggregate", "Mulch", "PlaygroundCompactedSoil"},
    "walk": {"RedGreyRunningBond", "PhotoRedRunningBond", "ReferenceRedPaving", "ReferenceFootpathAsphalt",
             "Path", "RoadVergeSurface", "Court 7 · southwest access"},
    "road": {"ReferenceAsphalt", "ReferenceServiceAsphalt", "Court 7 · southeast access",
             "MappedParkingAsphalt", "AsphaltArris"},
    "curb": {"ReferenceKerbstone", "CopingMortar", "CopingBlocksAlternate", "CopingBlocks",
             "RedBrownCoping", "DarkRedRetainingBrick", "VergeBlueEdge"},
}
KIND = {name: kind for kind, names in MATERIALS.items() for name in names}

TILE_SIZE = 51.2
INDEX_CELL = 2
PILOT_SEGMENTS = tuple(
    (a, b) for _, points, loop in RUNS for a, b in zip(points, points[1:] + (points[:1] if loop else ()))
)


def segment_distance(x, y, a, b):
    ux, uy = b[0] - a[0], b[1] - a[1]
    t = min(1, max(0, ((x - a[0]) * ux + (y - a[1]) * uy) / (ux * ux + uy * uy)))
    return hypot(x - a[0] - ux * t, y - a[1] - uy * t)


class Survey:
    def __init__(self, transfer, material_kinds=KIND):
        schema = read_json(transfer / "Data/street.json")
        self.source_hash = schema["sourceSceneSha256"]
        layers = read_json(transfer / "Data/materials.json")["materials"]
        kinds = {item["id"]: material_kinds.get(item["name"]) for item in layers}
        meshes = {item["id"]: item for item in schema["meshes"]}
        self.slots = []
        self.grid = defaultdict(list)
        self.curb_lines = set()
        for row in schema["instances"]:
            if not (row["active"] and row["enabled"] and not row["forceRenderingOff"] and row["lodLevel"] <= 0):
                continue
            entry = meshes[row["mesh"]]
            picked = [(i, kinds.get(name)) for i, name in enumerate(row["materials"])
                      if i < len(entry["submeshes"]) and entry["submeshes"][i]["indexCount"] and kinds.get(name)]
            if not picked:
                continue
            data = MeshData(entry, transfer / entry["file"])
            transform = matrix(row["matrix"])
            points = []
            for point in data.vertices:
                ux, uy, uz = transform_point(transform, point)
                points.append((uz, ux, uy))
            for i, kind in picked:
                topology, indices = data.submeshes[i]
                if topology != "Triangles":
                    continue
                self.slots.append((row["id"], i, kind, row["name"]))
                for ia, ib, ic in zip(indices[::3], indices[1::3], indices[2::3]):
                    self.index_triangle(points[ia], points[ib], points[ic], kind)

    def index_triangle(self, a, b, c, kind):
        ux, uy, uz = (j - i for i, j in zip(a, b))
        vx, vy, vz = (j - i for i, j in zip(a, c))
        det = ux * vy - vx * uy
        if abs(det) < 1e-7 or hypot(uy * vz - vy * uz, uz * vx - vz * ux) > abs(det) * 1.6:
            return
        layer = 0 if kind == "lawn" else 1 if kind == "walk" else 2 if kind == "road" else 3
        entry = (a, ux, uy, uz, vx, vy, vz, 1 / det, layer)
        for i in range(floor(min(a[0], b[0], c[0]) / INDEX_CELL), floor(max(a[0], b[0], c[0]) / INDEX_CELL) + 1):
            for j in range(floor(min(a[1], b[1], c[1]) / INDEX_CELL), floor(max(a[1], b[1], c[1]) / INDEX_CELL) + 1):
                self.grid[i, j].append(entry)
        if kind == "curb":
            for u, v in ((a, b), (b, c), (c, a)):
                length = dist(u[:2], v[:2])
                if .16 <= length <= 36 and abs(u[2] - v[2]) < .23 * length:
                    self.curb_lines.add(tuple(sorted(tuple(round(k, 3) for k in point) for point in (u, v))))

    def heights(self, x, y):
        result = [-1000.] * 4
        for a, ux, uy, uz, vx, vy, vz, inverse, layer in self.grid.get((floor(x / INDEX_CELL), floor(y / INDEX_CELL)), ()):
            dx, dy = x - a[0], y - a[1]
            s, t = (dx * vy - dy * vx) * inverse, (ux * dy - uy * dx) * inverse
            if min(s, t) >= -1e-5 and s + t <= 1.00001:
                z = a[2] + s * uz + t * vz
                result[layer] = max(result[layer], z)
        return result


def station(survey, x, y, z, nx, ny):
    if any(segment_distance(x, y, a, b) < 1.28 for a, b in PILOT_SEGMENTS):
        return None

    def at(d):
        return survey.heights(x + nx * d, y + ny * d)

    inset = at(-.075)
    rim = at(.055)
    if inset[3] > z - .035 or not z - .11 < rim[3] < z + .07:
        return None
    lawn = next((trial[0] for d in (-.18, -.32, -.48, -.63)
                 if (trial := at(d))[0] > -100 and trial[0] >= max(trial[1:3]) - .012), -1000)
    if not z - .28 < lawn <= z + .04:
        return None
    front = .055
    for d in (.12, .19, .26, .34, .43, .52, .61):
        if at(d)[3] < z - .055:
            low, high = front, d
            for _ in range(4):
                midpoint = (low + high) * .5
                if at(midpoint)[3] >= z - .055:
                    low = midpoint
                else:
                    high = midpoint
            front = (low + high) * .5
            break
        front = d
    for d in (front + .16, front + .29, front + .46):
        trial = at(d)
        lane = max(trial[1:3])
        if (trial[3] < lane + .04 and z - .41 < lane < z - .045
                and trial[0] < lane + .05 and d <= .98):
            return x, y, nx, ny, z, lawn, lane, front, d, int(trial[2] > trial[1] + .003)
    return None


def find_stations(survey, sample=station):
    sampled = {}
    for a, b in sorted(survey.curb_lines):
        length = dist(a[:2], b[:2])
        dx, dy = unit(b[0] - a[0], b[1] - a[1])
        count = ceil(length / .18)
        for i in range(count):
            t = (i + .5) / count
            x, y, z = (blend(u, v, t) for u, v in zip(a, b))
            key = round(x / .135), round(y / .135)
            if key in sampled:
                continue
            for side in (-1, 1):
                result = sample(survey, x, y, z, -dy * side, dx * side)
                if result:
                    sampled[key] = (*result, length / count)
                    break
    return list(sampled.values())


def connected_runs(stations):
    spacing = .32
    bins = defaultdict(list)
    for index, (x, y, *_) in enumerate(stations):
        bins[floor(x / spacing), floor(y / spacing)].append(index)
    links = []
    for index, (x, y, nx, ny, z, *_) in enumerate(stations):
        cell = floor(x / spacing), floor(y / spacing)
        candidate = [None, None]
        closest = [1., 1.]
        for i in range(cell[0] - 1, cell[0] + 2):
            for j in range(cell[1] - 1, cell[1] + 2):
                for k in bins[i, j]:
                    if k == index:
                        continue
                    tx, ty, mx, my, tz, *_ = stations[k]
                    dx, dy = tx - x, ty - y
                    along = dx * ny - dy * nx
                    across = dx * nx + dy * ny
                    if not (.052 < abs(along) <= .308 and abs(tz - z) < .038 and nx * mx + ny * my > .79
                            and abs(across) < min(.105, .024 + .41 * abs(along))):
                        continue
                    side = int(along > 0)
                    score = abs(along) + 2.4 * abs(across) + .055 * (1 - nx * mx - ny * my)
                    if score < closest[side]:
                        candidate[side], closest[side] = k, score
        links.append(candidate)
    successors = [n if n is not None and links[n][0] == i else None for i, (_, n) in enumerate(links)]
    predecessors = {k for k in successors if k is not None}
    visited = set()
    starts = [i for i in range(len(stations)) if i not in predecessors]
    for start in (*starts, *range(len(stations))):
        if start in visited:
            continue
        chain = []
        node = start
        while node is not None and node not in visited:
            visited.add(node)
            chain.append(stations[node])
            node = successors[node]
        if len(chain) >= 3:
            loop = node == start
            distance = sum(dist(a[:2], b[:2]) for a, b in zip(chain, chain[1:]))
            if distance >= .61:
                yield chain, loop


def resample(chain, loop):
    # Keep the ends and corners. Straight sections need fewer longitudinal rows.
    retained = [chain[0]]
    for point in chain[1:-1]:
        prev = retained[-1]
        if dist(prev[:2], point[:2]) >= .35 or prev[2] * point[2] + prev[3] * point[3] < .992:
            retained.append(point)
    if not loop or dist(chain[-1][:2], retained[0][:2]) >= .12:
        retained.append(chain[-1])
    if len(retained) < 3 and loop:
        return chain
    return retained


def fitted_row(survey, anchor, end_weight):
    x, y, nx, ny, top, lawn, lane, front, drift, depth, width, toe, *_ = anchor
    crest = top + depth
    at_boundary = max(top + depth * .55, crest + drift * .017)
    foot = blend(lane + .021, top + depth * .47, smooth(-.018, .141, depth))
    offsets = [-width, -.81 * width, -.59 * width, -.33 * width, -.10 * width,
               0., .25 * front, .52 * front, .80 * front, front, front + toe * .16,
               front + toe * .37, front + toe * .60, front + toe * .80, front + toe]
    row = []
    for d in offsets:
        px, py = x + nx * d, y + ny * d
        lawn_at, walk_at, road_at, curb_at = survey.heights(px, py)
        lane_at = max(walk_at, road_at)
        if d < 0.:
            t = 1 + d / width
            support = lawn_at if lawn_at > -100 else lawn
            height = support + (.022 + .067 * drift) * sin(pi * t) ** 4
            height = blend(height, at_boundary, smooth(.50, 1., t))
            side, flatten, dirt = 0., smooth(.15, .62, t), .018 * smooth(.75, 1., t)
        elif d <= front:
            t = d / front
            support = curb_at if curb_at > -100 else top
            height = (blend(at_boundary, crest, smooth(0, .52, t)) if t <= .52
                      else blend(crest, foot, smooth(.52, 1., t)))
            side, flatten, dirt = .28 * smooth(.5, 1., t), 1., .037
        else:
            t = (d - front) / toe
            support = lane_at if lane_at > -100 else lane
            height = support + max(0, foot - support) * (1 - smooth(0, 1., t)) ** 1.70
            height += .012 * sin(pi * t) ** 4
            side, flatten, dirt = blend(.28, 1., smooth(0, .79, t)), 1 - smooth(.48, .88, t), .051 * sin(pi * t)
        if lane_at > top + .035 or lawn_at > top + .095:
            height = max(lawn_at, lane_at, curb_at) - .006
        relief = .004 * sin(px * 16.8 + py * 8.7) * sin(py * 19.4 - px * 4.3) * flatten
        burial = .003 + .004 * (1 - flatten)
        z = blend(max(support, curb_at) - burial, height + relief - burial * (1 - flatten), end_weight)
        row.append(((px, py, z), (side, flatten * end_weight, dirt * end_weight, 1.0)))
    return row


def run_geometry(survey, run, loop, threshold):
    sections = list(resample(run, loop))
    length = 0.
    steps = [0.]
    for a, b in zip(sections, sections[1:]):
        length += dist(a[:2], b[:2])
        steps.append(length)
    length += dist(sections[-1][:2], sections[0][:2]) if loop else 0.
    rows = []
    covered = 0.
    for i, (a, step) in enumerate(zip(sections, steps)):
        x, y, nx, ny, top, lawn, lane, front, lane_at, road, _ = a
        depth = min(.17, max(-.055, .012 + .19 * (uneven(x, y) - threshold)))
        drift = smooth(-.04, .15, depth)
        lump = sin(x * .89 + y * .73)
        width = .44 + .25 * drift + .074 * lump
        toe = max(lane_at - front + .045, (.24 if road else .41) + (.17 if road else .28) * drift + .035 * lump)
        weight = 1. if loop else smooth(0., .24, min(step, length - step))
        row = fitted_row(survey, (x, y, nx, ny, top, lawn, lane, front, drift, depth, width, toe), weight)
        crest, _ = row[7]
        if crest[2] >= max(top, survey.heights(*crest[:2])[3]) + .006:
            prev = steps[i - 1] if i else steps[-1] - length if loop else step
            after = steps[i + 1] if i + 1 < len(steps) else length
            covered += (after - prev) * .5
        rows.append(row)
    return rows, length, covered


def assign_tiles(sections):
    tiles = defaultdict(lambda: {"points": [], "colors": [], "normals": [], "triangles": [], "index": {}})
    invalid = 0
    for run_index, (rows, loop) in enumerate(sections):
        rows_count, width = len(rows), len(rows[0])
        normals = []
        for i, row in enumerate(rows):
            previous = rows[(i-1) % rows_count] if loop or i else row
            following = rows[(i+1) % rows_count] if loop or i + 1 < rows_count else row
            vectors = []
            for j, (point, rgba) in enumerate(row):
                u = [b - a for a, b in zip(previous[j][0], following[j][0])]
                v = [b - a for a, b in zip(row[max(0, j - 1)][0], row[min(width - 1, j + 1)][0])]
                blend_edge = smooth(0, .87, rgba[1])
                a = (u[1] * v[2] - u[2] * v[1]) * blend_edge
                b = (u[2] * v[0] - u[0] * v[2]) * blend_edge
                c = max(.00001, u[0] * v[1] - u[1] * v[0])
                magnitude = (a*a + b*b + c*c) ** .5
                vectors.append((a/magnitude, b/magnitude, c/magnitude))
            normals.append(vectors)
        for i in range(rows_count if loop else rows_count - 1):
            nxt = (i + 1) % rows_count
            for j in range(width - 1):
                quad = ((i, j), (i, j+1), (nxt, j), (nxt, j+1))
                for tri in ((quad[0], quad[1], quad[2]), (quad[1], quad[3], quad[2])):
                    a, b, c = (rows[r][k][0] for r, k in tri)
                    area = (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])
                    if area >= -.000009:
                        invalid += 1
                        continue
                    key = floor((a[0]+b[0]+c[0]) / (3*TILE_SIZE)), floor((a[1]+b[1]+c[1]) / (3*TILE_SIZE))
                    tile = tiles[key]
                    indices = []
                    for r, k in tri:
                        row_key = run_index, r, k
                        index = tile["index"].get(row_key)
                        if index is None:
                            index = len(tile["points"])
                            tile["index"][row_key] = index
                            point, rgba = rows[r][k]
                            tile["points"].append((point[0]-key[0]*TILE_SIZE, point[1]-key[1]*TILE_SIZE, point[2]))
                            tile["colors"].append(rgba)
                            tile["normals"].append(normals[r][k])
                        indices.append(index)
                    tile["triangles"].append(indices)
    result = []
    for key, data in sorted(tiles.items()):
        data.pop("index")
        data["origin"] = (key[0]*TILE_SIZE, key[1]*TILE_SIZE, 0.)
        data["tile"] = key
        result.append(data)
    return result, invalid


def uneven(x, y):
    return .55 * sin(x * .64 + y * .42) + .30 * cos(x * .37 - y * 1.10) + .15 * sin(y * 1.77 + x * 1.31)


def prepare(transfer, output):
    survey = Survey(transfer)
    print(f"Ground slots={len(survey.slots)}, surveyed curb edges={len(survey.curb_lines)}", flush=True)
    measured = find_stations(survey)
    runs = list(connected_runs(measured))
    print(f"Eligible curb samples={len(measured)}, connected runs={len(runs)}", flush=True)
    if len(runs) < 50:
        raise RuntimeError("Too few continuous curb sections found")
    station_length = sum(item[-1] for item in measured)
    baked = [(run, loop) for run, loop in runs]
    sampled = sorted(uneven(x, y) for run, loop in runs for x, y, *_ in run)
    percentile = .24
    for _ in range(3):
        threshold = sampled[round(len(sampled)*percentile)]
        meshes, length, covered = [], 0., 0.
        for run, loop in baked:
            rows, span, wrap = run_geometry(survey, run, loop, threshold)
            meshes.append((rows, loop))
            length += span
            covered += wrap
        fraction = covered / length
        print(f"Aligned ribbons: {length:.0f} m (survey {station_length:.0f} m), cover {fraction:.1%}", flush=True)
        if abs(fraction-.70) <= .025:
            break
        percentile = min(.48, max(.03, percentile + fraction - .70))
    tiles, folded = assign_tiles(meshes)
    report = {
        "source_scene_sha256": survey.source_hash, "slots": survey.slots,
        "candidates": len(survey.curb_lines), "eligible_stations": len(measured),
        "fraction_partly_covered": fraction, "length_m": length, "covered_length_m": covered,
        "connected_runs": len(runs), "discarded_folded_triangles": folded,
        "surveyed_material_slots": dict(Counter(row[2] for row in survey.slots)),
        "vertices": sum(len(tile["points"]) for tile in tiles),
        "triangles": sum(len(tile["triangles"]) for tile in tiles),
        "tiles": [tile["tile"] for tile in tiles],
    }
    output.mkdir(parents=True, exist_ok=True)
    for tile in tiles:
        x, y = tile["tile"]
        with gzip.open(output / f"{x}_{y}.json.gz", "wt", encoding="utf-8", compresslevel=4) as stream:
            json.dump(tile, stream, separators=(",", ":"))
    (output / "Survey.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print({k: v for k, v in report.items() if k not in ("slots", "tiles")}, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transfer", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    prepare(args.transfer, args.output)
