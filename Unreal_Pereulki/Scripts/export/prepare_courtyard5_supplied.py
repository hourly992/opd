"""Prepare the three user-supplied 8K winter material archives for Unreal."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
from zipfile import ZipFile


ARCHIVES = {
    "snow_02": ("snow_02_8k.blend.zip", "lawn"),
    "snow_01": ("snow_01_8k.blend.zip", "courtyard_asphalt"),
    "asphalt_snow": ("asphalt_snow_8k.blend.zip", "road"),
}
MAPS = {
    "Color": ("diff", "scale=2048:-2:flags=area,format=rgb24", "sRGB"),
    "NormalDX": ("nor_gl", "scale=2048:-2:flags=area,format=gbrp,lutrgb=g=negval,format=rgb24", "DirectX linear"),
    "Roughness": ("rough", "scale=2048:-2:flags=area,format=gray", "linear"),
}
PNG = b"\x89PNG\r\n\x1a\n"


def dimensions(filename):
    with filename.open("rb") as stream:
        header = stream.read(29)
    if header[:8] != PNG or header[12:16] != b"IHDR":
        raise RuntimeError(f"Conversion did not write a PNG: {filename}")
    width, height, depth, layout = struct.unpack(">IIBB", header[16:26])
    if max(width, height) > 2048 or depth != 8 or layout not in (0, 2):
        raise RuntimeError(f"Unexpected PNG output format: {filename} ({width}x{height}, {depth}bit, type {layout})")
    return [width, height]


def convert(ffmpeg, archive, member, image_filter, output):
    prefix = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-threads", "2"]
    encoding = ["-frames:v", "1", "-filter_threads", "1", "-vf", image_filter, "-threads", "1",
                "-compression_level", "4", "-update", "1", str(output)]
    if member.filename.endswith(".exr"):
        # This FFmpeg build can't probe these 8K EXR members from a pipe.
        # Keep just the current source member on disk and remove it before proceeding.
        source_file = output.with_suffix(".exr")
        try:
            with archive.open(member) as source, source_file.open("wb") as staged:
                shutil.copyfileobj(source, staged, length=1024 * 1024)
            subprocess.run([*prefix, "-i", str(source_file), *encoding], check=True)
        finally:
            source_file.unlink(missing_ok=True)
    else:
        with subprocess.Popen([*prefix, "-f", "jpeg_pipe", "-i", "pipe:0", *encoding],
                              stdin=subprocess.PIPE) as process:
            try:
                with archive.open(member) as source:
                    shutil.copyfileobj(source, process.stdin, length=1024 * 1024)
            finally:
                process.stdin.close()
            if process.wait():
                raise RuntimeError(f"Conversion failed for {member.filename}")
    return dimensions(output)


def prepare(downloads, target, ffmpeg):
    target.mkdir(parents=True, exist_ok=True)
    manifest = {"schema": 1, "materials": {}}
    with tempfile.TemporaryDirectory(prefix="texture_stage_", dir=target) as directory:
        staging = Path(directory)
        for key, (filename, use) in ARCHIVES.items():
            source = downloads / filename
            result = {"archive": filename, "surface": use, "maps": {}}
            with ZipFile(source) as archive:
                members = archive.infolist()
                for role, (suffix, image_filter, color_space) in MAPS.items():
                    stem = f"{key}_{suffix}_8k"
                    matches = [member for member in members if Path(member.filename).stem == stem]
                    if len(matches) != 1:
                        raise RuntimeError(f"Expected one {stem} in {filename}, found {len(matches)}")
                    member = matches[0]
                    output = staging / f"{key}_{role}.png"
                    size = convert(ffmpeg, archive, member, image_filter, output)
                    result["maps"][role] = {"file": output.name, "member": member.filename,
                                            "dimensions": size, "colorSpace": color_space,
                                            "sha256": hashlib.sha256(output.read_bytes()).hexdigest()}
                    print(f"{filename}: {member.filename} -> {output.name} ({size[0]}x{size[1]})", flush=True)
            manifest["materials"][key] = result
        for filename in staging.glob("*.png"):
            filename.replace(target / filename.name)
        receipt = staging / "Materials.json"
        receipt.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        receipt.replace(target / receipt.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("downloads", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--ffmpeg", type=Path, default=Path(r"C:\ffmpeg\bin\ffmpeg.exe"))
    args = parser.parse_args()
    prepare(args.downloads, args.target, args.ffmpeg)
