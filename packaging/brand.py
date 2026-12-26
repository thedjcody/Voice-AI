"""Generate the Windows application icon and Tk toolbar glyphs from the same vector geometry."""

from pathlib import Path

from PIL import Image, ImageDraw

ASSETS = Path(__file__).resolve().parents[1] / "assets"


def mark():
    scale = 4
    img = Image.new("RGBA", (64 * scale, 64 * scale))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((0, 0, 255, 255), radius=17 * scale, fill="#ab98ff")
    for i, h in enumerate([15, 31, 43, 25, 13]):
        x = 12 + 10 * i
        draw.rounded_rectangle(
            ((x - 3) * scale, (32 - h / 2) * scale, (x + 3) * scale, (32 + h / 2) * scale),
            radius=3 * scale,
            fill="#161329",
        )
    img.save(ASSETS / "voice_ai.ico", sizes=[(i, i) for i in (16, 24, 32, 48, 64, 128, 256)])
    img.resize((38, 38), Image.Resampling.LANCZOS).save(ASSETS / "voice_ai.png")


if __name__ == "__main__":
    mark()
