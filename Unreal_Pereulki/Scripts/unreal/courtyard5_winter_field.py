"""Rasterize the authored paving, curbs and building footprint into a snow proximity map."""

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import struct
import zlib

from transfer_format import MeshData, transform_point


FIELD_SIZE = 416
FIELD_MIN = -52.0
FIELD_SPAN = 104.0
DISTANCE_RANGE_M = 2.5
SURFACE_MATERIAL_PREFIXES = (
    "referenceasphalt", "referenceserviceasphalt", "referencefootpathasphalt", "referencekerbstone",
    "court 7 ·", "court 7", "mappedparkingasphalt", "redgreyrunningbond", "referenceredpaving",
    "photoredrunningbond", "redbrowncoping", "ivorypaint", "whitewashed", "asphaltarris",
)


def winter_surface_kind(name):
    low = name.casefold()
    if low in {"lawn ground", "raised lawn ground", "court 7 island autumn"}:
        return "lawn"
    if low.startswith(SURFACE_MATERIAL_PREFIXES) or low == "path":
        return "hardscape"
    if low in {"copingblocks", "copingblocksalternate", "copingmortar"}:
        return "hardscape"
    return None


def rasterize(grid, triangle):
    (x0, y0), (x1, y1), (x2, y2) = triangle
    u, v = x1 - x0, y1 - y0
    s, t = x2 - x0, y2 - y0
    det = u*t-v*s
    if abs(det) < 1e-8:
        return 0
    scale = FIELD_SIZE / FIELD_SPAN
    lo_x = max(0, math.floor((min(x0, x1, x2)-FIELD_MIN)*scale-.5))
    hi_x = min(FIELD_SIZE-1, math.ceil((max(x0, x1, x2)-FIELD_MIN)*scale-.5))
    lo_y = max(0, math.floor((min(y0, y1, y2)-FIELD_MIN)*scale-.5))
    hi_y = min(FIELD_SIZE-1, math.ceil((max(y0, y1, y2)-FIELD_MIN)*scale-.5))
    calls = 0
    for j in range(lo_y, hi_y+1):
        delta_y = FIELD_MIN + (j+.5)/scale - y0
        for i in range(lo_x, hi_x+1):
            delta_x = FIELD_MIN + (i+.5)/scale - x0
            a = (delta_x*t-delta_y*s)/det
            b = (u*delta_y-v*delta_x)/det
            if a >= -.001 and b >= -.001 and a+b <= 1.001:
                grid[j*FIELD_SIZE+i] = 1
                calls += 1
    return calls


def proximity(grid):
    size = FIELD_SIZE
    max_cost = int(DISTANCE_RANGE_M * size / FIELD_SPAN * 10)
    result = [0 if cell else max_cost for cell in grid]
    for ys, xs in ((range(size), range(size)), (range(size-1,-1,-1), range(size-1,-1,-1))):
        direction = 1 if xs.step > 0 else -1
        for y in ys:
            for x in xs:
                i = y*size+x
                distance = result[i]
                if 0 <= x-direction < size:
                    distance = min(distance, result[i-direction]+10)
                if 0 <= y-direction < size:
                    prior = i-direction*size
                    distance = min(distance, result[prior]+10)
                    if x > 0:
                        distance = min(distance, result[prior-1]+14)
                    if x < size-1:
                        distance = min(distance, result[prior+1]+14)
                result[i] = distance
    return bytes(round(distance*255/max_cost) for distance in result)


def png_rgb(path, rows):
    def chunk(name, payload):
        value = name + payload
        return struct.pack('!I', len(payload)) + value + struct.pack('!I', zlib.crc32(value))
    png = b'\x89PNG\r\n\x1a\n'
    png += chunk(b'IHDR', struct.pack('!2I5B', FIELD_SIZE, FIELD_SIZE, 8, 2, 0, 0, 0))
    png += chunk(b'IDAT', zlib.compress(b''.join(b'\0'+row for row in rows),9))
    png += chunk(b'IEND', b'')
    path.write_bytes(png)


def make(transfer):
    scene = json.loads((transfer/'Data'/'street.json').read_text(encoding='utf-8-sig'))
    specs = json.loads((transfer/'Data'/'materials.json').read_text(encoding='utf-8-sig'))
    materials = {row['id']: row['name'] for row in specs['materials']}
    meshes = {row['id']: row for row in scene['meshes']}
    hardscape = bytearray(FIELD_SIZE**2)
    lawn = bytearray(FIELD_SIZE**2)
    building = bytearray(FIELD_SIZE**2)
    hits = Counter()
    for row in scene['instances']:
        if not (row['active'] and row['enabled']) or row['lodLevel']>0:
            continue
        slots = {i: winter_surface_kind(materials.get(material,'')) for i,material in enumerate(row['materials'])}
        if not any(slots.values()):
            continue
        x,y,z = row['boundsCenter']; a,b,c = row['boundsSize']
        high = FIELD_MIN+FIELD_SPAN
        if z-c/2>high or z+c/2<FIELD_MIN or x-a/2>high or x+a/2<FIELD_MIN or y-b/2>1.3:
            continue
        mesh = meshes[row['mesh']]
        data = MeshData(mesh, transfer/mesh['file'])
        xyz = [transform_point(row['matrix'],vertex) for vertex in data.vertices]
        for i,(topology,indices) in enumerate(data.submeshes):
            kind = slots.get(i)
            if kind is None or topology!='Triangles':
                continue
            for j,k,l in zip(indices[::3],indices[1::3],indices[2::3]):
                u,v,w = xyz[j],xyz[k],xyz[l]
                if max(u[1],v[1],w[1]) > 1.6:
                    continue
                if max(u[2],v[2],w[2])<FIELD_MIN or min(u[2],v[2],w[2])>high or max(u[0],v[0],w[0])<FIELD_MIN or min(u[0],v[0],w[0])>high:
                    continue
                triangle = ((u[2],u[0]),(v[2],v[0]),(w[2],w[0]))
                hits[kind] += rasterize(hardscape if kind=='hardscape' else lawn, triangle)
    for row in scene['colliders']:
        if row['name']!='Дом №5 · подробная модель по фотографиям' or row['type']!='BoxCollider' or not row['active'] or not row['enabled']:
            continue
        center = row['center']; size = row['size']
        xs = (center[0]-size[0]/2, center[0]+size[0]/2)
        zs = (center[2]-size[2]/2, center[2]+size[2]/2)
        corners = [transform_point(row['matrix'],(x,center[1]-size[1]/2,z)) for x,z in ((xs[0],zs[0]),(xs[1],zs[0]),(xs[1],zs[1]),(xs[0],zs[1]))]
        uv = [(point[2],point[0]) for point in corners]
        hits['building'] += rasterize(building,(uv[0],uv[1],uv[2])) + rasterize(building,(uv[0],uv[2],uv[3]))
    if not all(hits[name]>0 for name in ('lawn','hardscape','building')):
        raise RuntimeError(f"Incomplete coverage source: {hits}")
    distance_hardscape = proximity(hardscape)
    distance_building = proximity(building)
    rows=[]
    for y in range(FIELD_SIZE):
        row=bytearray()
        for x in range(FIELD_SIZE):
            i=y*FIELD_SIZE+x
            row.extend((distance_hardscape[i],distance_building[i],255 if lawn[i] else 0))
        rows.append(row)
    target=transfer/'Courtyard5'/'Winter'/'House5SnowProximity.png'
    target.parent.mkdir(parents=True,exist_ok=True)
    png_rgb(target,rows)
    report={'size':[FIELD_SIZE,FIELD_SIZE], 'worldMinimumM':[FIELD_MIN,FIELD_MIN], 'worldSpanM':FIELD_SPAN,
            'distanceRangeM':DISTANCE_RANGE_M, 'channels':['hardscapeDistance','plinthDistance','lawnFootprint'],
            'sourceSceneSha256':scene['sourceSceneSha256'],
            'rasterCells':{'hardscape':sum(hardscape),'building':sum(building),'lawn':sum(lawn)}}
    target.with_suffix('.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return target,report


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('transfer',type=Path)
    args=parser.parse_args()
    print(*make(args.transfer))
