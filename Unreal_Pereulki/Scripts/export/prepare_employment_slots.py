"""Bake the charred wood markings and the brass switch on the signing desk."""

import argparse
from math import exp, hypot, sin
from pathlib import Path
from shutil import copyfile
import subprocess
from tempfile import TemporaryDirectory

from prepare_employment_desk import clamp, write_sprite


SCALE = 3
SLOT = (86, 62)
SWITCH = (270, 61)


def smooth(lo, hi, value):
    t = clamp((value - lo) / (hi - lo))
    return t * t * (3 - 2 * t)


def rounded(x, y, center, half_size, radius):
    dx = abs(x - center[0]) - half_size[0] + radius
    dy = abs(y - center[1]) - half_size[1] + radius
    return hypot(max(dx, 0), max(dy, 0)) + min(max(dx, dy), 0) - radius


def segment(x, y, start, end):
    dx, dy = end[0] - start[0], end[1] - start[1]
    px, py = x - start[0], y - start[1]
    along = clamp((px * dx + py * dy) / (dx * dx + dy * dy))
    return hypot(px - along * dx, py - along * dy)


def glaze(under, color, alpha):
    # Accumulate unassociated alpha for Slate's normal blend over the photographs.
    strength = alpha + under[3] * (1 - alpha)
    if strength <= 1e-6:
        return (*color, 0)
    return (*(base + (top - base) * alpha / strength for base, top in zip(under[:3], color)), strength)


def save(path, size, draw):
    width, height = (side * SCALE for side in size)
    write_sprite(path, width, height,
                 lambda x, y: draw((x + .5) / SCALE, (height - y - .5) / SCALE))


class InkMask:
    def __init__(self, process, cache, size, text, pixels, offset=0, thickness=0):
        self.width, self.height = (side * SCALE for side in size)
        (cache / "Glyph.txt").write_text(text, encoding="utf-8")
        flags = f"fontfile=PTSans.ttf:textfile=Glyph.txt:fontsize={pixels * SCALE}:fontcolor=white"
        self.pixels = process(
            "-f", "lavfi", "-i", f"color=black:s={self.width}x{self.height},format=gray",
            "-vf", f"drawtext={flags}:x=(w-tw)/2:y=(h-th)/2+{offset * SCALE}:borderw={thickness}:bordercolor=white",
            "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1",
        )
        if len(self.pixels) != self.width * self.height or max(self.pixels) < 225:
            raise RuntimeError(f"Unable to render the engraving mask for {text}")

    def __call__(self, x, y):
        px, py = int(x * SCALE), int(y * SCALE)
        if 0 <= px < self.width and 0 <= py < self.height:
            return self.pixels[py * self.width + px] / 255
        return 0


def texture_noise(x, y):
    return .57 * sin(x * 14.3 + y * 31.7) * sin(x * 8.3 - y * 22.1) + +        .43 * sin(x * 37.19 + y * 51.13)


def engraving(coverage, x, y, grain, heat=0):
    # The near edge catches the charred shadow. The far inner slope picks up the lamp.
    ink = coverage(x, y)
    near = coverage(x + .52, y + .81)
    far = coverage(x - .52, y - .81)
    charring = clamp(heat + .17 * max(0, near - ink)) * (.90 + .10 * grain)
    result = (.24, .085, .027, charring)
    rim = max(0, ink - far) * (.145 + .052 * grain)
    result = glaze(result, (.79, .53, .32), rim)
    pits = clamp((.76 + .135 * grain) * ink - rim * .77)
    return glaze(result, (.075, .029, .012), pits)


def make_slot(number, glyph, board, x_on_desk):
    def contour(x, y):
        grain = texture_noise(x + x_on_desk, y)
        return rounded(x, y, (43, 28.5), (35.8, 21.3), 5.2) + .21 * grain

    def coverage(x, y):
        border = 1 - smooth(1.0, 1.65, abs(contour(x, y)))
        return max(border, glyph(x, y))

    def draw(x, y):
        depth = contour(x, y)
        gx, gy = int(x_on_desk + x), int(643 + y)
        fiber = board[gy * 1600 + gx] - (board[(gy - 2) * 1600 + gx] + board[(gy + 2) * 1600 + gx]) * .5
        grain = .70 * texture_noise(gx, gy) + .30 * (2 * clamp(.5 + fiber / 21) - 1)
        haze = .19 * exp(-((abs(depth) - .8) / 2.23) ** 2)
        shade = .055 * (1 - smooth(-3.3, -.35, depth))
        return engraving(coverage, x, y, grain, haze + shade)

    return f"EmploymentDeskSlot{number}.png", draw


def occupied_mark(x, y):
    def strokes(px, py):
        dist = min(segment(px, py, (4.4, 4.2), (13.5, 13.1)),
                   segment(px, py, (13.5, 4.6), (4.7, 13.7)))
        return 1 - smooth(1.03, 1.54, dist)
    return engraving(strokes, x, y, texture_noise(x, y), .095 * strokes(x - .72, y - .36))


def selection_pin(x, y):
    r = hypot(x - 7.5, y - 6.6)
    shadow = .45 * (1 - smooth(3.2, 8.0, hypot(x - 8.9, y - 8.5)))
    head = 1 - smooth(4.97, 5.40, r)
    level = clamp(.60 - .036 * (x - 7.5) - .071 * (y - 6.6) + .16 * exp(-((r - 3.75) / 1.0) ** 2))
    metal = (.21 + .58 * level, .135 + .47 * level, .075 + .24 * level)
    if r > 4.65:
        metal = tuple(value * (.71 + .21 * level) for value in metal)
    return glaze((.059, .028, .009, shadow), metal, head)


def brass_switch(label, x, y):
    dist = rounded(x, y, (134, 27.5), (127.9, 20.7), 3.6)
    shadow = .64 * (1 - smooth(-.6, 8.0, rounded(x - 1.8, y - 3.2, (134, 27.5), (128.5, 21.4), 4.1)))
    cover = 1 - smooth(-.4, .45, dist)
    light = 1 - .30 * (x / 270)
    brushed = .034 * texture_noise(x * .33, y * 1.88)
    broad = .035 * sin(x * .062 + sin(y * .19)) + .014 * sin(x * .21 + y * .21)
    sheen = .123 * exp(-((y - 12) / 9.0) ** 2) + .08 * exp(-((x - 58) / 70) ** 2)
    strength = light + brushed + broad + sheen
    base = (.54 * strength, .424 * strength, .293 * strength)
    bevel = smooth(-3.1, -1.3, dist) * (1 - smooth(-.95, .15, dist))
    upper = smooth(19, 10, y) + .44 * (1 - smooth(6, 13, x))
    base = tuple(clamp(c + bevel * (upper * gain - loss)) for c, gain, loss in
                 zip(base, (.31, .245, .155), (.045, .032, .021)))
    skirt = smooth(-1.25, .02, dist)
    base = tuple(c * (1 - .46 * skirt) for c in base)
    result = glaze((.068, .031, .012, shadow), base, cover)
    for head_x in (21, 247):
        sx, sy = x - head_x, y - 28
        radius = hypot(sx, sy)
        sink = .71 * (1 - smooth(4.1, 5.65, radius))
        result = glaze(result, (.117, .074, .036), sink)
        disc = 1 - smooth(3.45, 4.08, radius)
        reflect = clamp(.54 - .069 * sx - .103 * sy)
        screw = (.26 + .41 * reflect, .20 + .32 * reflect, .121 + .20 * reflect)
        result = glaze(result, screw, disc)
        groove = (1 - smooth(.35, .82, abs(.37 * sx + sy))) * (1 - smooth(2.15, 2.98, radius))
        result = glaze(result, (.127, .091, .051), groove)
    glyph = label(x, y)
    glint = max(0, label(x - .37, y - .62) - glyph)
    result = glaze(result, (.79, .63, .421), glint * .43)
    return glaze(result, (.087, .054, .031), glyph * .94)


def prepare(folder, ffmpeg):
    desk = folder / "EmploymentDesk.png"
    with TemporaryDirectory(prefix="desk-slot-raster-") as directory:
        cache = Path(directory)
        copyfile(folder / "PTSans.ttf", cache / "PTSans.ttf")

        def process(*args):
            return subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin",
                                   "-threads", "1", *args[:-1], "-frames:v", "1", "-threads", "1", args[-1]],
                                  cwd=cache, check=True, stdout=subprocess.PIPE).stdout

        board = process("-i", str(desk), "-vf", "scale=1600:900", "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1")
        if len(board) != 1600 * 900:
            raise RuntimeError("The original signing desk must be available to sample its wood grain")
        for index in range(3):
            number = str(index + 1)
            glyph = InkMask(process, cache, SLOT, number, 30, -2, 1)
            name, draw = make_slot(number, glyph, board, 1119 + index * 91)
            save(folder / name, SLOT, draw)
        label = InkMask(process, cache, SWITCH, "Подписать и начать смену", 18, -.35, 1)
        save(folder / "EmploymentDeskSwitch.png", SWITCH, lambda x, y: brass_switch(label, x, y))
    save(folder / "EmploymentDeskOccupied.png", (18, 18), occupied_mark)
    save(folder / "EmploymentDeskPin.png", (16, 16), selection_pin)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("menu_folder", type=Path)
    parser.add_argument("--ffmpeg", type=Path, default=Path("C:/ffmpeg/bin/ffmpeg.exe"))
    args = parser.parse_args()
    prepare(args.menu_folder.resolve(strict=True), args.ffmpeg.resolve(strict=True))
