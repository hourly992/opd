"""Fit individual snowbanks to the surveyed plinths and winter ground of House 5."""

from collections import defaultdict
from dataclasses import dataclass
from math import ceil, cos, exp, floor, sin

from transfer_format import MeshData, read_json, transform_point, unit_vector, vector_to_unreal


# Unity source renderer identifiers and their actual plinth material slots.
HOUSE_PLINTH = ("6642309459584829559", 0)
WING_PLINTH = ("254612353025794787", 10)
DOOR_SLOTS = {"1452855594064924050": 0, WING_PLINTH[0]: 13}
GROUND_LIMITS = (-3, 57, -36, 21)
PERIMETER_BURIAL = .016
WALL_BURIAL = .075


@dataclass(frozen=True)
class Drift:
    name: str
    wall: tuple
    axis: int               # World axis perpendicular to the side of the building.
    plane: float
    start: float
    end: float
    width: float
    height: float
    setback: float          # Peak position relative to the bank's depth.
    toe: float              # The sharpness of the snow-to-ground taper.
    lobes: tuple            # Normalized position, width, and relative prominence.


# Each form has separately designed shoulders, peaks, depth and apron shape.
# All listed walls face the positive direction of the perpendicular axis.
DRIFTS = (
    Drift("House5_01_Windward", HOUSE_PLINTH, 0, .24, 6.55, 9.77, 2.44, .94, .05, 1.15,
          ((.39, .17, 1.00), (.66, .10, .49))),
    Drift("House5_02_DeepApron", HOUSE_PLINTH, 0, .24, 9.82, 13.91, 3.55, 1.18, .17, 1.28,
          ((.24, .11, .61), (.48, .15, .82), (.74, .15, .46))),
    Drift("House5_03_SweptEnd", HOUSE_PLINTH, 0, .24, 13.96, 18.03, 2.62, .81, .23, 1.71,
          ((.33, .095, .35), (.61, .19, .97))),
    Drift("House5_04_InsideShoulder", HOUSE_PLINTH, 1, 4.55, .92, 4.29, 1.74, .62, .10, 1.42,
          ((.36, .19, .87), (.80, .065, .31))),
    Drift("House5_05_WideToe", HOUSE_PLINTH, 1, 4.55, 4.34, 8.04, 2.63, .97, .19, 1.12,
          ((.31, .08, .44), (.64, .20, .98))),
    Drift("House5_06_PorchWest", HOUSE_PLINTH, 1, 5.89, 8.46, 10.00, 1.42, .71, .08, 1.42,
          ((.48, .20, 1.00),)),
    Drift("House5_07_PorchEast", HOUSE_PLINTH, 1, 5.89, 16.00, 17.69, 1.61, .66, .24, 1.57,
          ((.34, .13, .43), (.72, .15, .74))),
    Drift("House5_08_LowFan", HOUSE_PLINTH, 0, 26.12, -6.78, -2.88, 2.73, .81, .12, 1.10,
          ((.21, .15, .57), (.52, .12, .66), (.79, .09, .43))),
    Drift("House5_09_LeePile", HOUSE_PLINTH, 1, 4.55, 21.51, 25.76, 3.24, 1.23, .16, 1.38,
          ((.30, .18, .58), (.68, .14, .98))),
    Drift("House5_10_EndWall", HOUSE_PLINTH, 0, 26.12, -.30, 4.00, 2.84, 1.03, .08, 1.31,
          ((.34, .10, .37), (.53, .13, .73), (.75, .09, .46))),
    Drift("NorthWing_01_Gable", WING_PLINTH, 1, -11.23, 48.92, 51.54, 2.56, .95, .16, 1.52,
          ((.36, .15, 1.00), (.63, .09, .33))),
    Drift("NorthWing_02_PackedShoulder", WING_PLINTH, 1, -11.23, 30.10, 33.89, 2.37, .75, .07, 1.69,
          ((.21, .095, .34), (.47, .12, .57), (.73, .135, .61))),
    Drift("NorthWing_03_ThinApron", WING_PLINTH, 1, -11.23, 44.34, 48.73, 3.12, 1.04, .21, 1.24,
          ((.45, .22, .98), (.81, .075, .33))),
)


def smooth(lo, hi, value):
    t = min(1., max(0., (value - lo) / (hi - lo)))
    return t * t * (3. - 2. * t)


def projected_triangle(a, b, c):
    u = tuple(j - i for i, j in zip(a, b))
    v = tuple(j - i for i, j in zip(a, c))
    area = u[0] * v[1] - u[1] * v[0]
    return (a, u, v, area) if abs(area) > 1e-8 else None


def interpolate(triangle, x, y):
    a, u, v, area = triangle
    dx, dy = x - a[0], y - a[1]
    s = (dx * v[1] - dy * v[0]) / area
    t = (u[0] * dy - u[1] * dx) / area
    if min(s, t) < -1e-6 or s + t > 1.000001:
        return None
    return a[2] + s * u[2] + t * v[2]


def indices(indices_array):
    return zip(indices_array[::3], indices_array[1::3], indices_array[2::3])


class Survey:
    def __init__(self, transfer):
        self.ground = defaultdict(list)
        self.walls = defaultdict(list)
        self.approaches = []
        self.door_count = 0
        scene = read_json(transfer / "Data/street.json")
        self.source_hash = scene["sourceSceneSha256"]
        street_snow = read_json(transfer / "StreetSnow/Survey.json")
        if street_snow["source_scene_sha256"] != self.source_hash:
            raise RuntimeError("The Street snow survey is for a different source map")
        slots = defaultdict(dict)
        for key, slot, kind, _ in street_snow["slots"]:
            slots[key][slot] = kind
        meshes = {entry["id"]: entry for entry in scene["meshes"]}
        x0, x1, y0, y1 = GROUND_LIMITS
        required = {HOUSE_PLINTH, WING_PLINTH}
        found = set()
        for row in scene["instances"]:
            if not row["active"] or not row["enabled"] or row["lodLevel"] > 0:
                continue
            cx, cy, cz = vector_to_unreal(row["boundsCenter"])
            sx, sy, sz = vector_to_unreal(row["boundsSize"])
            if cx + sx / 2 < x0 or cx - sx / 2 > x1 or cy + sy / 2 < y0 or cy - sy / 2 > y1:
                continue
            if "ступени" in row["name"] and cz - sz / 2 < .4:
                self.approaches.append((cx, cy, sx / 2 + .6, sy / 2 + .6))
            key = row["id"].rsplit("-", 2)[1]
            ground_slots = slots.get(row["id"], {}) if cz - sz / 2 < .65 else {}
            wall_slots = {slot for source, slot in required if source == key}
            door_slots = {DOOR_SLOTS[key]} if key in DOOR_SLOTS else set()
            if not (ground_slots or wall_slots or door_slots):
                continue
            mesh = meshes[row["mesh"]]
            data = MeshData(mesh, transfer / mesh["file"])
            points = [vector_to_unreal(transform_point(row["matrix"], vertex)) for vertex in data.vertices]
            for slot in ground_slots.keys() | wall_slots | door_slots:
                topology, corners = data.submeshes[slot]
                if topology != "Triangles":
                    raise RuntimeError(f"Unsupported surveyed topology {topology} on {key}/{slot}")
                if slot in door_slots:
                    self.add_doors(points, corners)
                for ia, ib, ic in indices(corners):
                    vertices = (points[ia], points[ib], points[ic])
                    if slot in ground_slots:
                        self.add_ground(vertices, ground_slots[slot])
                    if slot in wall_slots:
                        self.add_wall(vertices, (key, slot))
                if slot in wall_slots:
                    found.add((key, slot))
        if found != required or not self.ground or self.door_count < 13:
            raise RuntimeError("The House 5 plinth, ground, and entrance survey is incomplete")

    def add_doors(self, points, corners):
        # The imported door mesh contains both above-stair entries and ground-level
        # service doors that have no separate stair actor. Weld UV splits first.
        weld = {}
        neighbors = defaultdict(set)
        for ia, ib, ic in indices(corners):
            a, b, c = (weld.setdefault(i, tuple(round(v, 3) for v in points[i]))
                       for i in (ia, ib, ic))
            neighbors[a].update((b, c))
            neighbors[b].update((a, c))
            neighbors[c].update((a, b))
        remaining = set(neighbors)
        while remaining:
            stack = [remaining.pop()]
            door = []
            while stack:
                position = stack.pop()
                door.append(position)
                adjacent = neighbors[position] & remaining
                remaining.difference_update(adjacent)
                stack.extend(adjacent)
            axes = list(zip(*door))
            sx, sy, sz = (max(axis) - min(axis) for axis in axes)
            if sz < 1.4 or max(sx, sy) < .7 or min(sx, sy) > .30 or min(axes[2]) > .82:
                continue
            cx, cy = ((min(axis) + max(axis)) * .5 for axis in axes[:2])
            padding = (.82, 3.4) if sx > sy else (3.4, .82)
            self.approaches.append((cx, cy, sx * .5 + padding[0], sy * .5 + padding[1]))
            self.door_count += 1

    def add_ground(self, vertices, kind):
        x0, x1, y0, y1 = GROUND_LIMITS
        xs, ys, zs = zip(*vertices)
        if min(zs) > .7 or max(zs) < -.55:
            return
        triangle = projected_triangle(*vertices)
        if triangle is None:
            return
        for x in range(max(x0, floor(min(xs))), min(x1, floor(max(xs))) + 1):
            for y in range(max(y0, floor(min(ys))), min(y1, floor(max(ys))) + 1):
                self.ground[x, y].append((triangle, kind))

    def add_wall(self, vertices, key):
        for axis in (0, 1):
            along = 1 - axis
            triangle = projected_triangle(*((p[along], p[2], p[axis]) for p in vertices))
            thickness = max(p[axis] for p in vertices) - min(p[axis] for p in vertices)
            if triangle and thickness < .25:
                for station in range(floor(min(p[along] for p in vertices)),
                                     floor(max(p[along] for p in vertices)) + 1):
                    self.walls[key, axis, station].append(triangle)

    def floor(self, x, y):
        result = {}
        for triangle, kind in self.ground[floor(x), floor(y)]:
            z = interpolate(triangle, x, y)
            if z is not None and -.55 < z < .70 and (kind not in result or result[kind] < z):
                result[kind] = z
        return result

    def outward_face(self, drift, near, z):
        candidates = []
        for triangle in self.walls[drift.wall, drift.axis, floor(near)]:
            hit = interpolate(triangle, near, z)
            if hit is not None and abs(hit - drift.plane) <= .39:
                candidates.append(hit)
        return max(candidates) if candidates else None

    def preserves_approach(self, x, y):
        return all(abs(x - cx) >= dx or abs(y - cy) >= dy for cx, cy, dx, dy in self.approaches)


def xy(drift, along, position):
    return (position, along) if drift.axis == 0 else (along, position)


def floor_sample(survey, x, y, fallback=None):
    hits = survey.floor(x, y)
    hard = max(hits.get("road", -1.), hits.get("walk", -1.))
    lawn = hits.get("lawn", -1.)
    if not hits:
        if fallback is None:
            raise RuntimeError(f"No winter ground support near {(x, y)}")
        return fallback
    height = max(lawn, hard, hits.get("curb", -1.))
    side = float(hard >= lawn - .001)
    return height, side


def surface_point(drift, survey, station, t, phase, location, span, height, face, anchor_z, anchor_side):
    ease = smooth(.0, .12, t)
    # Buried start follows the actual plinth; retain near-horizontal attachment to the wall.
    position = face - WALL_BURIAL + t * span
    x, y = xy(drift, station, position)
    ground, surface = floor_sample(survey, x, y, fallback=(anchor_z, anchor_side))
    average = 0.
    mix = 0.
    for dx, dy in ((-.13, 0.), (.13, 0.), (0., -.13), (0., .13)):
        z, other_side = floor_sample(survey, x + dx, y + dy, fallback=(ground, surface))
        average += z * .25
        mix += other_side * .25
    contact = 1. - smooth(.70, 1., t)
    ground += (average - ground) * .48 * contact
    ground = anchor_z + (ground - anchor_z) * ease
    # Rounded crest breaks gradually into a thin skirt. Two small waves vary the packing.
    shoulder = 1. - smooth(drift.setback, 1., t) ** drift.toe
    packed = .85 + .15 * smooth(0., drift.setback, t)
    detail = .040 * sin(station * 5.13 + t * 7.1 + phase) * cos(t * 4.7 - station * 1.7 + phase)
    cover = height * shoulder * packed * (1. + detail)
    z = ground + cover - PERIMETER_BURIAL
    if cover > .04 and not survey.preserves_approach(x, y):
        raise RuntimeError(f"{drift.name} would obstruct an authored entrance at {(x, y)}")
    edge = smooth(.018, .135, cover)
    rough_tone = .13 + .07 * sin(station * 2.40 + t * 6.20 + phase)
    roadside = surface * (1. - smooth(.12, .72, t))
    dirt = max(.0, rough_tone * edge * (roadside * .50 + (1. - smooth(.12, .82, t)) * .72))
    side = surface + (mix - surface) * .58 * contact
    channels = [side, min(1., cover / 1.3), dirt, edge]
    return [x - location[0], y - location[1], z - location[2]], channels, cover


def build_drift(drift, survey, phase):
    length = drift.end - drift.start
    rows = ceil(length / .086) + 1
    columns = ceil(drift.width / .066) + 4
    center = (drift.start + drift.end) * .5
    origin = (*xy(drift, center, drift.plane), 0.)
    points, colors, triangles = [], [], []
    contact_stations = 0
    maximum_cover = 0.
    for row in range(rows):
        u = row / (rows - 1)
        station = drift.start + u * length
        edge = smooth(0., .19, u) * (1. - smooth(.79, 1., u))
        lobe = sum(weight * exp(-((u - position) / width) ** 2) for position, width, weight in drift.lobes)
        silhouette = .47 + .53 * min(1.15, lobe)
        depth = drift.width * (.26 + .74 * edge) * (.83 + .19 * lobe + .07 * sin(15.6 * u + phase))
        height = drift.height * edge * silhouette
        anchor_x, anchor_y = xy(drift, station, drift.plane + .24)
        anchor_z, anchor_side = floor_sample(survey, anchor_x, anchor_y)
        face = survey.outward_face(drift, station, anchor_z + height * .85 - PERIMETER_BURIAL)
        if face is not None:
            contact_stations += 1
        face = face if face is not None else drift.plane - .12
        for column in range(columns):
            fraction = column / (columns - 1)
            point, channels, cover = surface_point(drift, survey, station, fraction, phase, origin,
                                                   depth, height, face, anchor_z, anchor_side)
            points.append(point)
            colors.append(channels)
            maximum_cover = max(maximum_cover, cover)
    if contact_stations < rows * .50 or maximum_cover < .42:
        raise RuntimeError(f"{drift.name} has insufficient plinth contact or visible snow height")
    for row in range(rows - 1):
        for column in range(columns - 1):
            a = row * columns + column
            b = a + columns
            triangles.extend(((a, a + 1, b), (a + 1, b + 1, b)) if drift.axis == 1
                             else ((a, b, a + 1), (a + 1, b, b + 1)))
    sums = [[0., 0., 0.] for point in points]
    for ia, ib, ic in triangles:
        a, b, c = points[ia], points[ib], points[ic]
        u, v, w = (j - i for i, j in zip(a, c))
        x, y, z = (j - i for i, j in zip(a, b))
        normal = (v * z - w * y, w * x - u * z, u * y - v * x)
        if normal[2] <= 1e-9:
            raise RuntimeError(f"Folded geometry in {drift.name}")
        for i in (ia, ib, ic):
            for channel in range(3):
                sums[i][channel] += normal[channel]
    normals = [unit_vector((nx * color[3], ny * color[3], nz))
               for (nx, ny, nz), color in zip(sums, colors)]
    details = {"plinth_renderer": drift.wall[0], "along_wall_m": [drift.start, drift.end],
               "design_depth_m": drift.width, "max_snow_depth_m": round(maximum_cover, 3),
               "ground_burial_m": PERIMETER_BURIAL, "plinth_burial_m": WALL_BURIAL,
               "ground_stations": rows, "plinth_contacts": contact_stations,
               "surveyed_door_openings": survey.door_count, "entries_clear": True}
    return drift.name, origin, {"points": points, "triangles": triangles, "normals": normals, "colors": colors}, details


def build(context):
    survey = Survey(context.project / "Transfer")
    return [build_drift(drift, survey, 1.17 + index * 2.032) for index, drift in enumerate(DRIFTS)]
