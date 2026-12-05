"""Extract the supplied snow scans and export their UVs and normals for Unreal."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from math import hypot
from pathlib import Path
from statistics import median
import sys
from zipfile import ZipFile

import bpy


SCANS = {
    "SnowEmbankment": ("uhuldcyfa", "Snow_Embankment"),
    "SnowPile": ("xgxhcjxqx", "Snow_Pile"),
}


def make_geometry(filename):
    for actor in list(bpy.data.objects):
        bpy.data.objects.remove(actor, do_unlink=True)
    bpy.ops.import_scene.fbx(filepath=str(filename), use_custom_normals=True)
    meshes = [actor for actor in bpy.context.scene.objects if actor.type == "MESH"]
    if len(meshes) != 1:
        raise RuntimeError(f"Expected a single authored snow scan in {filename}")
    actor = meshes[0]
    mesh = actor.data
    mesh.calc_loop_triangles()
    if not mesh.uv_layers.active or not mesh.loop_triangles:
        raise RuntimeError(f"No rendered triangles or UVs in {filename}")
    points = [tuple(actor.matrix_world @ vertex.co) for vertex in mesh.vertices]
    lo = [min(axis) for axis in zip(*points)]
    hi = [max(axis) for axis in zip(*points)]
    normal_transform = actor.matrix_world.to_3x3().inverted().transposed()
    # Make the longest side local X. Reflect the transverse axis into Unreal's basis.
    long_x = hi[0] - lo[0] >= hi[1] - lo[1]

    def basis(v):
        return (v[0], -v[1], v[2]) if long_x else (v[1], v[0], v[2])

    edges = Counter(tuple(sorted((a, b))) for face in mesh.loop_triangles
                    for a, b in zip(face.vertices, (*face.vertices[1:], face.vertices[0])))
    edge_vertices = {index for edge, count in edges.items() if count == 1 for index in edge}
    if not edge_vertices:
        raise RuntimeError(f"Expected an open contact skirt on {filename}")
    contact_z = median(points[i][2] for i in edge_vertices)
    ceiling = hi[2] - contact_z
    if not .05 < ceiling < 5 or hi[0] - lo[0] > 20 or hi[1] - lo[1] > 20:
        raise RuntimeError(f"Unexpected scale for {filename}: {lo} to {hi}")
    center = ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, contact_z)
    local = [basis(tuple(p - c for p, c in zip(point, center))) for point in points]
    uv_layer = mesh.uv_layers.active.data
    data = {key: [] for key in ("points", "triangles", "normals", "colors", "uv0")}
    seen = {}
    rim = []
    for face in mesh.loop_triangles:
        corners = []
        for loop in face.loops:
            vertex = mesh.loops[loop].vertex_index
            u, v = uv_layer[loop].uv
            uv = (round(u, 7), round(1 - v, 7))
            n = basis((normal_transform @ mesh.corner_normals[loop].vector).normalized())
            key = (vertex, uv, tuple(round(value, 6) for value in n))
            if key not in seen:
                seen[key] = len(data["points"])
                position = tuple(round(value, 7) for value in local[vertex])
                edge_height = min(1., max(0., position[2] / min(.34, ceiling * .56)))
                data["points"].append(position)
                data["normals"].append(n)
                data["uv0"].append(uv)
                data["colors"].append((edge_height, 0., 0., 1.))
            corners.append(seen[key])
        if len(set(corners)) != 3:
            raise RuntimeError(f"Degenerate snow scan triangle in {filename}")
        data["triangles"].append(corners)
        for ia, ib in ((0, 1), (1, 2), (2, 0)):
            edge = tuple(sorted((face.vertices[ia], face.vertices[ib])))
            if edges[edge] == 1:
                rim.append((corners[ia], corners[ib]))
    data["scan_triangle_count"] = len(data["triangles"])
    # The untouched scan surface is open. Extend its rim below the ground so a
    # clipped side cannot expose a floating edge beside a curb.
    bottom = min(point[2] for point in local) - .03
    for ia, ib in rim:
        a, b = (data["points"][index] for index in (ia, ib))
        dx, dy = b[0] - a[0], b[1] - a[1]
        span = hypot(dx, dy)
        if span < .0001:
            continue
        first = len(data["points"])
        ua, ub = (data["uv0"][i] for i in (ia, ib))
        du, dv = ub[0] - ua[0], ub[1] - ua[1]
        uv_span = max(.0001, hypot(du, dv))
        shift = (-.022 * dv / uv_span, .022 * du / uv_span)
        data["points"].extend((b, a, (a[0], a[1], bottom), (b[0], b[1], bottom)))
        data["normals"].extend(((-dy / span, dx / span, 0.),) * 4)
        data["colors"].extend((data["colors"][ib], data["colors"][ia], (0., 0., 0., 1.), (0., 0., 0., 1.)))
        data["uv0"].extend((ub, ua, (ua[0] + shift[0], ua[1] + shift[1]),
                               (ub[0] + shift[0], ub[1] + shift[1])))
        data["triangles"].extend(((first, first + 1, first + 2), (first, first + 2, first + 3)))
    data["bounds"] = [[min(axis) for axis in zip(*data["points"])], [max(axis) for axis in zip(*data["points"])]]
    data["contact_range_m"] = [min(local[i][2] for i in edge_vertices), max(local[i][2] for i in edge_vertices)]
    return data


def prepare(downloads, destination):
    for name, (catalog_id, label) in SCANS.items():
        archive = downloads / f"{label.lower()}_{catalog_id}_high.zip"
        folder = destination / name
        folder.mkdir(parents=True, exist_ok=True)
        stem = f"{label}_{catalog_id}_High"
        files = [f"{stem}.fbx"] + [f"{stem}_4K_{role}.jpg" for role in ("BaseColor", "Normal", "Roughness")]
        hashes = {}
        with ZipFile(archive) as zipper:
            record = json.loads(zipper.read(f"{catalog_id}.json"))
            if record["id"] != catalog_id:
                raise RuntimeError(f"Unexpected scan in {archive}")
            for i, member in enumerate(files):
                payload = zipper.read(member)
                target = folder / (f"{name}.fbx" if not i else member.rsplit("_", 1)[-1])
                target.write_bytes(payload)
                hashes[target.name] = sha256(payload).hexdigest()
        geometry = make_geometry(folder / f"{name}.fbx")
        geometry.update(asset_id=catalog_id, name=record["name"], sources=hashes)
        (folder / "Mesh.json").write_text(json.dumps(geometry, separators=(",", ":")), encoding="utf-8")
        print(f"{name}: {len(geometry['triangles'])} triangles, bounds {geometry['bounds']}, "
              f"contact {geometry['contact_range_m']}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("downloads", type=Path)
    parser.add_argument("destination", type=Path)
    options = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    prepare(options.downloads.resolve(), options.destination.resolve())
