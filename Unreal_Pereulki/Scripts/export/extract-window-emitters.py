"""Resolve original authored window panes from Unity mesh payloads and Street/Glass material slots."""

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'unreal'))
from transfer_format import MeshData, area_basis, is_mirrored, read_json, transform_point, unit_vector, vector_to_unreal


def panes(vertices, uvs, triangles):
    roots = {}
    candidates = []

    def root(vertex):
        while roots[vertex] != vertex:
            roots[vertex] = roots[roots[vertex]]
            vertex = roots[vertex]
        return vertex

    for a, b, c in zip(triangles[::3], triangles[1::3], triangles[2::3]):
        seed = uvs[a][2]
        if seed <= .000001 or uvs[b][2] != seed or uvs[c][2] != seed:
            continue
        candidates.append((a, b, c, seed))
        for vertex in (a, b, c):
            roots.setdefault(vertex, vertex)
        root_a = root(a)
        roots[root(b)] = root_a
        roots[root(c)] = root_a

    by_pane = defaultdict(list)
    for vertex in roots:
        by_pane[root(vertex)].append(vertex)
    found = set()
    for a, b, c, seed in candidates:
        key = root(a)
        if key in found or len(by_pane[key]) < 4:
            continue
        ab_u, ab_v = (uvs[b][i] - uvs[a][i] for i in (0, 1))
        ac_u, ac_v = (uvs[c][i] - uvs[a][i] for i in (0, 1))
        determinant = ab_u * ac_v - ac_u * ab_v
        if abs(determinant) < 1e-8:
            continue
        origin = []
        u, v = uvs[a][:2]
        for at, second, third in zip(vertices[a], vertices[b], vertices[c]):
            ab, ac = second - at, third - at
            along_u = (ab * ac_v - ac * ab_v) / determinant
            along_v = (ac * ab_u - ab * ac_u) / determinant
            origin.append(at - along_u * u - along_v * v)
        found.add(key)
        yield by_pane[key], seed, origin


def source_rows(transfer):
    scene = read_json(transfer / 'Data' / 'street.json')
    materials = read_json(transfer / 'Data' / 'materials.json')['materials']
    window_materials = {material['id'] for material in materials if material['shader_name'] == 'Street/Glass'}
    entries = {mesh['id']: mesh for mesh in scene['meshes']}
    renderers = defaultdict(list)
    for row in scene['instances']:
        if row['active'] and row['enabled'] and not row['forceRenderingOff'] and row['lodLevel'] <= 0:
            if window_materials.intersection(row['materials']):
                renderers[row['mesh']].append(row)

    seen = set()
    for mesh_id, instances in renderers.items():
        entry = entries[mesh_id]
        if not entry['hasNormals'] or entry['uvDimensions'][0] < 3:
            continue
        mesh = MeshData(entry, transfer / entry['file'])
        windows = {}
        for row in instances:
            transform = row['matrix']
            cofactors = area_basis(transform)
            sign = -1.0 if is_mirrored(transform, cofactors) else 1.0
            for slot, (topology, triangles) in enumerate(mesh.submeshes):
                if topology != 'Triangles' or slot >= len(row['materials']) or row['materials'][slot] not in window_materials:
                    continue
                if slot not in windows:
                    windows[slot] = list(panes(mesh.vertices, mesh.uvs[0], triangles))
                for indices, seed, origin in windows[slot]:
                    normal = unit_vector([axis * sign for axis in transform_point(cofactors, mesh.normals[indices[0]], True)])
                    if sum(axis ** 2 for axis in normal) < .99 or abs(normal[1]) > .15:
                        continue
                    points = [transform_point(transform, mesh.vertices[index]) for index in indices]
                    axes = list(zip(*points))
                    dx, height, dz = (max(axis) - min(axis) for axis in axes)
                    width = math.hypot(dx, dz)
                    if not .45 <= width <= 2.35 or not .45 <= height <= 2.35:
                        continue
                    center = [sum(axis) / len(indices) for axis in axes]
                    identity = tuple(round(axis * 5.0) for axis in center)
                    if identity in seen:
                        continue
                    seen.add(identity)
                    yield (*vector_to_unreal(center, 100.0), *vector_to_unreal(normal), width * 100.0,
                           height * 100.0, seed, *vector_to_unreal(transform_point(transform, origin), 100.0))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('transfer', type=Path)
    args = parser.parse_args()
    rows = list(source_rows(args.transfer))
    target = args.transfer / 'SourceEvidence' / 'WindowEmitters.json'
    text = '{"coordinates":"UE world cm","emitters":[\n' + ',\n'.join(json.dumps(row) for row in rows) + '\n]}\n'
    target.write_text(text, encoding='utf-8')
    print(f'Exported {len(rows)} original window pane candidates to {target}')


if __name__ == '__main__':
    main()
