"""Regenerates the installed app's icons in core/static/icons/ from the Ascend
logo (docs/design/ascend-icon.svg: four rising bars on navy).

    .venv/bin/python -m core.make_icons

Every icon is full-bleed and opaque: iOS ignores transparency and rounds the
corners of a home-screen icon itself, and Android's maskable crop keeps the
inner 80%, which the bars sit well inside. Pillow comes with pdfplumber, and
the app never draws icons at runtime.
"""
import os

from PIL import Image, ImageDraw

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "icons")
SS = 4  # supersample, then downsample for smooth edges

NAVY = "#14213D"
# (x, y, width, height) in the logo's 64-unit grid, and each bar's colour on navy.
BARS = [
    ((5, 42, 11, 16), "#FFFFFF"),
    ((19, 32, 11, 26), "#9DB9F7"),
    ((33, 21, 11, 37), "#F08A4B"),
    ((47, 8, 11, 50), "#A78BFA"),
]
EXTENSION_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "extensions", "ascend")          # the one Ascend extension (#167)
EXTENSION_SIZES = (16, 32, 48, 128)      # the Chrome extension's (#39)
SIZES = {"icon-192.png": 192, "icon-512.png": 512, "apple-touch-icon.png": 180}


def draw(size):
    """The ascend-icon.svg layout: the 64-unit logo scaled 5x inside a 512 frame, offset 96."""
    big = size * SS
    unit = big / 512 * 5
    offset = big / 512 * 96
    img = Image.new("RGB", (big, big), NAVY)
    pen = ImageDraw.Draw(img)
    for (x, y, w, h), colour in BARS:
        left, top = offset + x * unit, offset + y * unit
        pen.rounded_rectangle([left, top, left + w * unit, top + h * unit], radius=3 * unit, fill=colour)
    return img.resize((size, size), Image.LANCZOS)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    for name, size in SIZES.items():
        draw(size).save(os.path.join(OUT_DIR, name), optimize=True)
        print(f"wrote {name} ({size}x{size})")
    for size in EXTENSION_SIZES:
        draw(size).save(os.path.join(EXTENSION_DIR, f"icon-{size}.png"), optimize=True)


if __name__ == "__main__":
    main()
