"""Извлекает PBR-карты из пользовательского архива ambientCG Snow004_8K-JPG."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile


CHANNELS = ("Color", "NormalDX", "Roughness")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare(archive, transfer, ffmpeg):
    output = transfer / "SnowTrial" / "Snow004"
    output.mkdir(parents=True, exist_ok=True)
    metadata = {"source": "https://ambientcg.com/view?id=Snow004", "asset": "Snow004",
                "archive_sha256": digest(archive), "size": 2048, "maps": {}}
    with ZipFile(archive) as source, TemporaryDirectory(prefix="stage-", dir=output) as temp:
        staging = Path(temp)
        for channel in CHANNELS:
            entry = "Snow004_8K-JPG_" + channel + ".jpg"
            name = f"T_Snow004_{channel}.png"
            target = staging / name
            command = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-threads", "2",
                       "-f", "image2pipe", "-vcodec", "mjpeg", "-i", "pipe:0",
                       "-vf", "scale=2048:2048:flags=area", "-frames:v", "1",
                       "-pix_fmt", "gray" if channel == "Roughness" else "rgb24",
                       "-threads", "2", "-update", "1", str(target)]
            with source.open(entry) as image, subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
                try:
                    shutil.copyfileobj(image, encoder.stdin, 1 << 20)
                finally:
                    encoder.stdin.close()
                if encoder.wait() or not target.is_file():
                    raise RuntimeError(f"Не удалось подготовить {entry}.")
            metadata["maps"][channel] = {"entry": entry, "filename": name, "sha256": digest(target)}
        for item in metadata["maps"].values():
            (staging / item["filename"]).replace(output / item["filename"])
    (output / "Source.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("transfer", type=Path)
    parser.add_argument("--ffmpeg", type=Path, default=Path("C:/ffmpeg/bin/ffmpeg.exe"))
    args = parser.parse_args()
    prepare(args.archive.resolve(strict=True), args.transfer.resolve(strict=True), args.ffmpeg.resolve(strict=True))
