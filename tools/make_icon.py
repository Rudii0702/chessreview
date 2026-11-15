"""Generate the app icon: a green knight on the app's dark top-bar colour.

Run once and commit the result; Pillow is only needed to regenerate it.
"""
import os

from PIL import Image, ImageDraw, ImageFont

SIZE = 1024
BACKGROUND = "#262421"
KNIGHT = "#81b64c"
GLYPH = "\u265e"  # black chess knight
FONT_CANDIDATES = [
    r"C:\Windows\Fonts\seguisym.ttf",
    r"C:\Windows\Fonts\segoeuisl.ttf",
]

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _font():
    for path in FONT_CANDIDATES:
        if os.path.isfile(path):
            return ImageFont.truetype(path, int(SIZE * 0.80))
    return ImageFont.load_default()


def build():
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([0, 0, SIZE - 1, SIZE - 1], radius=int(SIZE * 0.22), fill=BACKGROUND)

    font = _font()
    left, top, right, bottom = draw.textbbox((0, 0), GLYPH, font=font)
    width, height = right - left, bottom - top
    draw.text(((SIZE - width) / 2 - left, (SIZE - height) / 2 - top - SIZE * 0.015),
              GLYPH, font=font, fill=KNIGHT)
    return image


def main():
    image = build()
    ico = os.path.join(ROOT, "app", "assets", "icon.ico")
    image.save(ico, sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    image.resize((256, 256), Image.LANCZOS).save(os.path.join(ROOT, "icon-preview.png"))
    print("wrote", ico)


if __name__ == "__main__":
    main()
