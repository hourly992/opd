"""Fit the opaque curb snow and the lawn pile foot to the authored Street surfaces."""

import argparse
from collections import defaultdict
import gzip
import json
from math import ceil, cos, dist, floor, hypot, pi, radians, sin
from pathlib import Path
import struct
import zlib

from courtyard5_curb_profile import HeightSurvey, ORIGIN, RUNS, Section, surveyed_stations, triangulate, wave
from house5_snow_banks import DRIFTS, interpolate, projected_triangle, smooth
from street_snow_profile import Survey, connected_runs, find_stations, segment_distance
from transfer_format import read_json, unit_vector


YARD = (-1.6, 5.4, 39.2, 42.8)
FIELD_MIN = (-9.0, -20.0)
FIELD_SPAN = 72.0
FIELD_SIZE = 1024
RIDGE_BURIAL = .012
CURB_GRID_STEP = .074


def inside(x, y, bounds=YARD, margin=0.):
    a, b, c, d = bounds
    return a - margin <= x <= c + margin and b - margin <= y <= d + margin


def ground(survey, x, y):
    lawn, walk, road, curb = survey.heights(x, y)
    return max(lawn, walk, road)


def normals(points, faces, flatten):
    result = [[0., 0., 0.] for _ in points]
    for a, b, c in faces:
        u, v, w = (j - i for i, j in zip(points[a], points[c]))
        x, y, z = (j - i for i, j in zip(points[a], points[b]))
        normal = (v * z - w * y, w * x - u * z, u * y - v * x)
        if normal[2] <= 0.:
            raise RuntimeError(f"Folded snow surface at {points[a]}")
        for index in (a, b, c):
            for axis, value in enumerate(normal):
                result[index][axis] += value
    return [unit_vector((x * weight, y * weight, z)) for (x, y, z), weight in zip(result, flatten)]


def ridge_row(survey, center, outward, top, front, lawn, path, height, shape, weight, *, loop=False):
    # The toe extends beyond the street-facing face, so it covers the cap and face together.
    inner = min(.70 if loop else .83, .55 + .15 * shape)
    outer = .52 + .18 * shape + .60 * max(0., top - path - .15)
    lip = front + .042
    crest = top + height
    shoulder = crest - .005
    offsets = (*(-inner * t for t in (1, .95, .86, .73, .58, .43, .29, .16, .08)),
               *(lip * t for t in (0, .13, .27, .42, .56, .70, .83, .94, 1)),
               *(lip + outer * t for t in (.08, .17, .27, .38, .50, .63, .76, .87, .95, 1)))
    row = []
    for distance in offsets:
        x = center[0] + distance * outward[0]
        y = center[1] + distance * outward[1]
        lz, wz, rz, cz = survey.heights(x, y)
        walk = max(wz, rz)
        if distance < 0:
            t = 1. + distance / inner
            support = lz if lz > -100. else lawn
            height_z = support + (crest - support) * smooth(.05, 1., t)
            height_z += .018 * sin(pi * t) ** 2
            taper = smooth(.04, .54, t)
        elif distance <= lip:
            t = distance / lip
            support = max(cz, lz, walk)
            height_z = max(cz + .024, crest + .012 * sin(pi * t) - .005 * t)
            taper = 1.
        else:
            t = (distance - lip) / outer
            support = walk if walk > -100. else path
            height_z = support + (shoulder - support) * (1. - smooth(0., 1., t))
            taper = 1. - smooth(.46, .97, t)
        # The joins are buried in the supporting triangles. Their visible slope converges to the ground.
        taper *= weight
        ripple = (.0044 * sin(x * 13.90 + y * 17.11) * cos(x * 7.25 - y * 11.84)) * taper
        height_z = support - RIDGE_BURIAL + (height_z - support + RIDGE_BURIAL * taper) * weight + ripple
        row.append(((x, y, height_z), taper))
    return row


def add_run(data, rows, loop=False):
    width = len(rows[0])
    start = len(data["points"])
    data["triangles"].extend(triangulate(start, len(rows), width, loop))
    for row in rows:
        for point, weight in row:
            data["points"].append(point)
            data["flatten"].append(weight)


def sampled_profile(data):
    profile = {}
    step = CURB_GRID_STEP
    for face in data["triangles"]:
        corners = [data["points"][index] for index in face]
        triangle = projected_triangle(*corners)
        if not triangle:
            raise RuntimeError(f"Invalid measured curb loft near {corners[0]}")
        xs, ys, _ = zip(*corners)
        for y in range(ceil(min(ys) / step - 1.e-6), floor(max(ys) / step + 1.e-6) + 1):
            for x in range(ceil(min(xs) / step - 1.e-6), floor(max(xs) / step + 1.e-6) + 1):
                elevation = interpolate(triangle, x * step, y * step)
                if elevation is not None:
                    profile[x, y] = max(elevation, profile.get((x, y), -1000.))
    return profile


def exposed_caps(survey, profile):
    step = CURB_GRID_STEP
    caps = {}
    scanned = set()
    a0, b0, a1, b1 = YARD
    for a, b in survey.curb_lines:
        lo_x, hi_x = max(a0, min(a[0], b[0]) - .10), min(a1, max(a[0], b[0]) + .10)
        lo_y, hi_y = max(b0, min(a[1], b[1]) - .10), min(b1, max(a[1], b[1]) + .10)
        for y in range(ceil(lo_y / step), floor(hi_y / step) + 1):
            for x in range(ceil(lo_x / step), floor(hi_x / step) + 1):
                cell = (x, y)
                if cell in scanned:
                    continue
                scanned.add(cell)
                lawn, walk, road, curb = survey.heights(x * step, y * step)
                lane = max(walk, road)
                # Require an actual raised curb cap. Level drive crossings, steps and
                # the descending faces of distant retaining walls do not seed snow.
                if (.075 < curb < .52 and lane < curb - .055 and lawn < curb + .035 and
                    profile.get(cell, -1000.) < curb + .017):
                    caps[cell] = curb
    return caps


def weld_caps(survey, loft):
    step = CURB_GRID_STEP
    profile = sampled_profile(loft)
    caps = exposed_caps(survey, profile)
    bed = {}
    links = set()

    def support(x, y):
        cell = (x, y)
        if cell not in bed:
            bed[cell] = ground(survey, x * step, y * step)
        return bed[cell]

    # Take the upper envelope of the surveyed crest and low deposits over the
    # exposed cap. One triangulation connects their slopes through tight turns.
    rings = [(dx, dy, hypot(dx, dy) * step) for dx in range(-10, 11) for dy in range(-10, 11)
             if hypot(dx, dy) * step < .75]
    for (x, y), top in caps.items():
        wx, wy = x * step, y * step
        ripple = sin(wx * 2.7 + wy * 1.83 + .58 * sin(wy * 5.3))
        tail = .59 + .14 * ripple
        crown = top + .045 + .012 * ripple
        links.add((x, y))
        for dx, dy, radius in rings:
            if radius > tail:
                continue
            px, py = x + dx, y + dy
            surface = support(px, py)
            if surface < -100:
                continue
            z = surface - RIDGE_BURIAL + (crown - surface + RIDGE_BURIAL) * (1. - smooth(.09, tail, radius))
            point = (px, py)
            profile[point] = max(z, profile.get(point, -1000.))

    points, faces, flatten = [], [], []
    indices = {}
    quads = {(x + dx, y + dy) for x, y in profile for dx, dy in ((0, 0), (-1, 0), (0, -1), (-1, -1))}
    for x, y in sorted(quads):
        corners = ((x, y), (x, y+1), (x+1, y), (x+1, y+1))
        if not all(support(*cell) > -100 for cell in corners):
            continue
        ids = []
        for cell in corners:
            if cell not in indices:
                surface = support(*cell)
                z = profile.get(cell, surface - RIDGE_BURIAL)
                indices[cell] = len(points)
                points.append((cell[0] * step - ORIGIN[0], cell[1] * step - ORIGIN[1], z))
                flatten.append(smooth(.001, .085, z - surface))
            ids.append(indices[cell])
        a, b, c, d = ids
        faces.extend(((a, b, c), (b, d, c)))
    if not faces or not links:
        raise RuntimeError("The surveyed curb relief did not contain both fitted and exposed sections.")
    data = {"points": points, "triangles": faces, "normals": normals(points, faces, flatten),
            "colors": [(0., 0., 0., 1.)] * len(points)}
    return data, links, {cell for cell in profile if profile[cell] > support(*cell) + .008}


def survey_ridges(survey, transfer):
    pilot = HeightSurvey(transfer)
    data = {"points": [], "triangles": [], "flatten": []}
    guides = []
    runs = []
    for index, (name, points, loop) in enumerate(RUNS):
        length = sum(dist(a, b) for a, b in zip(points, points[1:] + (points[:1] if loop else ())))
        rows = []
        for s, center, outward in surveyed_stations(points, loop):
            section = Section(pilot, s, center, outward, length, loop, index * 1.71)
            shape = wave(s, length, loop, index * 1.7)
            weight = 1. if loop else smooth(0., .45, min(s, length - s))
            altitude = .041 + .037 * smooth(-.65, .70, section.raw)
            rows.append(ridge_row(survey, center, outward, section.top, section.front,
                                  section.lawn, section.path, altitude, shape, weight, loop=loop))
        add_run(data, rows, loop)
        guides.extend(zip(points, points[1:] + (points[:1] if loop else ())))
        runs.append({"label": name, "length_m": round(length, 2), "stations": len(rows)})

    # Refit the other courtyard curb segments already surveyed by the Street-wide pass.
    edges = survey.curb_lines
    survey.curb_lines = {(a, b) for a, b in edges if
                         min(a[0], b[0]) < YARD[2] and max(a[0], b[0]) > YARD[0] and
                         min(a[1], b[1]) < YARD[3] and max(a[1], b[1]) > YARD[1]}
    nearby = [row for row in find_stations(survey) if inside(*row[:2])]
    survey.curb_lines = edges
    refitted = []
    for chain, loop in connected_runs(nearby):
        segments = list(zip(chain, chain[1:] + (chain[:1] if loop else [])))
        length = sum(dist(a[:2], b[:2]) for a, b in segments)
        if length < 1.4:
            continue
        points = [tuple(row[:2]) for row in chain]
        rows, s = [], 0.
        for i, (x, y, nx, ny, top, lawn, path, front, *_) in enumerate(chain):
            if i:
                s += dist(points[i - 1], points[i])
            shape = wave(s, length, loop, 1.3 + points[0][0])
            weight = 1. if loop else smooth(0., .49, min(s, length - s))
            rows.append(ridge_row(survey, (x, y), (nx, ny), top, front, lawn, path, .055 + .019 * shape,
                                  shape, weight, loop=loop))
        # Very tight little turns in the curb scan can reverse the toe. Stay with the
        # original local strip at those turns instead of introducing a crossed surface.
        try:
            scratch = {"points": [], "triangles": [], "flatten": []}
            add_run(scratch, rows, loop)
            normals(scratch["points"], scratch["triangles"], scratch["flatten"])
        except RuntimeError:
            continue
        add_run(data, rows, loop)
        refitted.extend((tuple(a[:2]), tuple(b[:2])) for a, b in segments)
        runs.append({"label": "Примыкающий бордюр", "length_m": round(length, 2), "stations": len(rows)})
    data, capped, inner = weld_caps(survey, data)
    return data, guides + refitted, capped, inner, runs


def read_pile(transfer):
    scans = transfer / "StreetSnowScans"
    local = [row for row in read_json(scans / "Placement.json")["piles"] if row.get("house5")]
    if len(local) != 1:
        raise RuntimeError("The House 5 courtyard should have one supplied lawn pile.")
    return local[0], read_json(scans / "SnowPile/Mesh.json")


def fit_lawn_pile(survey, placement, mesh):
    cx, cy, cz = placement["location"]
    sx, sy, sz = placement["scale"]
    angle = radians(placement["yaw"])
    co, sn = cos(angle), sin(angle)
    points = [(x * sx * co - y * sy * sn, x * sx * sn + y * sy * co, z * sz + cz)
              for x, y, z in mesh["points"]]
    field = defaultdict(list)
    step = .047
    columns = range(floor(min(v[0] for v in points) / step) - 13, ceil(max(v[0] for v in points) / step) + 14)
    rows = range(floor(min(v[1] for v in points) / step) - 13, ceil(max(v[1] for v in points) / step) + 14)
    for a, b, c in mesh["triangles"]:
        tri = projected_triangle(points[a], points[b], points[c])
        if not tri:
            continue
        xs, ys, _ = zip(points[a], points[b], points[c])
        for y in range(ceil(min(ys) / step - 1.e-6), floor(max(ys) / step + 1.e-6) + 1):
            for x in range(ceil(min(xs) / step - 1.e-6), floor(max(xs) / step + 1.e-6) + 1):
                field[x, y].append(tri)
    base, relief = {}, {}
    for y in rows:
        for x in columns:
            support = ground(survey, cx + x * step, cy + y * step)
            if not -.2 < support < .7:
                raise RuntimeError("The lawn pile has lost the original ground support.")
            high = max((z for tri in field.get((x, y), ()) if
                        (z := interpolate(tri, x * step, y * step)) is not None), default=support)
            base[x, y] = support
            relief[x, y] = max(0., high - support)
    # Extend the actual low contour in several directions until the surface slopes under the lawn.
    # Keep the original scanned profile above the contact.
    offsets = [(dx, dy, hypot(dx, dy) * step) for dx in range(-10, 11, 2) for dy in range(-10, 11, 2)
               if 0 < hypot(dx, dy) <= 10.]
    vertices, flatten, heights = [], [], []
    for y in rows:
        for x in columns:
            high = relief[x, y]
            apron = max((.115 * smooth(.035, .30, relief.get((x+dx, y+dy), 0.)) *
                         (1. - smooth(.035, .47, distance)) for dx, dy, distance in offsets), default=0.)
            height = max(high, apron - .0025)
            z = base[x, y] + height - .009 * (1. - smooth(.015, .18, height))
            vertices.append((x * step, y * step, z))
            flatten.append(smooth(.009, .063, height))
            heights.append(height)
    faces = [(a, c, b) for a, b, c in triangulate(0, len(rows), len(columns), False)]
    edge = [flatten[i] for i in range(len(vertices)) if
            i < len(columns) or i >= len(vertices) - len(columns) or i % len(columns) in (0, len(columns)-1)]
    if any(edge) or abs(max(heights) - max(relief.values())) > .001:
        raise RuntimeError("The pile must bury the entire perimeter and retain its original crest.")
    return {"points": vertices, "triangles": faces, "normals": normals(vertices, faces, flatten),
            "colors": [(0., 0., 0., 1.)] * len(vertices), "origin": (cx, cy, 0.)}


def drift_bounds(drift):
    lo, hi = drift.start, drift.end
    back, front = drift.plane - .10, drift.plane + drift.width * 1.10
    return (back, lo, front, hi) if drift.axis == 0 else (lo, back, hi, front)


def box_distance(x, y, bounds):
    a, b, c, d = bounds
    return hypot(max(a - x, 0., x - c), max(b - y, 0., y - d))


def write_field(path, curb_guides, capped, placement):
    """Encode local coverage and clearance from the physically merged snow edges."""
    dx = FIELD_SPAN / FIELD_SIZE
    zones = [(YARD, 3.2)] + [(drift_bounds(drift), 1.70) for drift in DRIFTS]
    curb_grid = defaultdict(list)
    for a, b in curb_guides:
        for i in range(floor((min(a[0], b[0]) - 1.9) / 2.), floor((max(a[0], b[0]) + 1.9) / 2.) + 1):
            for j in range(floor((min(a[1], b[1]) - 1.9) / 2.), floor((max(a[1], b[1]) + 1.9) / 2.) + 1):
                curb_grid[i, j].append((a, b))
    cap_grid = defaultdict(list)
    representatives = {}
    for x, y in sorted(capped):
        representatives.setdefault((x // 4, y // 4), (x, y))
    for x, y in representatives.values():
        wx, wy = x * CURB_GRID_STEP, y * CURB_GRID_STEP
        for i in range(floor((wx - 1.9) / 2.), floor((wx + 1.9) / 2.) + 1):
            for j in range(floor((wy - 1.9) / 2.), floor((wy + 1.9) / 2.) + 1):
                cap_grid[i, j].append((wx, wy))
    cx, cy, _ = placement["location"]
    rows = []
    for j in range(FIELD_SIZE):
        y = FIELD_MIN[1] + (j + .5) * dx
        row = bytearray(FIELD_SIZE * 3)
        features = [(zone, span) for zone, span in zones if zone[1] - span < y < zone[3] + span]
        for i in range(FIELD_SIZE):
            x = FIELD_MIN[0] + (i + .5) * dx
            here = [(box_distance(x, y, zone), span) for zone, span in features if zone[0] - span < x < zone[2] + span]
            cover = max((1. - smooth(0., span, distance) for distance, span in here), default=0.)
            if not cover:
                continue
            cell = (floor(x / 2.), floor(y / 2.))
            curbs = curb_grid.get(cell, ())
            curb = min((segment_distance(x, y, a, b) for a, b in curbs), default=3.)
            if cap_grid.get(cell):
                curb = min(curb, min(hypot(x - wx, y - wy) for wx, wy in cap_grid[cell]))
            bank = min((distance for distance, span in here if span < 2.), default=3.)
            pile = hypot(x - cx, y - cy)
            # Retain soft impressions on the travelled part of the walks only.
            clean = min(smooth(.78, 1.65, curb), smooth(.35, 1.23, bank), smooth(2.15, 2.9, pile))
            row[i*3:i*3+2] = bytes((round(cover * 255), round(clean * 255)))
        rows.append(row)

    def chunk(name, payload):
        value = name + payload
        return struct.pack("!I", len(payload)) + value + struct.pack("!I", zlib.crc32(value))

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack("!2I5B", FIELD_SIZE, FIELD_SIZE, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + row for row in rows), 6)) + chunk(b"IEND", b""))


def retain_outside_strips(transfer, covered_cells):
    updated = {}
    for name in ("-1_0", "0_0"):
        with gzip.open(transfer / "StreetSnow" / f"{name}.json.gz", "rt", encoding="utf-8") as file:
            tile = json.load(file)
        tx, ty, _ = tile["origin"]
        points = tile["points"]
        before = len(tile["triangles"])

        def replaced(face):
            x, y = (sum(points[i][axis] for i in face) / 3. + offset
                    for axis, offset in enumerate((tx, ty)))
            return (round(x / CURB_GRID_STEP), round(y / CURB_GRID_STEP)) in covered_cells

        tile["triangles"] = [face for face in tile["triangles"] if not replaced(face)]
        if len(tile["triangles"]) == before:
            continue
        remaining = sorted({i for face in tile["triangles"] for i in face})
        remap = {i: new for new, i in enumerate(remaining)}
        tile["triangles"] = [[remap[i] for i in face] for face in tile["triangles"]]
        for key in ("points", "colors", "normals"):
            tile[key] = [tile[key][i] for i in remaining]
        tile["removed_local_triangles"] = before - len(tile["triangles"])
        updated[name] = tile
    return updated


def bake(transfer):
    survey = Survey(transfer)
    ridges, guides, capped, covered, metrics = survey_ridges(survey, transfer)
    placement, original = read_pile(transfer)
    pile = fit_lawn_pile(survey, placement, original)
    outside = retain_outside_strips(transfer, covered)
    folder = transfer / "House5SnowJoin"
    folder.mkdir(exist_ok=True)
    write_field(folder / "House5SnowJoin.png", guides, capped, placement)
    package = {"source_scene_sha256": survey.source_hash, "ridge": ridges, "lawn_pile": pile,
               "placement": placement, "retained_tiles": outside, "ridge_runs": metrics,
               "additional_curb_samples": len(capped)}
    with gzip.open(folder / "Geometry.json.gz", "wt", encoding="utf-8") as file:
        json.dump(package, file, ensure_ascii=False, separators=(",", ":"))
    print({"ridges": len(metrics), "length_m": round(sum(row["length_m"] for row in metrics), 2),
           "ridge_triangles": len(ridges["triangles"]), "lawn_pile_triangles": len(pile["triangles"]),
           "additional_curb_samples": len(capped), "retained_tiles": list(outside)}, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transfer", type=Path)
    bake(parser.parse_args().transfer)
