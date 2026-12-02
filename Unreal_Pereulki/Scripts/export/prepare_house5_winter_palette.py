"""Prepare local winter base color maps from the original courtyard textures."""

import argparse
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "materials"))
from unity_material_specs import texture_roles


PROFILES = {
    "RedBrick": ("House5_10", .60),
    "LightMasonry": ("House5_7", .32),
    "Plinth": ("House5_11", .46),
}
MATERIAL_FAMILIES = {
    "House5_7": "LightMasonry", "House5_9": "LightMasonry",
    "House5_10": "RedBrick", "House5_19": "RedBrick", "House5_11": "Plinth",
    "RedBrick": "RedBrick", "CreamBrick": "LightMasonry", "DarkPlinth": "Plinth",
}


def keep_chroma(rgb, chroma):
    """Reduce color differences while retaining textured luminance."""
    luma = sum(value * weight for value, weight in zip(rgb, (.2126, .7152, .0722)))
    return tuple(luma + (value - luma) * chroma for value in rgb)


def srgb_to_linear(value):
    return value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4


def linear_to_srgb(value):
    return value * 12.92 if value <= .0031308 else 1.055 * value ** (1 / 2.4) - .055


def write_cube(path, chroma):
    divisions = 32
    axis = [srgb_to_linear(i / divisions) for i in range(divisions + 1)]
    with path.open("w", encoding="ascii", newline="\n") as table:
        table.write(f"LUT_3D_SIZE {len(axis)}\n")
        for b, g, r in product(axis, repeat=3):
            rgb = keep_chroma((r, g, b), chroma)
            table.write(" ".join(f"{linear_to_srgb(value):.8f}" for value in rgb) + "\n")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def prepare(transfer, ffmpeg):
    materials = json.loads((transfer / "Data" / "materials.json").read_text(encoding="utf-8-sig"))["materials"]
    authored = {item["name"]: item for item in materials if item["name"].startswith("House5_")}
    target = transfer / "Courtyard5" / "WinterPalette"
    target.mkdir(parents=True, exist_ok=True)
    manifest = {}
    with TemporaryDirectory(prefix="lut-", dir=target) as cache:
        cache = Path(cache)
        cube = cache / "Palette.cube"
        for profile, (material, chroma) in PROFILES.items():
            ref = texture_roles(authored[material])["Base"]
            original = (transfer / ref["staged_path"]).resolve(strict=True)
            destination = target / f"T_House5_Winter{profile}_BaseColor.png"
            write_cube(cube, chroma)
            subprocess.run(
                [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                 "-threads", "2", "-i", str(original), "-vf",
                 "lut3d=Palette.cube:interp=tetrahedral", "-frames:v", "1",
                 "-pix_fmt", "rgb24", "-threads", "2", "-update", "1", str(destination)],
                cwd=cache, check=True,
            )
            manifest[profile] = {
                "source": ref["staged_path"], "source_sha256": digest(original),
                "file": destination.name, "sha256": digest(destination), "chroma": chroma,
            }
    (target / "Textures.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transfer", type=Path)
    parser.add_argument("--ffmpeg", type=Path, default=Path("C:/ffmpeg/bin/ffmpeg.exe"))
    args = parser.parse_args()
    for profile, texture in prepare(args.transfer.resolve(strict=True), args.ffmpeg.resolve(strict=True)).items():
        print(f"{profile}: {texture['file']} ({texture['sha256']})")


if __name__ == "__main__":
    main()
