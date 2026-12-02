"""Fit individual snowbanks to the surveyed plinths and winter ground of House 5."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from math import ceil, cos, dist, exp, floor, sin

from transfer_format import MeshData, read_json, transform_point, unit_vector, vector_to_unreal


# Unity source renderer identifiers and their actual plinth material slots.
HOUSE_PLINTH = ("6642309459584829559", 0)
WING_PLINTH = ("254612353025794787", 10)
DOOR_SLOTS = {"1452855594064924050": 0, WING_PLINTH[0]: 13}
GROUND_LIMITS = (-3, 57, -36, 21)
PERIMETER_BURIAL = .022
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


def clumps(x, y, seed):
    """Smooth spatial variation for the fractured crust of a settled pile."""
    i, j = floor(x), floor(y)
    tx, ty = smooth(0., 1., x - i), smooth(0., 1., y - j)

    def grain(a, b):
        v = sin(a * 31.7 + b * 53.9 + seed) * 43758.5453
        return v - floor(v)

    a = grain(i, j) * (1. - tx) + grain(i + 1, j) * tx
    b = grain(i, j + 1) * (1. - tx) + grain(i + 1, j + 1) * tx
    return a * (1. - ty) + b * ty - .5


def section_height(station, t, span, peak, crest, heel, toe, phase):
    if t <= crest:
        profile = heel + (1. - heel) * smooth(0., crest, t)
    else:
        downslope = (t - crest) / (1. - crest)
        profile = (1. - smooth(0., 1., downslope ** (.83 + .28 * toe))) ** (1.42 + .17 * toe)
    pack = clumps(station * 3.8, t * span * 4.1, phase)
    grains = clumps(station * 7.3, t * span * 8.9, phase + 1.9)
    ripple = (pack * .20 + grains * .075) * smooth(.04, .20, t) * (1. - smooth(.65, 1., t))
    spread = .047 * smooth(.36, .61, t) * (1. - smooth(.64, 1., t))
    spread *= .59 + .41 * sin(station * 2.45 + phase + t * 5.3)
    return max(0., peak * (profile * (1. + ripple) + spread))


def surface_point(drift, survey, station, t, phase, location, span, cover, face, anchor_z, anchor_side):
    position = face - WALL_BURIAL + t * span
    x, y = xy(drift, station, position)
    ground, surface = floor_sample(survey, x, y, fallback=(anchor_z, anchor_side))
    samples = [floor_sample(survey, x + dx, y + dy, fallback=(ground, surface))
               for dx, dy in ((-.13, 0.), (.13, 0.), (0., -.13), (0., .13))]
    average = sum(z for z, _ in samples) * .25
    hardness = sum(side for _, side in samples) * .25
    contact = 1. - smooth(.70, 1., t)
    ground += (average - ground) * .43 * contact
    ground = anchor_z + (ground - anchor_z) * smooth(.0, .14, t)
    z = ground + cover - PERIMETER_BURIAL
    if cover > .04 and not survey.preserves_approach(x, y):
        raise RuntimeError(f"{drift.name} would obstruct an authored entrance at {(x, y)}")
    edge = smooth(.012, .12, cover)
    dirt = (.14 + .12 * clumps(station * 2.45, t * span * 3.1, phase)) * (1. - smooth(.06, .30, cover))
    side = surface + (hardness - surface) * .68
    channels = [side, min(1., cover / 1.45), dirt, edge]
    return [x - location[0], y - location[1], z - location[2]], channels, cover


def close_volume(points, triangles, normals, colors, uv, rows, columns, axis):
    """Cap the solid below its already buried wall and ground edges."""
    edge_counts = Counter(tuple(sorted((a, b))) for face in triangles
                          for a, b in zip(face, (*face[1:], face[0])))
    rim = [(a, b) for face in triangles for a, b in zip(face, (*face[1:], face[0]))
           if edge_counts[tuple(sorted((a, b)))] == 1]
    bottom_z = min(point[2] for point in points) - .085
    lower = {}
    for i in sorted({i for edge in rim for i in edge}):
        lower[i] = len(points)
        x, y, _ = points[i]
        points.append((x, y, bottom_z))
        normals.append((0., 0., -1.))
        colors.append(colors[i])
        uv.append((uv[i][0] + .017, uv[i][1] + .09))
    for a, b in rim:
        triangles.extend(((b, a, lower[a]), (b, lower[a], lower[b])))
    for row in range(rows - 1):
        left, right = row * columns, (row + 1) * columns
        a, b = lower[left], lower[left + columns - 1]
        c, d = lower[right], lower[right + columns - 1]
        if row == 0:
            floor_tris = [(lower[left + i], c, lower[left + i + 1]) for i in range(columns - 1)]
            floor_tris.append((b, c, d))
        elif row == rows - 2:
            floor_tris = [(a, lower[right + i], lower[right + i + 1]) for i in range(columns - 1)]
            floor_tris.append((a, d, b))
        else:
            floor_tris = [(a, c, b), (b, c, d)]
        if axis == 0:
            floor_tris = [(a, c, b) for a, b, c in floor_tris]
        triangles.extend(floor_tris)


def build_drift(drift, survey, phase):
    length = drift.end - drift.start
    rows = ceil(length / .061) + 1
    columns = ceil(drift.width / .049) + 4
    center = (drift.start + drift.end) * .5
    origin = (*xy(drift, center, drift.plane), 0.)
    points, colors, triangles, uv = [], [], [], []
    contact_stations = 0
    maximum_cover = 0.
    maximum_heel = 0.
    maximum_width = 0.
    for row in range(rows):
        u = row / (rows - 1)
        station = drift.start + u * length
        edge = smooth(0., .15 + .038 * sin(phase), u) * (1. - smooth(.82 + .048 * cos(phase), 1., u))
        lobe = sum(weight * exp(-((u - position) / width) ** 2) for position, width, weight in drift.lobes)
        silhouette = .40 + .63 * min(1.12, lobe)
        depth = drift.width * (.22 + .78 * edge) * (.90 + .13 * lobe + .083 * clumps(u * 7.4, .44, phase))
        height = drift.height * edge * silhouette * (1.04 + .14 * clumps(u * 5.2, 1.6, phase))
        crest = .12 + .52 * drift.setback + .069 * clumps(u * 5.2, 2.5, phase)
        heel = .81 + .11 * sin(phase) + .08 * clumps(u * 4.4, 3.1, phase)
        anchor_x, anchor_y = xy(drift, station, drift.plane + .24)
        anchor_z, anchor_side = floor_sample(survey, anchor_x, anchor_y)
        face = survey.outward_face(drift, station, anchor_z + height * heel - PERIMETER_BURIAL)
        if face is None:
            face = survey.outward_face(drift, station, anchor_z + .16)
        if face is not None and height * heel > .035:
            contact_stations += 1
            maximum_heel = max(maximum_heel, height * heel)
        face = face if face is not None else drift.plane - .12
        maximum_width = max(maximum_width, depth)
        arc = phase * .827
        for column in range(columns):
            fraction = column / (columns - 1)
            cover = section_height(station, fraction, depth, height, crest, heel, drift.toe, phase)
            point, channels, cover = surface_point(drift, survey, station, fraction, phase, origin,
                                                   depth, cover, face, anchor_z, anchor_side)
            if column:
                arc += dist(points[-1], point)
            uv.append((station - drift.start + phase * .457, arc))
            points.append(point)
            colors.append(channels)
            maximum_cover = max(maximum_cover, cover)
    if contact_stations < rows * .50 or maximum_cover < .42 or maximum_heel < .31:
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
    close_volume(points, triangles, normals, colors, uv, rows, columns, drift.axis)
    details = {"plinth_renderer": drift.wall[0], "along_wall_m": [drift.start, drift.end],
               "design_depth_m": drift.width, "max_width_m": round(maximum_width, 3),
               "max_snow_depth_m": round(maximum_cover, 3), "max_plinth_coverage_m": round(maximum_heel, 3),
               "ground_burial_m": PERIMETER_BURIAL, "plinth_burial_m": WALL_BURIAL,
               "ground_stations": rows, "plinth_contacts": contact_stations,
               "surveyed_door_openings": survey.door_count, "entries_clear": True, "closed_mesh": True}
    return drift.name, origin, {"points": points, "triangles": triangles, "normals": normals,
                                "colors": colors, "uv0": uv}, details


def build(context):
    survey = Survey(context.project / "Transfer")
    return [build_drift(drift, survey, 1.17 + index * 2.032) for index, drift in enumerate(DRIFTS)]
