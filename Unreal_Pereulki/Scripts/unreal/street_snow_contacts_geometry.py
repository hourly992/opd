"""Fit the surveyed Street snow edges and the bases of its existing snow scans."""

import argparse
from collections import defaultdict
import gzip
import json
from math import ceil, cos, dist, floor, hypot, radians, sin
from pathlib import Path

from courtyard5_curb_profile import blend, smooth
from house5_snow_banks import interpolate, projected_triangle
from house5_snow_join_geometry import inside, normals
from street_snow_profile import Survey, TILE_SIZE, assign_tiles, connected_runs, find_stations
from transfer_format import read_json


EXPORT = "StreetSnowContacts"
# The approved, hand-fitted House 5 meshes and their immediate transitions.
HOUSE5 = (-3.0, 4.0, 40.55, 43.8)
EPS = .008


def load_gzip(path):
    with gzip.open(path, "rt", encoding="utf-8") as file:
        return json.load(file)


def save_gzip(path, value):
    with gzip.open(path, "wt", encoding="utf-8", compresslevel=3) as file:
        json.dump(value, file, ensure_ascii=False, separators=(",", ":"))


def measured_runs(survey, output):
    cache = output / "Surveyed-Runs.json.gz"
    if cache.exists():
        measured = load_gzip(cache)
        if measured["source"] == survey.source_hash:
            return measured
    stations = find_stations(survey)
    measured = {"source": survey.source_hash, "stations": len(stations),
                "runs": list(connected_runs(stations))}
    save_gzip(cache, measured)
    return measured


def paved_station(survey, x, y, z, nx, ny):
    """Find raised curbs with paving on both sides, including the main road."""
    if not .075 < z <= .48 or inside(x, y, HOUSE5, margin=1.0):
        return None

    def at(offset):
        return survey.heights(x + nx * offset, y + ny * offset)

    near, top = at(-.074), at(.050)
    if near[3] > z - .039 or not z - .073 < top[3] < z + .055:
        return None
    higher = at(-.23)
    back = max(higher[1:3])
    if not z - .33 < back < z + .025 or higher[0] > back + .010 or higher[3] >= z - .060:
        return None
    front = .050
    for offset in (.10, .145, .20, .28, .37, .49, .62):
        if at(offset)[3] < z - .047:
            low, high = front, offset
            for _ in range(4):
                middle = (low + high) * .5
                if at(middle)[3] < z - .047:
                    high = middle
                else:
                    low = middle
            front = (high + low) * .5
            break
        front = offset
    else:
        return None
    for offset in (front + .132, front + .255, front + .356):
        hit = at(offset)
        path = max(hit[1:3])
        genuine = (z - .44 < path < z - .042 and hit[0] < path + .010 and hit[3] < path + .035)
        if not genuine:
            continue
        # Both sides of the same slab can be surveyed. Prefer the side facing the
        # traffic lane or the lower pavement so the cap gets a single ridge.
        walk_to_road = hit[2] > hit[1] + .003 and higher[1] >= higher[2] - .003
        road_to_walk = higher[2] > higher[1] + .003 and hit[1] >= hit[2] - .003
        prefer_lower = path < back - .011
        equal_tie = abs(path - back) <= .011 and (nx > .08 or (abs(nx) <= .08 and ny > 0.))
        if walk_to_road or (not road_to_walk and (prefer_lower or equal_tie)):
            return x, y, nx, ny, z, back, path, front, offset, int(hit[2] > hit[1] + .003)
    return None


def paved_runs(survey, output):
    cache = output / "Paved-Runs.json.gz"
    if cache.exists():
        measured = load_gzip(cache)
        if measured["source"] == survey.source_hash:
            return measured["runs"]
    stations = find_stations(survey, paved_station)
    runs = list(connected_runs(stations))
    save_gzip(cache, {"source": survey.source_hash, "runs": runs})
    return runs


def remaining_runs(survey, output, known):
    """Cover curb breaks where pavement and lawn overlap on the original map."""
    cache = output / "Offset-Curb-Runs.json.gz"
    if cache.exists():
        measured = load_gzip(cache)
        if measured["source"] == survey.source_hash:
            return measured["runs"]
    cell = .45
    anchored = defaultdict(list)
    for chain, _ in known:
        for x, y, nx, ny, *_ in chain:
            anchored[floor(x / cell), floor(y / cell)].append((x, y, nx, ny))

    def sample(surface, x, y, z, nx, ny):
        if not .080 < z <= .48 or inside(x, y, HOUSE5, margin=1.):
            return None

        def at(offset):
            return surface.heights(x + nx * offset, y + ny * offset)

        # A visible edge can be inset from the nearest triangle edge. Find its
        # actual start before testing the adjoining ground on both sides.
        center = next((shift for shift in (0., -.044, .044, -.084, .084, -.127)
                       if at(shift - .063)[3] <= z - .039 and
                       z - .078 < at(shift + .049)[3] < z + .051), None)
        if center is None:
            return None
        x += center * nx
        y += center * ny
        # A nearby parallel anchor already shapes this face. Check both axes
        # independently so a neighboring curb or a perpendicular branch stays eligible.
        ix, iy = floor(x / cell), floor(y / cell)
        for i in range(ix - 1, ix + 2):
            for j in range(iy - 1, iy + 2):
                for ax, ay, ux, uy in anchored.get((i, j), ()):
                    dx, dy = ax - x, ay - y
                    if (nx * ux + ny * uy > .82 and abs(dx * ny - dy * nx) < .31 and
                            abs(dx * nx + dy * ny) < .21):
                        return None
        back = next((max(hit[:3]) for offset in (-.13, -.23, -.36, -.51)
                     if (hit := at(offset))[3] < z - .047 and z - .38 < max(hit[:3]) < z + .069), -1000.)
        if back < -100:
            return None
        front = next((d - .037 for d in (.115, .19, .27, .35, .43, .52, .64)
                      if at(d)[3] < z - .049), 0.)
        if not front:
            return None
        for d in (front + .13, front + .24, front + .34):
            hit = at(d)
            path = max(hit[:3])
            if not (z - .36 < path < z - .044 and hit[3] < path + .028):
                continue
            road = hit[2] >= max(hit[0], hit[1]) - .014
            if path < back + .018 and (road or path < back - .010 or nx > .08 or
                                       (abs(nx) <= .08 and ny > 0.)):
                return x, y, nx, ny, z, back, path, front, d, int(road)
        return None

    stations = {}
    for row in find_stations(survey, sample):
        stations.setdefault((round(row[0] / .14), round(row[1] / .14)), row)
    runs = list(connected_runs(list(stations.values())))
    save_gzip(cache, {"source": survey.source_hash, "runs": runs})
    return runs


def limit_to_street(chain, loop):
    """Keep authored discontinuities and leave the accepted courtyard in place."""
    visible = [not inside(*row[:2], HOUSE5, margin=.48) for row in chain]
    if all(visible):
        yield chain, loop
        return
    if loop:
        i = visible.index(False)
        chain = chain[i:] + chain[:i]
        visible = visible[i:] + visible[:i]
    run = []
    for row, keep in zip(chain, visible):
        if keep:
            run.append(row)
        else:
            if len(run) > 1:
                yield run, False
            run = []
    if len(run) > 1:
        yield run, False


def sample_run(chain, loop):
    kept = [chain[0]]
    for row in chain[1:-1]:
        prior = kept[-1]
        if dist(row[:2], prior[:2]) >= .24 or row[2] * prior[2] + row[3] * prior[3] < .997:
            kept.append(row)
    if not loop or dist(chain[-1][:2], kept[0][:2]) >= .09:
        kept.append(chain[-1])
    return kept if len(kept) >= 3 or not loop else chain


def paving_weight(heights, fallback):
    lawn, walk, road, _ = heights
    paving = max(walk, road)
    if max(lawn, paving) <= -100.:
        return fallback
    return float(paving >= lawn - .006)


def snow_section(survey, station, s, length, loop, index, paved):
    x, y, nx, ny, top, lawn, path, front, lane_at, road, _ = station

    def at(offset):
        return survey.heights(x + nx * offset, y + ny * offset)

    # Refine the upper lip independently of the wider supporting face.
    low, high = max(.035, front - .05), front + .044
    if at(low)[3] > top - .052 > at(high)[3]:
        for _ in range(5):
            middle = (low + high) * .5
            if at(middle)[3] > top - .052:
                low = middle
            else:
                high = middle
        front = (low + high) * .5
    front = max(.066, front)
    rim_support = at(front - .010)[3]
    rim_top = min(top + .020, max(top - .048, rim_support))

    # Broad drifts and irregular short overflows give the curb intermittent cover.
    phase = x * .19 + y * .21 + index * .372
    drift = .55 * sin(x * .74 + y * .33) + .28 * cos(y * .85 - x * .48) + .17 * sin(phase * 2.9)
    pulse = cos(s * 4.20 + phase + .82 * sin(s * .92 + phase))
    runout = 1. if loop else smooth(0., min(.29, length * .25), min(s, length - s))
    spill = max(smooth(.34, .70, drift), smooth(.69, .974, pulse))
    lip_z = blend(rim_top - (.023 + .009 * drift), rim_top + .037 + .022 * drift, spill)
    lip_z = max(lip_z, path + .042)
    crown = top + .027 + .022 * (.5 + .5 * drift)
    inner = .44 + .095 * drift
    outer = max(lane_at - front + .045, (.37 if road else .49) + .093 * drift)
    inner_paving = 1. if paved else paving_weight(at(-inner * .74), 0.)
    outer_paving = 1. if paved else paving_weight(at(lane_at), 1.)
    rim_width = min(front * .31, .030 + .008 * drift + .006 * pulse)
    ahead = .012
    offsets = (*(-inner * value for value in (1., .78, .54, .31, .14)),
               0., .39 * front, front - rim_width * 1.23, front - rim_width * .55,
               front - .006, front + ahead,
               *(front + ahead + outer * value for value in (.13, .29, .49, .69, .86, 1.)))
    row = []
    for d in offsets:
        px, py = x + d * nx, y + d * ny
        surfaces = at(d)
        lz, wz, rz, cz = surfaces
        lane = max(wz, rz)
        ground = max(lz, lane)
        if d < 0:
            t = 1. + d / inner
            support = ground if ground > -100. else lawn
            height = blend(support - EPS, crown, smooth(0., 1., t))
            side = blend(paving_weight(surfaces, inner_paving), inner_paving, smooth(0., .70, t))
            steepness, clean = smooth(.07, .55, t), smooth(.14, .66, t)
        elif d <= front + ahead:
            edge = smooth(front - rim_width * 1.85, front + ahead, d)
            support = max(lawn, path, cz)
            height = blend(max(crown, cz + .020), lip_z, edge)
            side = blend(inner_paving, outer_paving, smooth(front * .30, front - .45 * rim_width, d))
            steepness, clean = 1., 1.
        else:
            t = (d - front - ahead) / outer
            support = lane if lane > -100. else path
            height = blend(lip_z, support - EPS, smooth(0., 1., t))
            side = blend(outer_paving, paving_weight(surfaces, outer_paving), smooth(.12, .90, t))
            steepness = 1. - smooth(.46, .97, t)
            clean = 1. - smooth(.04, .83, t)
        if ground > max(top + .048, support + .02):
            height = ground - EPS
        ripple = .0032 * sin(px * 13.8 + py * 8.6) * cos(py * 12.21 - px * 8.7) * steepness
        height = blend(support - EPS, height + ripple, runout)
        row.append(((px, py, height), (1. if paved else side, steepness * runout, clean * runout, 1.)))
    stone_edge = rim_support > -100 and rim_top - .060 < lip_z < rim_top - .004 and runout > .80
    return row, stone_edge


def build_ribbons(survey, measured, hardscape, remaining):
    sections = []
    measured_length = visible_length = paved_length = remaining_length = 0.
    chains = [(chain, loop, "lawn") for chain, loop in measured["runs"]]
    chains.extend((chain, loop, "pavement") for chain, loop in hardscape)
    chains.extend((chain, loop, "remaining") for chain, loop in remaining)
    for index, (chain, loop, kind) in enumerate(chains):
        paved = kind == "pavement"
        for sub, closed in limit_to_street(chain, loop):
            stations = sample_run(sub, closed)
            runs = [0.]
            for a, b in zip(stations, stations[1:]):
                runs.append(runs[-1] + dist(a[:2], b[:2]))
            closing = dist(stations[-1][:2], stations[0][:2]) if closed else 0.
            length = runs[-1] + closing
            if length < .26:
                continue
            rows, seen = [], []
            for station, s in zip(stations, runs):
                row, exposed = snow_section(survey, station, s, length, closed, index, paved)
                rows.append(row)
                seen.append(float(exposed))
            for i, (a, b) in enumerate(zip(runs, runs[1:])):
                visible_length += (b - a) * .5 * (seen[i] + seen[i+1])
            visible_length += closing * .5 * (seen[0] + seen[-1])
            measured_length += length
            if paved:
                paved_length += length
            elif kind == "remaining":
                remaining_length += length
            sections.append((rows, closed))
    tiles, discarded = assign_tiles(sections)
    count = sum(len(tile["triangles"]) for tile in tiles)
    if measured_length < 11000 or paved_length < 50. or visible_length < measured_length * .5 or len(tiles) < 120:
        raise RuntimeError(f"Incomplete Street curb survey: {len(tiles)} tiles, {visible_length:.1f}/{measured_length:.1f} m.")
    return tiles, {"curb_runs": len(sections), "curb_length_m": round(measured_length, 2),
                   "curb_edge_m": round(visible_length, 2), "paved_curb_m": round(paved_length, 2),
                   "remaining_curb_m": round(remaining_length, 2),
                   "curb_triangles": count,
                   "discarded_folded_triangles": discarded}


def keep_courtyard(transfer):
    source = load_gzip(transfer / "House5SnowJoin" / "Geometry.json.gz")
    protected = {}
    for label, tile in source["retained_tiles"].items():
        ox, oy, _ = tile["origin"]
        def retained(face):
            x = sum(tile["points"][i][0] for i in face) / 3. + ox
            y = sum(tile["points"][i][1] for i in face) / 3. + oy
            return inside(x, y, HOUSE5, margin=.47)
        faces = [face for face in tile["triangles"] if retained(face)]
        if not faces:
            continue
        order = sorted({i for face in faces for i in face})
        remap = {i: j for j, i in enumerate(order)}
        data = {key: [tile[key][i] for i in order] for key in ("points", "colors", "normals")}
        data.update(triangles=[tuple(remap[i] for i in face) for face in faces],
                    origin=tile["origin"], tile=tile["tile"])
        protected[label] = data
    return protected


def scan_samples(scan, step, padding):
    """Sample the original scan from above once. Reuse its shape at every placement."""
    a, b = scan["bounds"]
    cols = list(range(floor((a[0] - padding) / step), ceil((b[0] + padding) / step) + 1))
    rows = list(range(floor((a[1] - padding) / step), ceil((b[1] + padding) / step) + 1))
    samples = {}
    for i, j, k in scan["triangles"]:
        corners = [scan["points"][id] for id in (i, j, k)]
        triangle = projected_triangle(*corners)
        if triangle is None:
            continue
        xs, ys, _ = zip(*corners)
        for cy in range(ceil(min(ys) / step - 1.e-6), floor(max(ys) / step + 1.e-6) + 1):
            for cx in range(ceil(min(xs) / step - 1.e-6), floor(max(xs) / step + 1.e-6) + 1):
                hit = interpolate(triangle, cx * step, cy * step)
                if hit is not None:
                    samples[cx, cy] = max(hit, samples.get((cx, cy), -10.))
    return cols, rows, samples


def shaped_deposit(survey, station, profile, step, side):
    """Extend the low contour continuously and bury the snow apron in its receiver."""
    cols, rows, heights = profile
    cx, cy, cz = station["location"]
    sx, sy, sz = station["scale"]
    theta = radians(station["yaw"])
    co, sn = cos(theta), sin(theta)
    bank = side == "pavement"
    reach = .26 if bank else .44
    radii = [ceil(reach / (axis * step)) for axis in (sx, sy)]
    neighbors = [(dx, dy, hypot(dx * sx * step, dy * sy * step))
                 for dx in range(-radii[0], radii[0] + 1) for dy in range(-radii[1], radii[1] + 1)
                 if 0. < hypot(dx * sx * step, dy * sy * step) < reach]
    world, support, high, raw = {}, {}, {}, {}
    lower = []
    for y in rows:
        for x in cols:
            ox, oy = x * sx * step, y * sy * step
            wx, wy = cx + ox * co - oy * sn, cy + ox * sn + oy * co
            grass, walk, road, curb = survey.heights(wx, wy)
            hard = max(walk, road)
            floor_z = max(grass, hard)
            if floor_z < -100:
                floor_z = cz + (.026 if bank else .054)
            world[x, y] = (wx, wy)
            support[x, y] = floor_z
            surface = cz + heights[x, y] * sz if (x, y) in heights else floor_z
            raw[x, y] = max(0., surface - floor_z)
            high[x, y] = max(0., surface - max(floor_z, curb if bank else floor_z))
            if (bank and (hard < grass - .012 or curb > floor_z + .05)) or (not bank and hard > grass + .008):
                lower.append((x, y))
    for cell in lower:
        # A soft skirt may touch a different surface, but do not dump snow across a lane or over the curb.
        high[cell] *= .10

    depths, points, weights = {}, {}, {}
    for (x, y), z in support.items():
        natural = high[x, y]
        spread = max(((.065 if bank else .116) * smooth(.026, .18 if bank else .29,
                     high.get((x+dx, y+dy), 0.)) * (1.-smooth(.028, reach, distance))
                      for dx, dy, distance in neighbors), default=0.)
        # Smooth max rounds the join where the scan shoulder meets the apron.
        amount = max(natural, spread)
        rounding = max(0., .018 - abs(natural - spread)) ** 2 / .072
        amount += rounding * smooth(.0, .018, amount)
        depths[x, y] = amount
        px, py = world[x, y]
        points[x, y] = (px, py, z + amount - EPS * (1. - smooth(.012, .12, amount)))
        weights[x, y] = smooth(.011, .063, amount)
    vertices, faces, flatten, colors = [], [], [], []
    indices = {}
    for y in rows[:-1]:
        for x in cols[:-1]:
            quad = ((x, y), (x, y+1), (x+1, y), (x+1, y+1))
            if max(depths[cell] for cell in quad) <= .003:
                continue
            ids = []
            for cell in quad:
                if cell not in indices:
                    indices[cell] = len(vertices)
                    vertices.append(points[cell])
                    flatten.append(weights[cell])
                    # Near the buried rim the exact adjoining snow maps supply the surface.
                    color_weight = smooth(.023, .16 if bank else .28, depths[cell])
                    colors.append((float(bank), weights[cell], color_weight, 1.))
                ids.append(indices[cell])
            a, b, c, d = ids
            faces.extend(((a, b, c), (b, d, c)))
    if not faces or max(high.values()) < .06:
        raise RuntimeError(f"No supported snow scan at {station['location']}")
    if any(depths[x, y] > .007 for x, y in depths if x in (cols[0], cols[-1]) or y in (rows[0], rows[-1])):
        raise RuntimeError(f"Unburied snow scan perimeter at {station['location']}")
    return vertices, faces, normals(vertices, faces, flatten), colors, max(raw.values()), max(high.values())


def build_deposits(survey, transfer, output):
    directory = transfer / "StreetSnowScans"
    layout = read_json(directory / "Placement.json")
    if layout["source_scene_sha256"] != survey.source_hash:
        raise RuntimeError("The editable snow scans are for a different Street map.")
    records = {}
    for label, kind, scan, step, pad in (("lawn", "piles", "SnowPile", .15, 1.52),
                                        ("pavement", "embankments", "SnowEmbankment", .17, .61)):
        shape = scan_samples(read_json(directory / scan / "Mesh.json"), step, pad)
        buckets = defaultdict(lambda: {"points": [], "triangles": [], "normals": [], "colors": [], "pieces": 0})
        placements = []
        largest_loss = 0.
        for row in layout[kind]:
            if row.get("house5") or inside(*row["location"][:2], HOUSE5):
                continue
            vertices, faces, facing, colors, before, after = shaped_deposit(survey, row, shape, step, label)
            largest_loss = max(largest_loss, before - after)
            tile = tuple(floor(value / TILE_SIZE) for value in row["location"][:2])
            bucket = buckets[tile]
            i = len(bucket["points"])
            ox, oy = (value * TILE_SIZE for value in tile)
            bucket["points"].extend((x - ox, y - oy, z) for x, y, z in vertices)
            bucket["triangles"].extend((i+a, i+b, i+c) for a, b, c in faces)
            bucket["normals"].extend(facing)
            bucket["colors"].extend(colors)
            bucket["pieces"] += 1
            placements.append(row["location"])
        entries = []
        for (x, y), data in sorted(buckets.items()):
            name = f"deposit_{label}_{x}_{y}.json.gz"
            save_gzip(output / name, data)
            entries.append({"file": name, "tile": [x, y], "origin": [x * TILE_SIZE, y * TILE_SIZE, 0.],
                            "pieces": data["pieces"], "triangles": len(data["triangles"])})
        records[label] = {"tiles": entries, "positions": placements, "largest_peak_change_m": round(largest_loss, 4)}
        print(f"{kind}: {len(placements)} fitted scans in {len(entries)} tiles", flush=True)
    return records


def bake(transfer):
    directory = transfer / EXPORT
    directory.mkdir(exist_ok=True)
    survey = Survey(transfer)
    measured = measured_runs(survey, directory)
    hardscape = paved_runs(survey, directory)
    continuations = remaining_runs(survey, directory, measured["runs"] + hardscape)
    tiles, metrics = build_ribbons(survey, measured, hardscape, continuations)
    metadata = {"source": survey.source_hash, "metrics": metrics, "curbs": [], "protected": []}
    for kind, entries in (("curbs", tiles), ("protected", keep_courtyard(transfer).values())):
        for tile in entries:
            x, y = tile["tile"]
            name = f"{kind}_{x}_{y}.json.gz"
            save_gzip(directory / name, tile)
            metadata[kind].append({"file": name, "tile": [x, y], "origin": tile["origin"],
                                   "triangles": len(tile["triangles"])})
    print(metrics, flush=True)
    metadata["deposits"] = build_deposits(survey, transfer, directory)
    (directory / "Manifest.json").write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transfer", type=Path)
    bake(parser.parse_args().transfer)
