"""Reprofile only the foot of the finished opaque snow ridge at House 5."""

import argparse
from collections import defaultdict
from dataclasses import dataclass
import gzip
import json
from math import cos, dist, floor, hypot, pi, sin
from pathlib import Path

from courtyard5_curb_profile import ORIGIN, RUNS, HeightSurvey, Section, blend, surveyed_stations, wave
from house5_snow_banks import interpolate, projected_triangle, smooth
from house5_snow_join_geometry import YARD, ground, inside, normals
from street_snow_profile import Survey, connected_runs, find_stations


@dataclass(frozen=True)
class Crest:
    xy: tuple
    outward: tuple
    top: float
    path: float
    rim: float
    reveal: float
    width: float
    amount: float


def curb_edges(survey, transfer):
    """Measure the front of the upper coping, including the raised island's bevel."""
    pilot = HeightSurvey(transfer)
    for seed, (_, points, loop) in enumerate(RUNS):
        length = sum(dist(a, b) for a, b in zip(points, points[1:] + (points[:1] if loop else ())))
        rows = []
        for s, center, outward in surveyed_stations(points, loop):
            section = Section(pilot, s, center, outward, length, loop, seed * 1.71)
            rows.append(measure(survey, s, length, loop, center, outward, section.top, section.path,
                                section.front, .83 + seed * 2.19))
        yield rows, loop

    all_edges = survey.curb_lines
    survey.curb_lines = {(a, b) for a, b in all_edges
                         if min(a[0], b[0]) < YARD[2] and max(a[0], b[0]) > YARD[0]
                         and min(a[1], b[1]) < YARD[3] and max(a[1], b[1]) > YARD[1]}
    nearby = [row for row in find_stations(survey) if inside(*row[:2])]
    survey.curb_lines = all_edges
    for chain, loop in connected_runs(nearby):
        segments = list(zip(chain, chain[1:] + (chain[:1] if loop else [])))
        length = sum(dist(a[:2], b[:2]) for a, b in segments)
        if length < 1.4:
            continue
        rows = []
        s = 0.
        for i, (x, y, nx, ny, top, _, path, front, *_) in enumerate(chain):
            if i:
                s += dist(chain[i - 1][:2], (x, y))
            rows.append(measure(survey, s, length, loop, (x, y), (nx, ny), top, path, front, 3.75 + x))
        yield rows, loop


def measure(survey, s, length, loop, center, direction, top, path, front, phase):
    nx, ny = direction

    def stone(offset):
        return survey.heights(center[0] + nx * offset, center[1] + ny * offset)[3]

    # Find the actual front of the top stone, which may sit above a recessed lower course.
    lo, hi = max(0., front - .10), front + .052
    if not (stone(lo) >= top - .047 > stone(hi)):
        return None
    for _ in range(10):
        middle = (lo + hi) * .5
        if stone(middle) >= top - .047:
            lo = middle
        else:
            hi = middle
    height = stone(max(0., lo - .012))
    if height < top - .047:
        return None
    phase_wave = wave(s, length, loop, phase)
    cover = .85 * phase_wave + .15 * sin(s * 5.2 + phase) if not loop else phase_wave
    end = 1. if loop else smooth(.12, .66, min(s, length - s))
    fine = wave(s, length, loop, phase + 1.9)
    if loop:
        cycles = 2. * pi * s / length
        ripple = cos(round(length / 1.55) * cycles + .82 * sin(5. * cycles + phase))
    else:
        ripple = cos(s * 4.35 + phase + .93 * sin(s * 1.15 - phase) + .36 * sin(s * 2.9 + phase))
    # Small spills of snow cross the lip between the longer, partly uncovered sections.
    bridge = smooth(.84, .982, ripple)
    amount = (1. - smooth(.32, .67, cover)) * end * (1. - .94 * bridge)
    center = (center[0] + nx * lo, center[1] + ny * lo)
    return Crest(center, (nx / hypot(nx, ny), ny / hypot(nx, ny)), height, path,
                 .030 + .009 * fine + .006 * ripple, .031 + .009 * fine, .62 + .09 * fine, amount)


class CurbProfile:
    CELL = .8

    def __init__(self, survey, transfer):
        self.bins = defaultdict(list)
        self.segments = []
        for rows, loop in curb_edges(survey, transfer):
            for a, b in zip(rows, rows[1:] + (rows[:1] if loop else [])):
                if a is None or b is None:
                    continue
                span = dist(a.xy, b.xy)
                if not .008 < span < 1.8:
                    continue
                self.segments.append((a, b, span))
                if max(a.amount, b.amount) < .02:
                    continue
                for i in range(floor((min(a.xy[0], b.xy[0]) - .84) / self.CELL),
                               floor((max(a.xy[0], b.xy[0]) + .84) / self.CELL) + 1):
                    for j in range(floor((min(a.xy[1], b.xy[1]) - .84) / self.CELL),
                                   floor((max(a.xy[1], b.xy[1]) + .84) / self.CELL) + 1):
                        self.bins[i, j].append((a, b, span))

    def at(self, point):
        x, y = point[:2]
        best, closest = None, .84 ** 2
        for a, b, span in self.bins.get((floor(x / self.CELL), floor(y / self.CELL)), ()):
            ux, uy = b.xy[0] - a.xy[0], b.xy[1] - a.xy[1]
            fraction = min(1., max(0., ((x - a.xy[0]) * ux + (y - a.xy[1]) * uy) / span ** 2))
            dx, dy = x - a.xy[0] - ux * fraction, y - a.xy[1] - uy * fraction
            distance = dx * dx + dy * dy
            if distance < closest:
                closest = distance
                best = (a, b, fraction, dx, dy)
        if best is None:
            return None
        a, b, t, dx, dy = best
        nx, ny = (blend(left, right, t) for left, right in zip(a.outward, b.outward))
        d = (dx * nx + dy * ny) / hypot(nx, ny)
        # Fade off isolated small sections along the curb without drawing end caps.
        end = hypot(dx - d * nx, dy - d * ny)
        return a, b, t, d, end

    def height(self, point, match):
        if match is None:
            return point[2]
        a, b, t, d, end = match
        rim = blend(a.rim, b.rim, t)
        width = blend(a.width, b.width, t)
        if not -rim - .09 < d < width or end >= .18:
            return point[2]
        top = blend(a.top, b.top, t)
        path = blend(a.path, b.path, t)
        lowest = max(path + .028, top - blend(a.reveal, b.reveal, t))
        if d < 0.:
            # The snow rolls into the stone, exposing the last few centimetres of coping.
            target = blend(top + .023, lowest, smooth(-rim - .020, 0., d))
            support = smooth(-rim - .090, -rim - .018, d)
        else:
            # Buttress the bottom of the face with snow from the existing buried toe.
            # Fall from the exposed rim towards the track without a trough.
            target = blend(lowest, path, smooth(.034, width, d))
            support = 1. - smooth(width - .18, width, d)
        amount = blend(a.amount, b.amount, t) * (1. - smooth(.026, .18, end))
        return point[2] - max(0., point[2] - target) * support * amount


def refine(points, faces, matching, profile, radius):
    """Subdivide around the ledge, sharing split edges with the original mesh."""
    cuts = {}

    def split(a, b):
        edge = tuple(sorted((a, b)))
        if edge not in cuts:
            cuts[edge] = len(points)
            point = tuple((x + y) * .5 for x, y in zip(points[a], points[b]))
            points.append(point)
            matching.append(profile.at(point))

    for a, b, c in faces:
        matches = [matching[i] for i in (a, b, c)]
        if any(item and abs(item[3]) < radius and item[4] < .21 for item in matches):
            split(a, b)
            split(b, c)
            split(c, a)
    result = []
    for a, b, c in faces:
        d, e, f = (cuts.get(tuple(sorted(edge))) for edge in ((a, b), (b, c), (c, a)))
        present = sum(value is not None for value in (d, e, f))
        if present == 3:
            result.extend(((a, d, f), (d, b, e), (f, e, c), (d, e, f)))
        elif present == 0:
            result.append((a, b, c))
        else:
            loop = [i for i in (a, d, b, e, c, f) if i is not None]
            pivot = len(points)
            center = tuple((x + y + z) / 3. for x, y, z in zip(points[a], points[b], points[c]))
            points.append(center)
            matching.append(profile.at(center))
            result.extend((start, end, pivot) for start, end in zip(loop, loop[1:] + loop[:1]))
    return result


def surface_at(points, faces):
    bins = defaultdict(list)
    for a, b, c in faces:
        corners = points[a], points[b], points[c]
        projected = projected_triangle(*corners)
        if not projected:
            continue
        xs, ys, _ = zip(*corners)
        for i in range(floor(min(xs) * 4.), floor(max(xs) * 4.) + 1):
            for j in range(floor(min(ys) * 4.), floor(max(ys) * 4.) + 1):
                bins[i, j].append(projected)

    def height(x, y):
        hits = (interpolate(t, x, y) for t in bins.get((floor(x * 4.), floor(y * 4.)), ()))
        return max((z for z in hits if z is not None), default=-1000.)

    return height


def inspect(profile, survey, original, edited):
    base = surface_at(original["points"], original["triangles"])
    current = surface_at(edited["points"], edited["triangles"])
    run_length = showed = 0.
    lifts = []
    for a, b, length in profile.segments:
        x, y = (blend(u, v, .5) for u, v in zip(a.xy, b.xy))
        nx, ny = (blend(u, v, .5) for u, v in zip(a.outward, b.outward))
        px, py = x - .012 * nx, y - .012 * ny
        sx, sy = x + .050 * nx, y + .050 * ny
        top = survey.heights(px, py)[3]
        if top <= .08:
            continue
        base_z = base(px - ORIGIN[0], py - ORIGIN[1])
        z = current(px - ORIGIN[0], py - ORIGIN[1])
        base_toe = current(sx - ORIGIN[0], sy - ORIGIN[1])
        if base_z < top or base_toe < ground(survey, sx, sy) + .022:
            continue
        run_length += length
        if top - .070 < z < top - .004:
            showed += length
            lifts.append((top - z) * 100.)
    if not lifts or showed <= run_length * .50:
        raise RuntimeError(f"Too little exposed stone on the fitted curb ({showed:.2f} of {run_length:.2f} m).")
    return {"surveyed_adjustment_m": round(run_length, 2), "stone_edge_sampled_m": round(showed, 2),
            "stone_edge_fraction": round(showed / run_length, 4),
            "stone_edge_cm": [round(min(lifts), 2), round(max(lifts), 2)]}


def bake(transfer):
    source = transfer / "House5SnowJoin" / "Geometry.json.gz"
    with gzip.open(source, "rt", encoding="utf-8") as file:
        previous = json.load(file)
    ridge = {key: previous["ridge"][key] for key in ("points", "triangles", "normals", "colors")}
    survey = Survey(transfer)
    if previous["source_scene_sha256"] != survey.source_hash:
        raise RuntimeError("The finished snow ridge belongs to a different Street survey.")
    profile = CurbProfile(survey, transfer)
    world_points = [tuple(x + offset for x, offset in zip(point, ORIGIN)) for point in ridge["points"]]
    matches = [profile.at(point) for point in world_points]
    faces = refine(world_points, ridge["triangles"], matches, profile, .180)
    faces = refine(world_points, faces, matches, profile, .077)
    updated = [(x, y, profile.height((x, y, z), match)) for (x, y, z), match in zip(world_points, matches)]
    local = [tuple(x - offset for x, offset in zip(point, ORIGIN)) for point in updated]
    weights = [smooth(.001, .085, z - ground(survey, x, y)) for x, y, z in updated]
    new_normals = normals(local, faces, weights)
    # Keep authored normals on the original vertices outside the affected profile.
    touched = set()
    lowered = {i for i, (original, edited) in enumerate(zip(world_points, updated))
               if original[2] - edited[2] > .0001}
    for face in faces:
        if any(index in lowered for index in face):
            touched.update(face)
    for i, normal in enumerate(ridge["normals"]):
        if i not in touched:
            new_normals[i] = normal
    geometry = {"points": local, "triangles": faces, "normals": new_normals,
                "colors": [(0., 0., 0., 1.)] * len(local)}
    metrics = inspect(profile, survey, ridge, geometry)
    metrics.update(original_triangles=len(ridge["triangles"]), triangles=len(faces),
                   adjusted_vertices=len(lowered))
    output = transfer / "House5SnowJoin" / "CurbReveal.json.gz"
    with gzip.open(output, "wt", encoding="utf-8") as file:
        json.dump({"source": survey.source_hash, "baseline": ridge, "geometry": geometry, "metrics": metrics}, file,
                  separators=(",", ":"))
    print(metrics, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transfer", type=Path)
    bake(parser.parse_args().transfer)
