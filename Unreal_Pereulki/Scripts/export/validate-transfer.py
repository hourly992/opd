"""Validate the Unity transfer manifest and its binary mesh/foliage payloads."""

import argparse
import hashlib
import json
import math
import struct
from collections import Counter
from pathlib import Path


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def filesize(path):
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return None


def mesh_size(mesh):
    stride = 12 + 12 * mesh["hasNormals"] + 16 * mesh["hasTangents"] + 4 * mesh["hasColors"]
    stride += 4 * sum(mesh["uvDimensions"])
    return mesh["vertexCount"] * stride + 4 * sum(part["indexCount"] for part in mesh["submeshes"])


def shear(matrix):
    columns = [tuple(matrix[index] for index in (column, 4 + column, 8 + column)) for column in range(3)]
    norms = [math.sqrt(sum(value ** 2 for value in column)) for column in columns]
    if min(norms) == 0.0:
        return 0.0
    return max(abs(sum(a * b for a, b in zip(columns[i], columns[j]))) / (norms[i] * norms[j])
               for i, j in ((0, 1), (0, 2), (1, 2)))


def validate(transfer, scene_name, source_scene):
    scene = load_json(transfer / 'Data' / f'{scene_name.lower()}.json')
    material_manifest = load_json(transfer / 'Data' / 'materials.json')
    objects = {item['id']: item for item in scene['objects']}
    meshes = {item['id']: item for item in scene['meshes']}
    materials = {item['id'] for item in material_manifest['materials']}
    problems = []
    mesh_bytes = 0
    for mesh in meshes.values():
        path = transfer / mesh['file']
        expected = mesh_size(mesh)
        actual = filesize(path)
        if expected != actual or expected != mesh['bytes']:
            problems.append(f"Mesh {mesh['id']} expected {expected} bytes; got {actual}")
        else:
            mesh_bytes += actual
        if not all(0 <= dimension <= 4 for dimension in mesh['uvDimensions']):
            problems.append(f"Mesh {mesh['id']} has invalid UV metadata.")

    instances = scene['instances']
    colliders = scene['colliders']
    foliage = scene['foliage']
    rendered = [item for item in instances if item['active'] and item['enabled'] and not item['forceRenderingOff'] and item['lodLevel'] <= 0]
    linked_renderers = instances + [part for batch in foliage for part in batch['parts']]
    linked_renderers += [part for prefab in scene['prefabs'] for part in prefab['parts']]
    for item in linked_renderers:
        if item['mesh'] not in meshes:
            problems.append(f"Renderer {item['name']} references absent mesh {item['mesh']}.")
        for material in item['materials']:
            if material and material not in materials:
                problems.append(f"Renderer {item['name']} references absent material {material}.")
    for item in colliders:
        if item['mesh'] and item['mesh'] not in meshes:
            problems.append(f"Collider {item['name']} references absent mesh {item['mesh']}.")

    for batch in foliage:
        expected = batch['count'] * struct.calcsize('<6f')
        actual = filesize(transfer / batch['file'])
        if actual != expected:
            problems.append(f"Foliage {batch['id']} expected {expected} bytes; got {actual}.")
    for key in ('objects', 'meshes', 'instances', 'colliders', 'lights', 'foliage'):
        unique = {item['id'] for item in scene[key]}
        if len(unique) != len(scene[key]):
            problems.append(f"Duplicate IDs in {key}: {len(scene[key]) - len(unique)}.")
    if source_scene:
        actual_hash = hashlib.sha256(source_scene.read_bytes()).hexdigest()
        if actual_hash != scene['sourceSceneSha256']:
            problems.append(f"Source scene SHA-256 mismatch: {actual_hash}.")

    cleanup = scene['cleanup']
    if cleanup['itemObjects']:
        for object_id in cleanup['itemObjects'] + [cleanup['arrivalObject'], cleanup['playerObject'], cleanup['viewObject']]:
            if object_id not in objects:
                problems.append(f"Cleanup object {object_id} is missing.")
    return {
        'sourceScene': scene['scene'],
        'sourceSceneSha256': scene['sourceSceneSha256'],
        'unityVersion': scene['unityVersion'],
        'objects': len(objects),
        'activeObjects': sum(item['active'] for item in scene['objects']),
        'meshCount': len(meshes),
        'meshBytes': mesh_bytes,
        'meshVertices': sum(mesh['vertexCount'] for mesh in meshes.values()),
        'rendererInstances': len(instances),
        'visibleRendererInstancesAtLod0': len(rendered),
        'rendererInstancesWithShear': [{ 'path': item['path'], 'shear': shear(item['matrix']) }
                                       for item in rendered if shear(item['matrix']) > 1e-4],
        'collisionComponents': len(colliders),
        'activeCollisionTypes': Counter(item['type'] for item in colliders if item['active'] and item['enabled']),
        'lightComponents': len(scene['lights']),
        'activeLightTypes': Counter(item['type'] for item in scene['lights'] if item['active'] and item['enabled']),
        'foliageTransforms': sum(batch['count'] for batch in foliage if batch['active'] and batch['enabled']),
        'foliageBatches': len(foliage),
        'decalComponents': len(scene['decals']),
        'particleComponents': len(scene['particles']),
        'materials': len(materials),
        'cleanupItemNames': [objects[key]['name'] for key in cleanup['itemObjects'] if key in objects],
        'arrival': objects.get(cleanup['arrivalObject'], {}),
        'exportIssues': Counter(issue['code'] for issue in scene['issues']),
        'integrityFailures': problems,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('transfer', type=Path)
    parser.add_argument('--scene', default='Street')
    parser.add_argument('--source-scene', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    result = validate(args.transfer, args.scene, args.source_scene)
    output = json.dumps(result, ensure_ascii=False, indent=2)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(output + '\n', encoding='utf-8')
    else:
        print(output)
    return int(bool(result['integrityFailures']))


if __name__ == '__main__':
    raise SystemExit(main())
