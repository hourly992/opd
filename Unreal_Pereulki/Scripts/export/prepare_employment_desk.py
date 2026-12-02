"""Transfer the Unity menu desk and bake its paper, contact shadow and pen sprites."""

import argparse
from math import cos, exp, sin, sqrt
from pathlib import Path
from random import Random
from shutil import copyfile
from struct import pack
from zlib import compress, crc32


def clamp(value):
    return max(0., min(1., value))


def blend(a, b, weight):
    return tuple(left + (right - left) * weight for left, right in zip(a, b))


def write_sprite(path, width, height, pixel):
    def chunk(name, data):
        body = name + data
        return pack(">I", len(data)) + body + pack(">I", crc32(body))

    scanlines = bytearray()
    for y in range(height):
        scanlines.append(0)
        for x in range(width):
            scanlines.extend(round(255 * clamp(channel)) for channel in pixel(x, height - 1 - y))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
                     + chunk(b"IDAT", compress(scanlines, 9)) + chunk(b"IEND", b""))


def make_paper(folder):
    width, height = 384, 544
    fibers = Random(173)

    def pixel(x, y):
        light = .916 + .077 * (1 - x / width) + .029 * y / height
        grain = .985 + .029 * fibers.random()
        ripple = 1 + .0035 * sin(y * .16 + sin(x * .013))
        value = light * grain * ripple
        return value, value * .965, value * .884, 1

    write_sprite(folder / "EmploymentPaper.png", width, height, pixel)
    width, height = 160, 224

    def shadow(x, y):
        dx = max(0, 8 - min(x, width - 1 - x))
        dy = max(0, 8 - min(y, height - 1 - y))
        return .065, .036, .022, .68 * exp(-.079 * (dx * dx + dy * dy))

    write_sprite(folder / "EmploymentPaperShadow.png", width, height, shadow)


def pen(x, y):
    # Keep the original blue barrel, steel tip, grip and clip, at twice the source raster density.
    x, y = x / 2, y / 2
    if x < 33:
        radius = 1.1 + 7.6 * clamp((x - 2) / 31)
        base = (.29, .30, .30) if x < 6 else (.61, .63, .64)
    elif x < 92:
        radius = 9.4 - .5 * cos((x - 33) * .19)
        base = blend((.11, .15, .19), (.19, .24, .29), .44 + .39 * cos((x - 33) * .83))
    elif x < 273:
        radius = 9 if x < 264 else 9 - 2.6 * clamp((x - 264) / 9)
        base = (.63, .64, .65) if x < 97 or x > 261 else (.13, .22, .32)
    else:
        radius = 5.4 - 1.1 * clamp((x - 283) / 4)
        base = (.64, .64, .62)
    axis = (y - 17) / radius
    form = sqrt(max(0, 1 - axis * axis))
    streak = .29 * exp(-((axis - .48) * 5) ** 2)
    shade = tuple(channel * (.51 + .64 * form + .16 * axis) + light * streak
                  for channel, light in zip(base, (1., .92, .76)))
    alpha = clamp((radius + .38 - abs(y - 17)) * 2)
    if 208 < x < 267:
        width = min(2.5, (x - 208) * .27)
        clip = clamp((width + .28 - abs(y - (26.9 + .043 * (x - 208)))) * 2)
        metal = blend((.45, .44, .39), (.78, .76, .66), clamp((y - 25) * .20))
        shade = blend(shade, metal, clip)
        alpha = max(alpha, clip)
    return *shade, alpha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("unity_desk", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    source = args.unity_desk.resolve(strict=True)
    target = (args.output / "EmploymentDesk.png").resolve()
    if source != target:
        copyfile(source, target)
    make_paper(args.output)
    write_sprite(args.output / "EmploymentPen.png", 576, 76, pen)


if __name__ == "__main__":
    main()
