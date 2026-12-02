"""Fit the two supplied snow scans to actual Street pavement and former lawns."""

import argparse
from collections import Counter, defaultdict
from math import atan2, cos, degrees, dist, floor, hypot, radians, sin
from pathlib import Path
from random import Random
from statistics import median
import json

from street_snow_profile import INDEX_CELL, KIND, PILOT_SEGMENTS, Survey, segment_distance
from transfer_format import read_json


LAWN = {"Lawn ground", "Raised lawn ground", "Playground lawn autumn", "Court 7 island autumn"}
LANES = {"ReferenceAsphalt", "ReferenceServiceAsphalt", "Court 7 · southeast access", "AsphaltArris"}
# A vehicle corridor is sampled on the source mesh as well as located by its centreline.
PAVEMENT = "pavement"
GRASS = "lawn"


def xy(point):
    return (point["z"], point["x"])


def add(a, direction, span):
    return (a[0] + direction[0] * span, a[1] + direction[1] * span)


def footprint(center, yaw, half_length, half_width, margin=0.):
    u = cos(yaw), sin(yaw)
    v = -u[1], u[0]
    return [add(add(center, u, a * (half_length + margin)), v, b * (half_width + margin))
            for a in (-1., -.5, 0., .5, 1.) for b in (-1., 0., 1.)]


class Spatial:
    def __init__(self, cell_size=5.):
        self.size = cell_size
        self.grid = defaultdict(list)

    def cell(self, x, y):
        return floor(x / self.size), floor(y / self.size)

    def insert(self, bounds, value):
        a, b = self.cell(bounds[0], bounds[1]), self.cell(bounds[2], bounds[3])
        for i in range(a[0], b[0] + 1):
            for j in range(a[1], b[1] + 1):
                self.grid[i, j].append(value)

    def at(self, point):
        return self.grid.get(self.cell(*point), ())


class SurveyedStreet:
    def __init__(self, transfer):
        source = read_json(transfer / "SourceEvidence/SourceOsmStreet.json")
        notes = read_json(transfer / "SourceEvidence/SourceRoadProfiles.json")
        navigation = read_json(transfer / "SourceEvidence/StreetNavigation.json")
        kinds = {name: kind for name, kind in KIND.items() if kind != GRASS or name in LAWN}
        self.land = Survey(transfer, kinds)
        self.lanes = Survey(transfer, dict.fromkeys(LANES, "road"))
        self.roads = [road for road in source["roads"] if road["kind"] != "footway"]
        self.access = Spatial()
        self.crossings = Spatial()
        self.buildings = Spatial()
        self.road_index = Spatial()
        self.residential_lawns = Spatial(40.)
        for building in navigation["buildings"]:
            self.protect(self.residential_lawns, xy(building["position"]), 38.)
        for path in navigation["residentialAccess"][0]["routes"]:
            for point in path["points"]:
                self.protect(self.access, xy(point), .89)
        for point in notes["crossings"]:
            self.protect(self.crossings, xy(point), 4.65)
        for point in navigation["streetRoads"][0]["sourceJunctions"]:
            self.protect(self.crossings, xy(point["position"]), 2.45)
        scene = read_json(transfer / "Data/street.json")
        tasks = set(scene["cleanup"]["itemObjects"])
        for row in scene["instances"]:
            if not (row["active"] and row["enabled"] and not row["forceRenderingOff"] and row["lodLevel"] <= 0):
                continue
            name = row["name"].casefold()
            path = row["path"].casefold()
            center = row["boundsCenter"]
            extent = row["boundsSize"]
            if row["objectId"] in tasks:
                self.protect(self.access, (center[2], center[0]), 1.5)
            elif any(key in name for key in ("lamp", "лавоч", "bench", "скамей", "ступен", "качел", "switchbox",
                                               "контейнер", "бортик песочницы", "детская горка", "sandpit",
                                               "slide ·", "climber ·", "swing ·")):
                self.protect(self.access, (center[2], center[0]), min(3., max(extent[0], extent[2]) * .5 + .35))
            elif any(key in path for key in ("деревья/", "деревья ·", "берёзы/", "лиственницы/", "кустарники/")):
                if 1.25 < extent[1] < 28 and max(extent[0], extent[2]) < 22:
                    pivot = row["position"]
                    self.protect(self.access, (pivot[2], pivot[0]), .65)
        for building in source["buildings"]:
            coordinates = tuple(map(xy, building["points"]))
            if len(coordinates) < 3:
                continue
            xx, yy = zip(*coordinates)
            self.buildings.insert((min(xx) - 1., min(yy) - 1., max(xx) + 1., max(yy) + 1.), coordinates)
        for road in self.roads:
            points = tuple(map(xy, road["points"]))
            width = road["width"] * .5 + .6
            for a, b in zip(points, points[1:]):
                if dist(a, b) > .025:
                    self.road_index.insert((min(a[0], b[0]) - width, min(a[1], b[1]) - width,
                                            max(a[0], b[0]) + width, max(a[1], b[1]) + width),
                                           (road["id"], width, a, b))

    @staticmethod
    def protect(index, point, radius):
        x, y = point
        index.insert((x - radius, y - radius, x + radius, y + radius), (point, radius))

    def clear(self, point):
        for center, radius in self.access.at(point):
            if dist(point, center) < radius:
                return False
        x, y = point
        for polygon in self.buildings.at(point):
            inside = False
            for a, b in zip(polygon, polygon[1:] + polygon[:1]):
                if a != b and segment_distance(x, y, a, b) < .68:
                    return False
                if (a[1] > y) != (b[1] > y) and x < a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]):
                    inside = not inside
            if inside:
                return False
        return True

    def ground_on(self, points, surface, road_id=None):
        z_values = []
        for point in points:
            lawn, walk, road, curb = self.land.heights(*point)
            if surface == GRASS:
                if lawn <= -100 or lawn < max(walk, road, curb) + .008:
                    return None
                z = lawn
            else:
                z = self.lanes.heights(*point)[2]
                if z <= -100 or z < max(walk, curb, lawn) - .012:
                    return None
            if any(owner != road_id and segment_distance(*point, begin, end) < width
                   for owner, width, begin, end in self.road_index.at(point)):
                return None
            if any(dist(point, cross) < radius for cross, radius in self.crossings.at(point)) or not self.clear(point):
                return None
            if any(segment_distance(*point, a, b) < 1.25 for a, b in PILOT_SEGMENTS):
                return None
            z_values.append(z)
        if max(z_values) - min(z_values) > (.13 if surface == GRASS else .09):
            return None
        return median(z_values)

    def road_edge(self, center, outward, expected):
        last_inside = None
        for offset in range(1, round((expected + 1.5) * 10)):
            distance = offset * .1
            contact = add(center, outward, distance)
            z = self.lanes.heights(*contact)[2]
            _, walk, _, curb = self.land.heights(*contact)
            if z > -100 and z >= max(walk, curb) - .012:
                last_inside = distance
            else:
                break
        if last_inside is not None and abs(last_inside - expected) < 1.35:
            return last_inside
        return None


def stations(road, rng):
    points = tuple(map(xy, road["points"]))
    distance_left = 4.4
    for a, b in zip(points, points[1:]):
        length = dist(a, b)
        if length < .01:
            continue
        tangent = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
        while distance_left < length:
            yield add(a, tangent, distance_left), tangent
            distance_left += rng.uniform(4.9, 7.4) if road["main"] else rng.uniform(7.5, 13.5)
        distance_left -= length


def embankments(street, asset, rng):
    half_length, half_width, _ = asset["bounds"][1]
    answers = []
    for road in sorted(street.roads, key=lambda value: (not value["main"], -value["width"], value["id"])):
        for center, tangent in stations(road, rng):
            path_yaw = atan2(tangent[1], tangent[0])
            left = -tangent[1], tangent[0]
            for signal in (-1, 1):
                normal = left[0] * signal, left[1] * signal
                edge = street.road_edge(center, normal, road["width"] / 2)
                if edge is None:
                    continue
                # The taller, cut side of the original scan faces the verge.
                yaw = path_yaw + (radians(180.) if signal == 1 else 0.)
                sx = rng.uniform(.72, .94)
                sz = rng.uniform(.56, .88)
                for surface, sy in ((GRASS, rng.uniform(.71, .91)), (PAVEMENT, rng.uniform(.55, .70))):
                    if surface == PAVEMENT and road["width"] < 6.0:
                        continue
                    extent = half_width * sy
                    offset = edge + extent + .10 if surface == GRASS else edge - extent - .065
                    location = add(center, normal, offset)
                    z = street.ground_on(footprint(location, yaw, half_length * sx, extent),
                                         surface, road["id"])
                    if z is None or any(dist(location, record["location"][:2]) < 3.8 for record in answers):
                        continue
                    answers.append({"location": (*location, z - .026), "yaw": degrees(yaw), "scale": (sx, sy, sz),
                                    "surface": surface, "road": road["id"], "main": road["main"], "side": signal,
                                    "center": center, "direction": tangent})
                    break
    return answers


def piles(street, asset, banks, rng):
    half_length, half_width, _ = asset["bounds"][1]
    tiles = defaultdict(list)
    for (i, j), triangles in sorted(street.land.grid.items()):
        if any(layer == 0 for *_, layer in triangles):
            x, y = (i + .5) * INDEX_CELL, (j + .5) * INDEX_CELL
            point = (x, y)
            if any(dist(point, center) < radius for center, radius in street.residential_lawns.at(point)):
                tiles[floor(x / 21.), floor(y / 21.)].append(point)
    answers = []

    def place(point, preferred):
        yaw = rng.uniform(-radians(180.), radians(180.))
        sx, sy, sz = rng.uniform(.38, .67), rng.uniform(.35, .59), rng.uniform(.31, .56)
        footprint_samples = footprint(point, yaw, half_length * sx, half_width * sy, .24)
        z = street.ground_on(footprint_samples, GRASS)
        if z is None or any(dist(point, item["location"][:2]) < 8.5 for item in answers):
            return False
        if any(dist(point, item["location"][:2]) < 5.2 for item in banks):
            return False
        answers.append({"location": (*point, z - .054), "yaw": degrees(yaw), "scale": (sx, sy, sz),
                        "surface": GRASS, "house5": preferred})
        return True

    # A former lawn at house 5 is part of the same layout, fitted clear of the curb
    # and of the existing wall banks. The larger district uses the surveyed lawns.
    for point in ((13.3, 21.4), (11.4, 17.6), (19.9, 22.8), (20.2, 17.2), (24., 26.)):
        if place(point, True):
            break
    for candidates in tiles.values():
        if rng.random() < .18:
            continue
        rng.shuffle(candidates)
        for point in candidates[:22]:
            if place(point, False):
                break
    return answers


def write_layout(transfer):
    directory = transfer / "StreetSnowScans"
    assets = {name: read_json(directory / name / "Mesh.json") for name in ("SnowEmbankment", "SnowPile")}
    street = SurveyedStreet(transfer)
    rng = Random(94831)
    banks = embankments(street, assets["SnowEmbankment"], rng)
    lawn_piles = piles(street, assets["SnowPile"], banks, rng)
    sides = Counter(row["side"] for row in banks if row["main"])
    if min(sides.get(-1, 0), sides.get(1, 0)) < 10 or len(lawn_piles) < 10 or not any(p["house5"] for p in lawn_piles):
        raise RuntimeError(f"Too few placements on surveyed surfaces: main sides {sides}, lawns {len(lawn_piles)}, "
                           f"house 5 {sum(p['house5'] for p in lawn_piles)}")
    layout = {"source_scene_sha256": street.land.source_hash, "main_sides": dict(sides),
              "embankments": banks, "piles": lawn_piles,
              "roads_with_banks": sorted(set(row["road"] for row in banks))}
    (directory / "Placement.json").write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Embankments: {len(banks)} on {len(layout['roads_with_banks'])} roads, "
          f"main road sides {dict(sides)}, ground {dict(Counter(p['surface'] for p in banks))}; "
          f"former lawns: {len(lawn_piles)}")


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("transfer", type=Path)
    write_layout(args.parse_args().transfer)
