"""Render the three stops of a product tour with the native Resana isometric pieces.

The still image highlights all three stations at rest. All motion is computed on the
individual solid groups and the connecting routes before the SVG is rasterized.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import io
import json
import math
import subprocess
import tempfile
from html import escape
from itertools import pairwise
from pathlib import Path

import resvg_py
import yaml
from defusedxml import ElementTree
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont
from PIL import GifImagePlugin, Image

HERE = Path(__file__).resolve().parent
CORE = HERE.parents[1]
STATIC = CORE / "src/resana_core/web/static"
STOP_COUNT = 3
BEAT = 25
FRAMES = STOP_COUNT * BEAT
PERIOD = 80
WIDTH, HEIGHT = 1280, 468
BG, FORE, DETAIL = "#090a0b", "#f5f5f5", "#b7b9bc"
TITLE = {"core": "Resana Core"}
TOURS = yaml.safe_load((HERE.parent / "product-guides.yaml").read_text())
LINES = json.loads((HERE / "journeys.json").read_text())
FONT = TTFont(STATIC / "fonts/Sora-Latin.woff2")
UNITS = FONT["head"].unitsPerEm
CMAP = FONT.getBestCmap()
STATIONS = [(211, 281), (640, 227), (1069, 281)]
NS = "http://www.w3.org/2000/svg"


@functools.cache
def glyph(char, weight):
    face = FONT.getGlyphSet(location={"wght": weight})
    shape = face[CMAP[ord(char)]]
    pen = SVGPathPen(face, ntos=lambda v: str(round(v, 1)))
    shape.draw(pen)
    return shape.width, pen.getCommands()


@functools.cache
def shape_text(s, weight=500, tracking=0):
    offset = 0
    parts = []
    for char in s:
        width, path = glyph(char, weight)
        if path:
            parts.append(f'<path transform="translate({offset:.1f})" d="{path}"/>')
        offset += width + tracking
    return "".join(parts), offset - tracking


def label(s, x, y, size=18, color=FORE, weight=500, spacing=0, center=False, max_width=0):
    paths, units = shape_text(s, weight, spacing)
    scale = size / UNITS
    if max_width and units * scale > max_width:
        scale = max_width / units
    if center:
        x -= units * scale * 0.5
    return (
        f'<g fill="{color}" transform="translate({x:.2f} {y:.2f}) scale({scale:.6f} {-scale:.6f})" '
        f'aria-label="{escape(s)}">{paths}</g>'
    )


def device_parts(svg):
    out = []
    for part in ElementTree.fromstring("<svg>" + svg + "</svg>"):
        paths = [(p.attrib["class"].split(), p.attrib["d"]) for p in part if p.attrib["d"]]
        out.append(
            (part.attrib["data-part"], "data-key" in part.attrib, "data-on" in part.attrib, paths)
        )
    return out


def ink(classes, on, hot):
    kind = classes[0]
    tone = classes[1].removeprefix("iso-") if len(classes) > 1 else "paper"
    paper = "#191b1e" if hot else "#111315"
    accent = "#fafafa" if hot else "#b9bbbf"
    inks = {"tint": "#303337", "depth": "#0b0c0e", "accent": accent, "paper": paper, "ink": FORE}
    rim = "#f9f9f9" if hot else "#a6a8ac"
    if kind in ("iso-left", "iso-right", "iso-up"):
        sides = {
            "accent": ("#c9cbce", "#888c90"),
            "tint": ("#303338", "#161719"),
            "depth": ("#131417", "#0a0b0d"),
            "paper": ("#282b2e", "#161719"),
        }
        return f'fill="{sides.get(tone, sides["paper"])[kind == "iso-right"]}"'
    if "iso-when-on" in classes and not on:
        return None
    width = 1.15 if hot else 1.0
    fill, line = "none", rim
    if kind == "iso-cap":
        fill = accent if on else inks[tone]
    if kind == "iso-mark":
        width = 2.2 if "iso-bold" in classes else 0.98
        if on:
            line = paper
        for c in classes:
            if c.startswith("iso-fill-"):
                fill = inks[c.removeprefix("iso-fill-")]
    dash = ' stroke-dasharray="2.6 3.6"' if "iso-dash" in classes else ""
    return f'fill="{fill}" stroke="{line}" stroke-width="{width:.2f}"{dash}'


def capsule(v):
    return math.sin(math.pi * max(0.0, min(v, 1.0))) ** 2


def motion(device, index, keys, phase, selected):
    u = capsule((phase - 0.04) / 0.82)
    trail = capsule((phase - 0.18 * index / max(keys - 1, 1)) / 0.73)
    # Constrain movement in the drawing plane. Documents follow the diagonal
    # of their shelf, keys follow the normal to their panel, seals press down.
    if device in {
        "journal",
        "contract",
        "certificate",
        "cardfile",
        "gallery",
        "identity",
        "mail",
        "compare",
        "receipt",
    }:
        return (-1 if index % 2 else 1) * trail * 3.2, -trail * (7 + index % 4 * 3)
    if device in {"scanner", "search", "radar", "balance"}:
        return (u * 10 if index > 0 else 0), -trail * (10 if index != 0 else 4)
    if device in {"approval", "lock"}:
        return 0, -11 * capsule(phase / 0.62) + 3 * capsule(
            (phase - 0.55) / 0.27
        ) if index else -2 * u
    if device in {"agent", "learning", "people", "interview", "microphone"}:
        return 0, -(6 + 3 * (index % 3)) * trail
    if keys > 4:
        sweep = capsule((phase - 0.50 * index / max(keys - 1, 1)) / 0.38)
        return -4 * sweep, 2 * sweep - (4 * trail if selected else 0)
    return -2 * trail, -trail * (7 if selected else 4 + 2 * (index % 3))


def station(device, parts, i, t, still=False):
    x, y = STATIONS[i]
    phase = t * STOP_COUNT - i
    hot = 0 <= phase < 1
    active = capsule(phase)
    scale = 2.10 if i == 1 else 2.00
    out = [
        f'<g transform="translate({x} {y}) scale({scale})" stroke-linejoin="round" stroke-linecap="round">'
    ]
    keys = sum(p[1] for p in parts)
    index = 0
    for part, key, selected, paths in parts:
        dx, dy = 0, 0
        on = selected
        if part != "plate":
            dy = -5 * active
            if key:
                mx, my = motion(device, index, keys, phase, selected)
                dx, dy = mx, dy + my
                if keys > 4 and device in {
                    "workflow",
                    "board",
                    "calendar",
                    "booking",
                    "calculator",
                    "report",
                    "meeting",
                }:
                    on = selected or capsule((phase - 0.5 * index / (keys - 1)) / 0.38) > 0.75
                index += 1
        out.append(f'<g transform="translate({dx:.2f} {dy:.2f})">')
        for classes, data in paths:
            style = ink(classes, on, hot or still)
            if style:
                out.append(f'<path d="{data}" {style}/>')
        out.append("</g>")
    out.append("</g>")
    return "".join(out)


def route(t):
    out = []
    for i, ((x, y), (a, b)) in enumerate(pairwise(STATIONS)):
        dx, dy = a - x, b - y
        u = t * 3 - i
        out.append(
            f'<path d="M{x} {y + 17}l{dx} {dy}" fill="none" stroke="#494c50" stroke-width="5"/>'
        )
        out.append(
            f'<path d="M{x} {y + 17}l{dx} {dy}" fill="none" stroke="#a7aaae" stroke-dasharray="4 8"/>'
        )
        if 0.42 < u < 1.09:
            k = (u - 0.42) / 0.67
            px = x + dx * k
            py = y + 17 + dy * k
            out.append(
                f'<g transform="translate({px:.1f} {py:.1f})" stroke="#fafafa" stroke-linejoin="round">'
                '<path fill="#fefefe" d="M-9 -5 0 -10 9 -5 0 0Z"/>'
                '<path fill="#44484c" d="M-9 -5 0 0V10L-9 5Z"/>'
                '<path fill="#1d2024" d="M9 -5 0 0V10L9 5Z"/></g>'
            )
    return "".join(out)


@functools.cache
def scene_root(code):
    actions = LINES[code][1]
    title = TITLE.get(code, code.capitalize()) + " | " + " · ".join(actions)
    return (
        f'<svg xmlns="{NS}" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">'
        f"<title>{escape(title)}</title>"
    )


def frame(code, devices, n, still=False):
    t = n / FRAMES
    parts = TOURS[code]["art"]
    out = [scene_root(code), route(t)]
    # The rear platform is painted before the two closer platforms.
    out.extend(station(parts[i], devices[parts[i]], i, t, still) for i in (1, 0, 2))
    for i in range(STOP_COUNT):
        x, y = STATIONS[i]
        phase = t * STOP_COUNT - i
        on = 0 <= phase < 1 or still
        fill, stroke = (FORE, BG) if on else (BG, DETAIL)
        y += 147
        out.append(f'<path stroke="#73777c" d="M{x} {y - 45}v24"/>')
        out.append(
            f'<circle cx="{x}" cy="{y}" r="20" fill="{fill}" stroke="#73777c" stroke-width="1.5"/>'
        )
        if not still and phase >= 0.92:
            out.append(
                f'<path d="M{x - 6} {y}l4 4 8-9" fill="none" stroke="{stroke}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>'
            )
        else:
            out.append(label(str(i + 1), x, y + 6, 18, stroke, 650, center=True))
    out.append("</svg>")
    return "".join(out)


def raster(svg, zoom=1):
    return resvg_py.svg_to_bytes(svg_string=svg, skip_system_fonts=True, zoom=zoom)


def palette():
    gray = [(i, i, i) for i in range(0, 256, 4)] + [(255, 255, 255)]
    tinted = [(i, i + 1, i + 2) for i in range(5, 54, 2)] + [
        (i, i + 2, i + 4) for i in range(14, 78, 3)
    ]
    # Include a small range around each brand color, keeping the same palette
    # on every frame so static linework and lettering do not flicker.
    accents = [(255, 154, 77), (255, 92, 71), (139, 92, 246), (56, 189, 248)]
    colors = gray + tinted
    for a, b in pairwise(accents):
        for step in range(9):
            for v in (0.25, 0.45, 0.65, 0.82, 1):
                colors.append(
                    tuple(round((u + (w - u) * step / 8) * v) for u, w in zip(a, b, strict=True))
                )
    colors.extend((g, g + 2, g + 4) for g in range(94, 220, 14))
    if len(colors) != 256:
        raise ValueError("Unexpected GIF palette size")
    p = Image.new("P", (1, 1))
    p.putpalette([n for rgb in colors for n in rgb])
    return p


def save(code, output, devices, preview):
    output.mkdir(exist_ok=True, parents=True)
    svg = frame(code, devices, 0, True)
    (output / "journey.png").write_bytes(raster(svg, 1.5))
    if preview:
        for i in (12, 37, 62):
            (output / f"frame-{i}.png").write_bytes(raster(frame(code, devices, i)))
        return
    pal = palette()
    with tempfile.TemporaryDirectory() as tmp:
        raw = Path(tmp) / "full.gif"
        with raw.open("wb") as f:
            for i in range(FRAMES):
                with Image.open(io.BytesIO(raster(frame(code, devices, i)))) as pic:
                    # GIF has one fully transparent palette entry. Reserve it before
                    # applying alpha so black ink in the artwork stays opaque.
                    rgba = pic.convert("RGBA")
                    indexed = rgba.convert("RGB").quantize(palette=pal, dither=Image.Dither.NONE)
                    indexed = indexed.point([1, *range(1, 256)])
                    indexed.paste(0, mask=rgba.getchannel("A").point([255] * 108 + [0] * 148))
                    indexed.info["transparency"] = 0
                if i == 0:
                    for h in GifImagePlugin.getheader(
                        indexed,
                        info={"loop": 0, "background": 0, "transparency": 0, "optimize": False},
                    )[0]:
                        f.write(h)
                for block in GifImagePlugin.getdata(
                    indexed, duration=PERIOD, disposal=2, transparency=0
                ):
                    f.write(block)
            f.write(b";")
        dest = output / "journey.gif"
        temp = Path(tmp) / "optimized.gif"
        subprocess.run(["gifsicle", "-O2", "-o", str(temp), str(raw)], check=True)
        with Image.open(temp) as gif:
            if gif.n_frames != FRAMES or gif.info["loop"] != 0:
                raise ValueError("Invalid animation length or loop mode")
            if gif.size != (WIDTH, HEIGHT):
                raise ValueError("Invalid animation dimensions")
            if gif.info["duration"] != PERIOD:
                raise ValueError("Invalid animation timing")
        if temp.stat().st_size >= 5_000_000:
            raise ValueError("Animated tour exceeds the size limit")
        dest.write_bytes(temp.read_bytes())
    print(
        code,
        "animated workflow",
        FRAMES,
        dest.stat().st_size,
        hashlib.sha256(dest.read_bytes()).hexdigest()[:12],
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("products", nargs="*")
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args()
    if set(TOURS) != set(LINES):
        raise ValueError("Check the product tour list")
    with tempfile.TemporaryDirectory() as temp:
        module = Path(temp) / "drawing.cjs"
        subprocess.run(
            [
                "esbuild",
                str(HERE / "scenes.ts"),
                "--bundle",
                "--platform=node",
                f"--outfile={module}",
            ],
            check=True,
        )
        shapes = json.loads(subprocess.check_output(["node", str(module)]))
    devices = {name: device_parts(parts) for name, parts in shapes.items()}
    for code in args.products or TOURS:
        if code not in TOURS:
            parser.error("Unknown product")
        save(code, args.out / code, devices, args.preview)


if __name__ == "__main__":
    main()
