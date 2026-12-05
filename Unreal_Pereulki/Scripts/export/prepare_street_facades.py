"""Подготавливает только новые карты цвета к зимней палитре фасадов Street."""

import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from prepare_house5_winter_palette import digest, write_cube
from unity_material_specs import texture_roles


PROFILES = {
    "BackgroundMasonry": ("Brick1", .32),
    "MutedGreenPlinth": ("TurquoisePlinth", .38),
    "JambStone": ("Court7JambStone", .32),
}


def prepare(transfer, ffmpeg):
    records = json.loads((transfer / "Data" / "materials.json").read_text(encoding="utf-8-sig"))["materials"]
    sources = {row["name"]: row for row in records}
    output = transfer / "StreetFacadePalette"
    output.mkdir(exist_ok=True)
    manifest = {}
    with TemporaryDirectory(prefix="lut-", dir=output) as temp:
        cube = Path(temp) / "Palette.cube"
        for profile, (name, chroma) in PROFILES.items():
            reference = texture_roles(sources[name])["Base"]["staged_path"]
            original = (transfer / reference).resolve(strict=True)
            dest = output / f"T_StreetWinter_{profile}_BaseColor.png"
            write_cube(cube, chroma)
            subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                            "-threads", "2", "-i", str(original), "-vf", "lut3d=Palette.cube:interp=tetrahedral",
                            "-frames:v", "1", "-pix_fmt", "rgb24", "-threads", "2", "-update", "1", str(dest)],
                           cwd=temp, check=True)
            manifest[profile] = {"source": reference, "source_sha256": digest(original), "file": dest.name,
                                 "sha256": digest(dest), "chroma": chroma}
    (output / "Textures.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transfer", type=Path)
    parser.add_argument("--ffmpeg", type=Path, default=Path("C:/ffmpeg/bin/ffmpeg.exe"))
    args = parser.parse_args()
    prepare(args.transfer.resolve(strict=True), args.ffmpeg.resolve(strict=True))
