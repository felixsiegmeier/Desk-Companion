"""Builds the cyclops demo images from the real firmware drawing code.

Compiles ``host/render.cpp`` with ``src/app/face.cpp`` against a mock canvas,
renders every expression and three animations, and writes sheets and GIFs to
``docs/face/``. Run with the repository venv: ``../../.venv/bin/python make_demo.py``.
"""

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
OUT = HERE / "out"
DOCS = ROOT / "docs" / "face"
SIZE = 240

ORDER = [
    ("calm", "Ruhe"), ("freude", "freude"), ("neugierig", "neugierig"),
    ("ueberrascht", "ueberrascht"), ("nachdenklich", "nachdenklich"),
    ("traurig", "traurig"), ("frech", "frech"), ("listening", "Zuhoeren"),
    ("latch", "Lauschen"), ("thinking", "Denken"), ("speaking", "Sprechen"),
    ("freude_sprechen", "freude + Sprechen"),
    ("sorry", "Fehler"), ("paused", "Pause"), ("night", "Nacht"),
]


def build() -> Path:
    """Compiles the host renderer and returns its path."""
    OUT.mkdir(exist_ok=True)
    (OUT / "stills").mkdir(exist_ok=True)
    binary = OUT / "render"
    subprocess.run(
        ["c++", "-std=c++17", "-O2", "-Wall", "-I", str(HERE / "host/mock"),
         "-I", str(ROOT / "src/app"), str(HERE / "host/render.cpp"),
         str(ROOT / "src/app/face.cpp"), "-o", str(binary)], check=True)
    return binary


def mask(img: Image.Image) -> Image.Image:
    """Crops to the round display, with the bezel in grey."""
    size = img.width
    m = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(m).ellipse([0, 0, size * 4 - 1, size * 4 - 1], fill=255)
    m = m.resize((size, size), Image.LANCZOS)
    out = Image.new("RGB", (size, size), (28, 30, 34))
    out.paste(img, (0, 0), m)
    return out


def font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", size)
    except OSError:
        return ImageFont.load_default()


def sheet(binary: Path) -> None:
    """Writes the contact sheet of every expression, 2x, unsmoothed."""
    subprocess.run([str(binary), "stills", str(OUT / "stills")], check=True)
    cols, scale, pad, label = 5, 2, 18, 38
    tile = SIZE * scale
    rows = -(-len(ORDER) // cols)
    img = Image.new("RGB", (cols * (tile + pad) + pad,
                            rows * (tile + label + pad) + pad), (18, 19, 22))
    d = ImageDraw.Draw(img)
    for i, (key, name) in enumerate(ORDER):
        face = Image.open(OUT / "stills" / f"{key}.ppm").convert("RGB")
        face = mask(face.resize((tile, tile), Image.NEAREST))
        x = pad + (i % cols) * (tile + pad)
        y = pad + (i // cols) * (tile + label + pad)
        img.paste(face, (x, y))
        d.text((x + 6, y + tile + 8), name, fill=(220, 220, 225), font=font(22))
        face.save(DOCS / "expressions" / f"{key}.png") if (DOCS / "expressions").exists() else None
    img.save(DOCS / "cyclops_expressions.png")


def gif(binary: Path, kind: str, name: str, fps: int = 20) -> None:
    """Renders an animation to a GIF at 1x."""
    raw = OUT / f"{kind}.raw"
    subprocess.run([str(binary), "anim", kind, str(raw)], check=True)
    data = raw.read_bytes()
    n = SIZE * SIZE * 3
    frames = [mask(Image.frombytes("RGB", (SIZE, SIZE), data[i:i + n]))
              for i in range(0, len(data), n)]
    frames[0].save(DOCS / name, save_all=True, append_images=frames[1:],
                   duration=1000 // fps, loop=0, optimize=True)
    print(DOCS / name, len(frames), "frames")


if __name__ == "__main__":
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "expressions").mkdir(exist_ok=True)
    binary = build()
    sheet(binary)
    gif(binary, "idle", "cyclops_idle.gif")
    gif(binary, "talk", "cyclops_talking.gif")
    gif(binary, "tour", "cyclops_tour.gif")
