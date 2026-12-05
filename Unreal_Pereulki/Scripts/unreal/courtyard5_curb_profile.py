"""Fit snow ribbons to the surveyed lawn/curb/walkway surfaces, in metres."""

from collections import defaultdict
from math import ceil, cos, dist, floor, hypot, pi, sin

from transfer_format import MeshData, matrix, read_json, transform_point


# The line is the inner edge of the curb. Traverse with the path on the left.
# The two open runs stop before the breaks at entrances and path junctions.
RUNS = (
    ("Длинный бордюр большого газона", (
        (26.811, 39.76), (26.811, 32.44), (27.512, 22.41), (34.83, 22.41),
    ), False),
    ("Кромка газона с западным углом", (
        (18.75, 11.90), (5.40, 11.90), (5.40, 22.33), (21.55, 39.64),
    ), False),
    ("Бордюр поднятого островка", (
        (30.24, 27.75), (30.24, 36.25), (30.75, 36.76), (34.75, 36.76),
        (35.26, 36.25), (35.26, 27.75), (34.75, 27.24), (30.75, 27.24),
    ), True),
)
SUPPORTS = {
    "1121939675": {0: "lawn"},       # Газон 0_0
    "2136982414": {0: "curb"},       # Белый бордюр 0_0
    "1782999738": {0: "curb", 1: "curb", 2: "curb", 3: "lawn"},
    "4000000027": {0: "path"},       # Местные асфальтовые проезды
}
ORIGIN = (20.0, 28.0, 0.0)
STEP_M = 0.13
EDGE_BURIAL_M = 0.0025


def blend(a, b, t):
    return a + (b - a) * t


def smooth(a, b, x):
    t = min(1.0, max(0.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def unit(x, y):
    length = hypot(x, y)
    return x / length, y / length


class HeightSurvey:
    def __init__(self, transfer):
        scene = read_json(transfer / "Data/street.json")
        self.source_hash = scene["sourceSceneSha256"]
        meshes = {mesh["id"]: mesh for mesh in scene["meshes"]}
        self.grid = defaultdict(list)
        matched = set()
        for row in scene["instances"]:
            key = row["id"].rsplit("-", 2)[1]
            if key not in SUPPORTS or not row["active"] or not row["enabled"] or row["lodLevel"] > 0:
                continue
            matched.add(key)
            entry = meshes[row["mesh"]]
            data = MeshData(entry, transfer / entry["file"])
            transform = matrix(row["matrix"])
            points = []
            for local in data.vertices:
                unity_x, unity_y, unity_z = transform_point(transform, local)
                points.append((unity_z, unity_x, unity_y))
            for number, kind in SUPPORTS[key].items():
                topology, indices = data.submeshes[number]
                if topology != "Triangles" or not indices:
                    raise RuntimeError(f"Missing surveyed {kind} triangles on {key} slot {number}")
                for index in range(0, len(indices), 3):
                    self.index_triangle(tuple(points[i] for i in indices[index:index + 3]), kind)
        if matched != SUPPORTS.keys():
            raise RuntimeError(f"Missing surveyed lawn, curb or pathway: {sorted(SUPPORTS.keys() - matched)}")

    def index_triangle(self, triangle, kind):
        a, b, c = triangle
        u = tuple(j - i for i, j in zip(a, b))
        v = tuple(j - i for i, j in zip(a, c))
        det = u[0] * v[1] - u[1] * v[0]
        if abs(det) < 1e-8:
            return
        xs, ys, _ = zip(*triangle)
        for x in range(max(2, floor(min(xs))), min(38, floor(max(xs))) + 1):
            for y in range(max(9, floor(min(ys))), min(43, floor(max(ys))) + 1):
                self.grid[x, y].append((a, u, v, det, kind))

    def height(self, x, y, surface=None):
        best = None
        for a, u, v, det, kind in self.grid.get((floor(x), floor(y)), ()):
            if surface is not None and kind != surface:
                continue
            dx, dy = x - a[0], y - a[1]
            s = (dx * v[1] - dy * v[0]) / det
            t = (u[0] * dy - u[1] * dx) / det
            if min(s, t) >= -1e-6 and s + t <= 1.000001:
                z = a[2] + s * u[2] + t * v[2]
                if best is None or z > best:
                    best = z
        return best


def surveyed_stations(points, loop):
    ends = points[1:] + (points[:1] if loop else ())
    lengths = [dist(a, b) for a, b in zip(points, ends)]
    normals = [unit(a[1] - b[1], b[0] - a[0]) for a, b in zip(points, ends)]
    corner_gaps = []
    for index, (nx, ny) in enumerate(normals):
        px, py = normals[index - 1]
        turn = px * ny - py * nx
        inner_extent = (1.34 if turn > 0 else .78 if loop else .93)
        gap = inner_extent * abs(turn) / (1 + px * nx + py * ny) + .065
        corner_gaps.append(gap if index or loop else 0.0)
    distance = 0.0
    for index, (a, b, length, normal) in enumerate(zip(points, ends, lengths, normals)):
        nx, ny = normal
        first = max(STEP_M, corner_gaps[index])
        last_gap = corner_gaps[(index + 1) % len(normals)]
        last = length - max(STEP_M, last_gap)
        parts = ceil((last - first) / STEP_M) if last > first else 0
        positions = (0.0, *(blend(first, last, i / parts) for i in range(parts + 1))) if parts else (0.0,)
        for row, position in enumerate(positions):
            t = position / length
            outward = normal
            if row == 0 and (index or loop):
                px, py = normals[index - 1]
                mx, my = unit(px + nx, py + ny)
                join = mx * nx + my * ny
                outward = (mx / join, my / join)
            yield distance + t * length, (blend(a[0], b[0], t), blend(a[1], b[1], t)), outward
        distance += length
    if not loop:
        yield distance, points[-1], normals[-1]


def wave(position, length, loop, phase):
    # Several wavelengths keep high sections from lining up on opposite edges.
    if loop:
        t = 2 * pi * position / length
        return .55 * sin(3 * t + phase) + .32 * sin(5 * t + 1.3) + .13 * cos(9 * t - phase)
    return .54 * sin(position * .72 + phase) + .31 * sin(position * 1.31 - .83) + .15 * cos(position * 2.19 + phase)


class Section:
    def __init__(self, field, s, center, outward, length, loop, phase):
        self.field = field
        self.s = s
        self.center = center
        self.outward = outward
        self.loop = loop
        self.envelope = 1.0 if loop else smooth(0.0, .94, min(s, length - s))
        self.raw = wave(s, length, loop, phase)
        self.detail = wave(s, length, loop, phase + 2.34)

        curb = [(step * .008, self.height(step * .008, "curb")) for step in range(1, 56)]
        curb = [(d, z) for d, z in curb if z is not None and z > .08]
        if not curb:
            raise RuntimeError(f"No curb found in cross-section at ({center[0]:.3f}, {center[1]:.3f})")
        self.front = curb[-1][0] + .004
        self.top = max(z for _, z in curb)
        self.sill = self.height(self.front * .5, "curb")
        self.lawn = self.height(-.13, "lawn")
        self.path = self.height(self.front + .25, "path")
        if None in (self.lawn, self.path, self.sill) or not .075 <= self.front <= .40:
            raise RuntimeError(f"Missing lawn/curb/walkway support at {center}: {self.front}, {self.lawn}, {self.path}")
        if not .10 <= self.top - self.path <= .46:
            raise RuntimeError(f"Unexpected curb height at {center}: {self.top - self.path:.3f} m")

    def xy(self, d):
        return self.center[0] + self.outward[0] * d, self.center[1] + self.outward[1] * d

    def height(self, d, surface=None):
        return self.field.height(*self.xy(d), surface)

    def depth(self, threshold):
        return min(.175, max(-.058, .012 + (self.raw - threshold) * .152))

    def covered(self, threshold):
        # The crown is above the stone with visible snow at the centre of its top.
        return self.depth(threshold) * self.envelope >= .012 and self.envelope > .72

    def cross_section(self, threshold):
        depth = self.depth(threshold)
        drift = smooth(-.035, .135, depth)
        left = min(.755 if self.loop else 1, .53 + .26 * drift + .12 * self.detail)
        toe = .40 + .38 * drift + .13 * self.detail
        middle = self.sill + depth
        at_boundary = max(self.top + depth * .62 - (1 - drift) * .008, middle + drift * .016)
        heel = smooth(-.010, .158, depth)
        front_height = blend(self.path + .023 + self.detail * .012, self.top + depth * .45, heel)
        rise = .044 + .066 * drift + .026 * self.detail
        collar = (self.front * 1.02)
        distances = (
            *(-left * t for t in (1, .94, .85, .74, .62, .48, .35, .24, .13, .05)),
            *(collar * t for t in (0, .16, .32, .5, .65, .80, .93, 1)),
            *(collar + toe * t for t in (.05, .12, .22, .34, .48, .64, .79, .90, 1)),
        )
        vertices = []
        for d in distances:
            x, y = self.xy(d)
            if d < 0:
                t = (left + d) / left
                support = self.height(d, "lawn")
                if support is None:
                    if t < .93:
                        raise RuntimeError(f"Inner snow join leaves the lawn at {x:.3f},{y:.3f}")
                    support = self.lawn
                z = support + rise * sin(pi * t) ** 4
                z += smooth(.50, 1, t) * (at_boundary - support)
                z -= EDGE_BURIAL_M * (1 - smooth(0, .22, t))
                relief_weight = smooth(.08, .55, t)
                feather = smooth(.04, .43, t)
                path_part = 0.0
                dirt = .02 * smooth(.63, 1, t) * (1 - drift)
            elif d <= collar:
                t = d / collar
                z = (blend(at_boundary, middle, smooth(0, .5, t)) if t < .5
                     else blend(middle, front_height, smooth(.5, 1, t)))
                support = self.height(d, "curb")
                support = self.top if support is None else support
                relief_weight = 0.0
                feather = 1.0
                path_part = smooth(.63, 1, t) * (.30 - .13 * drift)
                dirt = .04 + .045 * (1 - drift)
            else:
                t = (d - collar) / toe
                support = self.height(d, "path")
                if support is None:
                    if t > .16:
                        raise RuntimeError(f"Outer snow join leaves the walkway at {x:.3f},{y:.3f}")
                    support = self.path
                fall = (1 - smooth(0, 1, t)) ** 1.75
                z = support + max(0.0, front_height - support) * fall
                z += .013 * (1 + self.detail) * sin(pi * t) ** 4
                z -= EDGE_BURIAL_M * smooth(.78, 1, t)
                relief_weight = 1 - smooth(.58, .93, t)
                feather = 1 - smooth(.57, .97, t)
                path_part = blend(.30 - .13 * drift, 1, smooth(0, .87, t))
                dirt = .09 * sin(pi * t) * (1 - .43 * drift)
            ripple = sin(self.s * 17.7 + d * 19.1) * sin(self.s * 7.2 - d * 28.4) * .006
            z = blend(support - EDGE_BURIAL_M, z + relief_weight * ripple, self.envelope)
            local = (x - ORIGIN[0], y - ORIGIN[1], z - ORIGIN[2])
            vertices.append((local, (path_part, feather * self.envelope, dirt, 0.0)))
        return vertices


def measure_coverage(sections, weights, threshold):
    return sum(weight for section, weight in zip(sections, weights) if section.covered(threshold))


def triangulate(offset, rows, columns, loop):
    indices = []
    for row in range(rows if loop else rows - 1):
        next_row = (row + 1) % rows
        for col in range(columns - 1):
            a = offset + row * columns + col
            b = a + 1
            c = offset + next_row * columns + col
            d = c + 1
            # Clockwise winding viewed from above, as Unreal static meshes expect.
            indices.extend(((a, b, c), (b, d, c)))
    return indices


def fit(transfer):
    field = HeightSurvey(transfer)
    vertices, colors, triangles, reports = [], [], [], []
    for index, (title, points, loop) in enumerate(RUNS):
        pairs = tuple(zip(points, points[1:] + (points[:1] if loop else ())))
        length = sum(dist(a, b) for a, b in pairs)
        sections = [Section(field, s, point, outward, length, loop, index * 1.71)
                    for s, point, outward in surveyed_stations(points, loop)]
        end_distances = [s.s for s in sections[1:]] + [length]
        weights = [end - section.s for section, end in zip(sections, end_distances)]
        low, high = -1.0, 1.0
        for _ in range(24):
            midpoint = (low + high) * .5
            if measure_coverage(sections, weights, midpoint) > length * .70:
                low = midpoint
            else:
                high = midpoint
        threshold = (low + high) * .5
        covered = measure_coverage(sections, weights, threshold)
        if not .68 <= covered / length <= .72:
            raise RuntimeError(f"Coverage did not converge on {title}: {covered / length:.1%}")
        rows = [section.cross_section(threshold) for section in sections]
        width = len(rows[0])
        triangles.extend(triangulate(len(vertices), len(rows), width, loop))
        spans = [dist(row[0][0][:2], row[-1][0][:2]) for row in rows]
        rise = [section.depth(threshold) * section.envelope for section in sections]
        for row in rows:
            for vertex, channels in row:
                vertices.append(vertex)
                colors.append(channels)
        reports.append({"name": title, "length_m": length, "partial_cover_m": covered,
                        "cross_sections": len(sections), "min_max_width_m": (min(spans), max(spans)),
                        "min_max_rise_over_curb_m": (min(rise), max(rise)), "closed": loop})
    return vertices, triangles, colors, {"source_scene_sha256": field.source_hash, "runs": reports}
