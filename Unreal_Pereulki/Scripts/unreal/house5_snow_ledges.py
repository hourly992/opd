"""Build snow meshes over surveyed roofs and horizontal facade details in the House 5 courtyard."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from math import ceil, cos, hypot, pi, sin
from random import Random

from transfer_format import MeshData, matrix, read_json, transform_point, unit_vector, vector_to_unreal


# Unity asset IDs identify the existing imported renderers, including the two
# buildings across the court and the neighboring wing from the facade survey.
SURFACES = {
    "325885262934297141": ("House5", {"House5_20": "roof"}),
    "8588287423797728373": ("House5", {"House5_6": "trim"}),
    "4175453650178465078": ("CourtWing164", {"GreenStandingSeam": "roof", "IvoryFrames": "trim"}),
    "7405989577842918610": ("CourtWing172", {"GreenStandingSeam": "roof", "IvoryFrames": "trim"}),
    "155249516": ("CourtWing172", {"Court7CanopySlateGreen": "canopy"}),
    "254612353025794787": ("NorthWing185", {"GreenStandingSeam": "roof", "IvoryFrames": "trim"}),
}
STYLES = {
    # The thinner neighboring wing roofs have more exposed metal at the eaves.
    "House5":        (0.30, 0.086, 0.077, 0.16),
    "CourtWing164":  (0.24, 0.076, 0.061, 0.13),
    "CourtWing172":  (0.18, 0.064, 0.050, 0.14),
    "NorthWing185":  (0.20, 0.069, 0.059, 0.12),
}
KINDS = ("roof", "cornice", "sill", "canopy")
COURT = (22.0, 27.0)
FEATURED_SILL = (6.28, 4.47, 1.9875)
MESH_ORIGIN = (15.0, 28.0, 10.0)


def subtract(a, b):
    return tuple(x - y for x, y in zip(a, b))


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def lerp(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def smooth(value):
    value = min(1.0, max(0.0, value))
    return value * value * (3.0 - 2.0 * value)


def polygon_area(points):
    return abs(sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(points, points[1:] + points[:1]))) * 0.5


def turn(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def hull(points):
    points = sorted(set(points))
    lower, upper = [], []
    for half, seq in ((lower, points), (upper, reversed(points))):
        for point in seq:
            while len(half) >= 2 and turn(half[-2], half[-1], point) <= 1e-7:
                half.pop()
            half.append(point)
    return lower[:-1] + upper[:-1]


@dataclass(frozen=True)
class Surface:
    house: str
    source: str
    kind: str
    faces: tuple
    border: tuple

    @property
    def center(self):
        return tuple(sum(row) / len(row) for row in zip(*self.border))

    def support_height(self, point):
        x, y = point[:2]
        for a, b, c in self.faces:
            det = turn(a, b, c)
            u = ((x - a[0]) * (c[1] - a[1]) - (y - a[1]) * (c[0] - a[0])) / det
            v = ((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) / det
            if min(u, v, 1.0 - u - v) >= -1e-5:
                return a[2] + (b[2] - a[2]) * u + (c[2] - a[2]) * v
        return None

    def height(self, point):
        height = self.support_height(point)
        if height is None:
            raise RuntimeError(f"Snow footprint outside surveyed {self.kind} on {self.house} at {point}")
        return height


def triangle_points(vertices, indices):
    faces = set()
    for i in range(0, len(indices), 3):
        points = tuple(sorted(vertices[index] for index in indices[i:i + 3]))
        a, b, c = points
        normal = unit_vector(cross(subtract(b, a), subtract(c, a)))
        if abs(normal[2]) >= .65 and abs(turn(a, b, c)) >= .005:
            faces.add(points)
    return sorted(faces)


def roof_surfaces(house, source, faces, kind):
    # Source quads are exported as triangles. Reconnect their shared edges to
    # keep snow continuous across embedded diagonals and retain the real pitches.
    faces = [face for face in faces if abs(turn(*face)) > .16]
    edges = defaultdict(list)
    normals = {}
    for face in faces:
        a, b, c = face
        normal = unit_vector(cross(subtract(b, a), subtract(c, a)))
        normals[face] = normal if normal[2] > 0 else tuple(-value for value in normal)
        for edge in ((a, b), (a, c), (b, c)):
            edges[edge].append(face)
    linked = defaultdict(list)
    for same_edge in edges.values():
        for a in same_edge:
            for b in same_edge:
                if a != b and sum(x * y for x, y in zip(normals[a], normals[b])) > .997:
                    linked[a].append(b)
    pending = set(faces)
    for face in faces:
        if face not in pending:
            continue
        group, stack = [], [face]
        while stack:
            current = stack.pop()
            if current in pending:
                pending.remove(current)
                group.append(current)
                stack.extend(linked[current])
        points = set(point for triangle in group for point in triangle)
        border = hull(points)
        area = polygon_area(border)
        zs = [point[2] for point in points]
        proposed_kind = ("canopy" if max(zs) < 4.5 else "roof") if kind == "roof" else kind
        if area < (.18 if proposed_kind == "canopy" else 3.0):
            continue
        if (proposed_kind == "canopy" and min(zs) < 1.85) or (proposed_kind == "roof" and min(zs) < 8.0):
            continue
        # Narrow side flanges and eave sheet returns need no independent layer.
        if max(zs) - min(zs) < .10 and area < 5.0 and proposed_kind == "canopy":
            if len(border) != 4 or min(hypot(a[0] - b[0], a[1] - b[1])
                                       for a, b in zip(border, border[1:] + border[:1])) < .28:
                continue
        actual_area = sum(abs(turn(*triangle)) * .5 for triangle in group)
        if abs(actual_area / area - 1) > .018:
            # Leave holes and modeled cutouts clear when the island is not convex.
            continue
        yield Surface(house, source, proposed_kind, tuple(group), tuple(border))


def trim_surfaces(house, source, faces):
    horizontal_quads = defaultdict(list)
    for face in faces:
        xmin, ymin, zmin = (min(axis) for axis in zip(*face))
        xmax, ymax, zmax = (max(axis) for axis in zip(*face))
        if zmax - zmin > .0003:
            continue
        width, depth = sorted((xmax - xmin, ymax - ymin), reverse=True)
        if .80 < width < 28 and .20 < depth < .33:
            horizontal_quads[(xmin, ymin, xmax, ymax, zmax)].append(face)
    for (xmin, ymin, xmax, ymax, z), group in sorted(horizontal_quads.items()):
        width, depth = sorted((xmax - xmin, ymax - ymin), reverse=True)
        if len(group) != 2 or (1.4 > z and z > .8) or z <= .33:
            continue
        # The modeled sill, rather than the top edge of the sash, is 29 cm
        # deep on House 5 and 23 cm on the reference apartment modules.
        ideal_depth = .29 if house == "House5" else .23
        if width <= 2.69 and abs(depth - ideal_depth) < .002:
            kind, thickness = "sill", .055 if house == "House5" else .035
        elif width > 3.0 and (z >= 10.0 or (house == "House5" and abs(z - 4.6775) < .005)):
            kind, thickness = "cornice", .055 if z < 6 else .19 if house == "House5" else .17
        else:
            continue
        depth_pair = any((xmin, ymin, xmax, ymax, round(z - dz, 5)) in horizontal_quads
                         for span in (thickness, .16, .18)
                         for dz in (span - .00001, span, span + .00001))
        if not depth_pair:
            continue
        border = ((xmin, ymin, z), (xmax, ymin, z), (xmax, ymax, z), (xmin, ymax, z))
        yield Surface(house, source, kind, tuple(group), border)


def survey(transfer):
    scene = read_json(transfer / "Data" / "street.json")
    materials = {row["id"]: row["name"] for row in read_json(transfer / "Data" / "materials.json")["materials"]}
    meshes = {row["id"]: row for row in scene["meshes"]}
    source_renderers = set()
    surfaces = []
    for row in scene["instances"]:
        renderer = row["id"].rsplit("-", 2)[1]
        if renderer not in SURFACES or not row["active"] or not row["enabled"] or row["lodLevel"] > 0 or row["forceRenderingOff"]:
            continue
        source_renderers.add(renderer)
        house, use = SURFACES[renderer]
        entry = meshes[row["mesh"]]
        raw = MeshData(entry, transfer / entry["file"])
        world = matrix(row["matrix"])
        vertices = [tuple(round(axis, 5) for axis in vector_to_unreal(transform_point(world, point)))
                    for point in raw.vertices]
        for material, (topology, indices) in zip(row["materials"], raw.submeshes):
            kind = use.get(materials[material])
            if kind is None or topology != "Triangles":
                continue
            faces = triangle_points(vertices, indices)
            if kind == "trim":
                surfaces.extend(trim_surfaces(house, renderer, faces))
            else:
                surfaces.extend(roof_surfaces(house, renderer, faces, kind))
    if source_renderers != SURFACES.keys():
        raise RuntimeError(f"Missing House 5 roof, cornice, sill or canopy substrates: {sorted(SURFACES.keys() - source_renderers)}")
    # A solid canopy can have an underside with the same outline. Fit snow
    # only on the highest support of each such footprint.
    outlines = {}
    for surface in surfaces:
        key = (surface.house, surface.kind, tuple(sorted(point[:2] for point in surface.border)))
        if surface.kind in ("sill", "cornice"):
            key += (surface.center[2],)
        present = outlines.get(key)
        if present is None or surface.center[2] > present.center[2]:
            outlines[key] = surface
    return sorted(outlines.values(), key=lambda surface: (surface.house, surface.kind, surface.center))


def footprint(surface, rng, featured):
    border = surface.border
    center = surface.center
    size = max(hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(border, border[1:] + border[:1]))
    if surface.kind in ("sill", "cornice"):
        low_x, low_y, _ = border[0]
        high_x, high_y, _ = border[2]
        axis = 0 if high_x - low_x >= high_y - low_y else 1
        limits = ((low_x, high_x), (low_y, high_y))
        long_min, long_max = limits[axis]
        short_min, short_max = limits[1 - axis]
        mini = (.01 if featured else rng.uniform(.012, .36)) * size
        maxi = (.025 if featured else rng.uniform(.014, .37)) * size
        front = short_max if COURT[1 - axis] > center[1 - axis] else short_min
        inner = short_min if front == short_max else short_max
        short_from = front + (inner - front) * (.007 if featured else rng.uniform(.010, .074))
        short_to = front + (inner - front) * rng.uniform(.55, .95)
        mins, maxs = (long_min + mini, long_max - maxi), tuple(sorted((short_from, short_to)))
        (left, right), (bottom, top) = (mins, maxs) if axis == 0 else (maxs, mins)
        border = ((left, bottom), (right, bottom), (right, top), (left, top))
        center = ((left + right) * .5, (bottom + top) * .5)
        target_step = (.085 if featured else .16) if surface.kind == "sill" else .37
    else:
        center = lerp(center, border[rng.randrange(len(border))], rng.uniform(.015, .08))
        shrink = rng.uniform(.015, .077) if surface.house == "House5" else rng.uniform(.027, .16)
        if surface.kind == "canopy":
            shrink *= .64
        border = [lerp(point[:2], center[:2], shrink) for point in border]
        center = center[:2]
        target_step = .31 if surface.kind == "canopy" else .59
    perimeter = []
    phase = rng.uniform(0, 2 * pi)
    for a, b in zip(border, border[1:] + border[:1]):
        steps = max(2, ceil(hypot(a[0] - b[0], a[1] - b[1]) / target_step))
        for i in range(steps):
            here = lerp(a, b, i / steps)
            angle = (here[0] - center[0]) * .84 + (here[1] - center[1]) * .67
            irregular = .042 if surface.kind in ("sill", "cornice") else .073
            scallop = (.45 + .30 * sin(angle * 5.4 + phase) + .25 * cos(angle * 8.8 - phase * .30)) * irregular
            perimeter.append(lerp(here, center, scallop))
    return center, perimeter


def roof_footprint(surface, roofs, rng):
    border = surface.border
    center = surface.center[:2]
    edges = tuple(zip(border, border[1:] + border[:1]))
    neighbors = [other for other in roofs if other.house == surface.house and other is not surface]
    spans = []
    for a, b in edges:
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = hypot(dx, dy)
        outward = (dy / length, -dx / length)
        samples = [lerp(a, b, t) for t in (.19, .39, .62, .80)]
        contacts = 0
        for x, y, z in samples:
            probe = (x + outward[0] * .14, y + outward[1] * .14)
            if any(h is not None and abs(h - z) < .24
                   for h in (neighbor.support_height(probe) for neighbor in neighbors)):
                contacts += 1
        spans.append((length, outward, contacts >= 3))
    perimeter, joins = [], []
    start_phase = rng.uniform(0, 2 * pi)
    for side, ((a, b), (length, outward, shared)) in enumerate(zip(edges, spans)):
        steps = max(4, ceil(length / (.16 if surface.house == "House5" else .26)))
        before = spans[side - 1][2]
        after = spans[(side + 1) % len(spans)][2]
        recession = rng.uniform(.083, .25)
        for i in range(steps):
            t = i / steps
            x, y, _ = lerp(a, b, t)
            gate = 0.0 if shared else 1.0
            if before:
                gate *= smooth(t * length / .48)
            if after:
                gate *= smooth((1 - t) * length / .48)
            # Change width over physical wavelengths. At junctions, carry the
            # layer to the real ridge/valley instead of outlining every slab.
            wave = sin(x * 1.54 + y * 1.12 + start_phase) * .30 + cos(x * .83 - y * 2.76 + start_phase) * .14
            normal_distance = abs((center[0] - x) * outward[0] + (center[1] - y) * outward[1])
            inset = gate * recession * (.86 + wave)
            tip = lerp((x, y), center, min(.24, inset / normal_distance))
            perimeter.append(tip)
            joins.append(1.0 if shared else 1.0 - gate)
    return center, perimeter, joins


def snow_patch(surface, seed, featured, roofs=()):
    rng = Random(seed)
    roof = surface.kind == "roof"
    if roof:
        center, border, joins = roof_footprint(surface, roofs, rng)
    else:
        center, border = footprint(surface, rng, featured)
        joins = [0.0] * len(border)
    peak = STYLES[surface.house][KINDS.index(surface.kind)] * rng.uniform(.62, 1.38)
    lead, secondary = rng.uniform(0, 2 * pi), rng.uniform(0, 2 * pi)
    buried = .004 if surface.kind in ("roof", "canopy") else .0015
    offsets = (.24, .46, .68, .83, .93, .98, 1.0) if roof else (.25, .50, .72, .88, .96, 1.0)
    points, colors, triangles = [], [], []

    def vertex(x, y, radius, join=0.0):
        magnitude = .71 + .16 * sin(x * 2.7 + y * 1.4 + lead) + .11 * cos(x * .8 - y * 3.9 + secondary)
        taper = smooth((1.0 - radius) / (.27 if roof else .48))
        late_taper = smooth((1.0 - radius) / .14)
        if roof:
            toe = .037 + .015 * join
            thickness = toe + taper * (peak * magnitude - toe)
        else:
            thickness = taper * peak * magnitude - buried * (1.0 - late_taper)
        support = surface.height((x, y))
        points.append((x, y, support + thickness))
        # Keep the exposed profile a fresh snow tint; melt grains darken only
        # the transition at the perimeter and sheltered metal.
        feather = max(taper, .36 + .64 * join) if roof else taper
        colors.append((0.0, feather, (.008 + .037 * (1.0 - feather)) * (1.0 - .2 * magnitude), 0.0))
        return thickness

    thicknesses = [vertex(*center, 0.0)]
    count = len(border)
    for radius in offsets:
        for tip, join in zip(border, joins):
            thicknesses.append(vertex(*lerp(center, tip, radius), radius, join))
    for i in range(count):
        n = (i + 1) % count
        triangles.append((0, 1 + n, 1 + i))
        for band in range(len(offsets) - 1):
            a, b = 1 + band * count + i, 1 + band * count + n
            c, d = a + count, b + count
            triangles.extend(((a, b, c), (b, d, c)))
    top_face_count = len(triangles)
    if roof:
        # A low return hugs the sheet under the exposed edge. The top stays
        # above the raised metal seams so they do not cut small holes.
        first = len(points)
        for (x, y), color in zip(border, colors[-count:]):
            points.append((x, y, surface.height((x, y)) - .004))
            colors.append(color)
        for i in range(count):
            n = (i + 1) % count
            if min(joins[i], joins[n]) > .996:
                continue
            a, b = first - count + i, first - count + n
            c, d = first + i, first + n
            triangles.extend(((a, b, c), (b, d, c)))
    normals = [[0.0, 0.0, 0.0] for _ in points]
    for number, (a, b, c) in enumerate(triangles):
        normal = cross(subtract(points[c], points[a]), subtract(points[b], points[a]))
        if number < top_face_count and normal[2] <= 0.0:
            raise RuntimeError(f"Folded snow on {surface.house} {surface.kind} at {surface.center}")
        for index in (a, b, c):
            for dimension, value in enumerate(normal):
                normals[index][dimension] += value
    info = {"house": surface.house, "source": surface.source, "seed": seed,
            "centreUEcm": [round(value * 100, 2) for value in points[0]],
            "area_m2": round(polygon_area(border), 4), "max_snow_depth_cm": round(max(thicknesses) * 100, 2)}
    return points, triangles, [unit_vector(normal) if any(normal) else (0, 0, 1) for normal in normals], colors, info


def build_ledges(transfer):
    chunks = {kind: {"kind": kind, "origin": MESH_ORIGIN, "points": [], "triangles": [],
                     "normals": [], "colors": [], "patches": []} for kind in KINDS}
    surfaces = survey(transfer)
    roofs = [surface for surface in surfaces if surface.kind == "roof"]
    for i, surface in enumerate(surfaces):
        x, y, z = surface.center
        featured = all(abs(value - expected) < .015 for value, expected in zip((x, y, z), FEATURED_SILL))
        seed = 95131 + i * 29339
        rng = Random(seed)
        if surface.kind == "sill" and not featured and rng.random() < (.35 if z > .9 else .8):
            continue
        if surface.kind == "cornice" and rng.random() < .19:
            continue
        points, triangles, normals, colors, info = snow_patch(surface, seed, featured, roofs)
        result = chunks[surface.kind]
        offset = len(result["points"])
        result["points"].extend(subtract(point, MESH_ORIGIN) for point in points)
        result["triangles"].extend(tuple(index + offset for index in triangle) for triangle in triangles)
        result["normals"].extend(normals)
        result["colors"].extend(colors)
        result["patches"].append(info)
    report = {
        kind: {"patch_count": len(chunk["patches"]),
               "by_house": dict(Counter(patch["house"] for patch in chunk["patches"])),
               "points": len(chunk["points"]), "triangles": len(chunk["triangles"]), "patches": chunk["patches"]}
        for kind, chunk in chunks.items()
    }
    if not any(all(abs(value * .01 - expected) < .12 for value, expected in zip(row["centreUEcm"], FEATURED_SILL))
               for row in report["sill"]["patches"]):
        raise RuntimeError("The photographed House 5 sill is missing")
    if any(report[kind]["patch_count"] < minimum for kind, minimum in zip(KINDS, (10, 5, 30, 4))):
        raise RuntimeError(f"Insufficient authentic snow substrates: { {k: v['patch_count'] for k, v in report.items()} }")
    return list(chunks.values()), report


def build(context):
    chunks, report = build_ledges(context.project / "Transfer")
    return [(f"House5Snow_{chunk['kind'].title()}", chunk["origin"], chunk, report[chunk["kind"]]) for chunk in chunks]
