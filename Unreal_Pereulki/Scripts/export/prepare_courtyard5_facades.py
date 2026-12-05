"""Build four-face runoff maps using the selected source meshes' actual window sills."""

import argparse
from collections import defaultdict
from importlib.util import module_from_spec, spec_from_file_location
import json
import math
from pathlib import Path
import random
import struct
import sys
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "unreal"))
from transfer_format import MeshData, area_basis, is_mirrored, read_json, transform_point, unit_vector, vector_to_unreal

window_script = spec_from_file_location("source_window_panes", Path(__file__).with_name("extract-window-emitters.py"))
source_windows = module_from_spec(window_script)
window_script.loader.exec_module(source_windows)

BUILDINGS = {
    "House5": "Дом №5 · подробная модель по фотографиям/",
    "NorthWing5": "Building_114788185/",
}
SIZE = (2048, 768)


def source_panes(renderers, meshes, windows, transfer):
    seen = set()
    for row in renderers:
        entry = meshes[row["mesh"]]
        if not entry["hasNormals"] or entry["uvDimensions"][0] < 3 or not windows.intersection(row["materials"]):
            continue
        data = MeshData(entry, transfer / entry["file"])
        transform = row["matrix"]
        basis = area_basis(transform)
        sign = -1.0 if is_mirrored(transform, basis) else 1.0
        for material, (topology, indices) in zip(row["materials"], data.submeshes):
            if material not in windows or topology != "Triangles":
                continue
            for vertices, seed, _ in source_windows.panes(data.vertices, data.uvs[0], indices):
                normal = unit_vector([sign * x for x in transform_point(basis, data.normals[vertices[0]], True)])
                if abs(normal[1]) > .15:
                    continue
                normal = vector_to_unreal(normal)
                points = [vector_to_unreal(transform_point(transform, data.vertices[index]), 100) for index in vertices]
                x, y, z = list(zip(*points))
                width = math.hypot(max(x) - min(x), max(y) - min(y))
                height = max(z) - min(z)
                if not 42 <= width <= 245 or not 45 <= height <= 240:
                    continue
                center = tuple(sum(axis) / len(points) for axis in (x, y))
                sill = min(z)
                cell = tuple(round(value / 10) for value in (*center, sill))
                if cell not in seen:
                    seen.add(cell)
                    yield (*center, sill, normal[0], normal[1], width, seed)


def png_chunk(label, payload):
    return struct.pack(">I", len(payload)) + label + payload + struct.pack(">I", zlib.crc32(label + payload))


def write_mask(path, pixels):
    width, height = SIZE
    data = b"".join(b"\x00" + pixels[i:i + width * 4] for i in range(0, len(pixels), width * 4))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) +
                     png_chunk(b"IDAT", zlib.compress(data, 7)) + png_chunk(b"IEND", b""))


def paint(panes, box, seed):
    width, height = SIZE
    pixels = bytearray(width * height * 4)
    min_x, min_y, min_z, size_x, size_y, size_z = box
    rng = random.Random(seed)
    actual = [0, 0, 0, 0]
    for x, y, sill, normal_x, normal_y, pane_width, _seed_hint in panes:
        if rng.random() < .24:
            continue
        if abs(normal_x) >= abs(normal_y):
            channel, coord, origin, extent = (0 if normal_x >= 0 else 1), y, min_y, size_y
        else:
            channel, coord, origin, extent = (2 if normal_y >= 0 else 3), x, min_x, size_x
        actual[channel] += 1
        for side in (-1, 1):
            if side > 0 and rng.random() < .26:
                continue
            center = coord + side * pane_width * rng.uniform(.26, .44)
            strength = rng.uniform(.23, .79)
            length = rng.uniform(27, 98) * (1.24 if rng.random() < .19 else 1)
            radial = rng.uniform(4.0, 11.5)
            mass = rng.uniform(-5, 5)
            phase = rng.uniform(0, 6.28)
            # Start on the masonry immediately below the source sill. The flow broadens and
            # breaks up across mortar, then fades as the dried runoff is absorbed.
            high = min(height - 1, math.ceil((1 - (sill - length - min_z) / size_z) * height))
            low = max(0, math.floor((1 - (sill + 2 - min_z) / size_z) * height))
            for j in range(low, high + 1):
                h = min_z + size_z * (1 - (j + .5) / height)
                gravity = max(0, min(1, (sill - h) / length))
                fade = (1 - gravity) ** 1.32
                wobble = math.sin(gravity * 6.7 + phase) * (1.2 + gravity * 5.2) + mass * gravity
                at = center + wobble
                spread = radial * (0.72 + gravity * 0.64)
                i0 = max(0, int((at - spread * 2.4 - origin) / extent * width))
                i1 = min(width - 1, math.ceil((at + spread * 2.4 - origin) / extent * width))
                band = max(.5, .82 + .13 * math.sin((sill - h) / 4.7 + phase) + .09 * math.cos(j * 6.87 + phase))
                for i in range(i0, i1 + 1):
                    delta = (origin + extent * (i + .5) / width - at) / spread
                    grain = .77 + .23 * math.sin(i * 2.61 + j * 3.19 + phase)
                    value = int(255 * strength * fade * band * grain * math.exp(-.95 * delta * delta))
                    index = (j * width + i) * 4 + channel
                    pixels[index] = max(pixels[index], value)
    return pixels, actual


def run(project):
    transfer = project / "Transfer"
    target = transfer / "Courtyard5"
    target.mkdir(exist_ok=True)
    scene = read_json(transfer / "Data/street.json")
    materials = read_json(transfer / "Data/materials.json")["materials"]
    windows = {record["id"] for record in materials if record["shader_name"] == "Street/Glass"}
    meshes = {record["id"]: record for record in scene["meshes"]}
    results = {}
    for index, (key, prefix) in enumerate(BUILDINGS.items()):
        rows = [row for row in scene["instances"] if prefix in row["path"] and row["active"] and row["enabled"]
                and not row["forceRenderingOff"] and row["lodLevel"] <= 0 and row["mesh"] in meshes]
        panes = sorted(source_panes(rows, meshes, windows, transfer))
        if len(panes) < 30:
            raise RuntimeError(f"Too few authentic sills resolved for {key}: {len(panes)}")
        x, y, z = tuple(zip(*(row[:3] for row in panes)))
        # 150 cm of margin separates edge masks from texture wrap and allows runoff above ground.
        original_min = (min(x) - 150, min(y) - 150, min(z) - 150)
        extent = (max(x) - min(x) + 300, max(y) - min(y) + 300, max(z) - min(z) + 300)
        coverage, counts = paint(panes, (*original_min, *extent), 723982+index*131)
        image = f"Runoff_{key}.png"
        write_mask(target / image, coverage)
        results[key] = {"prefix": prefix, "image": image, "originUEcm": original_min, "extentUEcm": extent,
                        "authoredSills": len(panes), "paintedSillsByOutwardAxis": counts,
                        "nonzeroMaskPixels": sum(1 for value in coverage if value)}
    manifest = {"sourceSceneSha256": scene["sourceSceneSha256"], "maskSize": SIZE, "facades": results}
    (target / "FacadeRunoff.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    run(cli.parse_args().project)
