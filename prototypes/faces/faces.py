"""Renders base-face options for the 240 px round display.

Run with the repository venv: ``../../.venv/bin/python faces.py``. Output goes
to ``out/``. Previews are anti-aliased by supersampling; the device draws
without anti-aliasing, so edges will look harder there.
"""

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).parent / "out"
SIZE = 240
SS = 4  # supersampling factor
BLACK = (0, 0, 0)


class Canvas:
    """Draws in 240 px units on a supersampled image."""

    def __init__(self) -> None:
        self.img = Image.new("RGB", (SIZE * SS, SIZE * SS), BLACK)
        self.d = ImageDraw.Draw(self.img)

    def _p(self, v: float) -> float:
        return v * SS

    def ell(self, cx, cy, rx, ry, fill) -> None:
        """Fills an ellipse."""
        self.d.ellipse([self._p(cx - rx), self._p(cy - ry),
                        self._p(cx + rx), self._p(cy + ry)], fill=fill)

    def rrect(self, cx, cy, w, h, r, fill) -> None:
        """Fills a rounded rectangle centred on cx, cy."""
        self.d.rounded_rectangle([self._p(cx - w / 2), self._p(cy - h / 2),
                                  self._p(cx + w / 2), self._p(cy + h / 2)],
                                 radius=self._p(r), fill=fill)

    def poly(self, pts, fill) -> None:
        """Fills a polygon."""
        self.d.polygon([(self._p(x), self._p(y)) for x, y in pts], fill=fill)

    def stroke(self, pts, width, fill) -> None:
        """Draws a polyline with round caps and joins."""
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            self.d.line([self._p(x0), self._p(y0), self._p(x1), self._p(y1)],
                        fill=fill, width=int(self._p(width)))
        for x, y in pts:
            self.ell(x, y, width / 2, width / 2, fill)

    def bezier(self, p0, p1, p2, width, fill) -> None:
        """Strokes a quadratic bezier."""
        pts = []
        for i in range(41):
            t = i / 40
            u = 1 - t
            pts.append((u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
                        u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]))
        self.stroke(pts, width, fill)

    def arc(self, cx, cy, r, a0, a1, width, fill, ry=None) -> None:
        """Strokes an arc; angles in degrees, 0 right, 90 down."""
        ry = r if ry is None else ry
        steps = max(8, int(abs(a1 - a0) / 3))
        pts = [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / steps)),
                cy + ry * math.sin(math.radians(a0 + (a1 - a0) * i / steps)))
               for i in range(steps + 1)]
        self.stroke(pts, width, fill)

    def ring(self, cx, cy, r, width, fill) -> None:
        """Strokes a full circle outline."""
        self.ell(cx, cy, r, r, fill)
        self.ell(cx, cy, r - width, r - width, BLACK)

    def done(self, scale: int = 1) -> Image.Image:
        """Returns the round-masked image at SIZE * scale."""
        size = SIZE * scale
        img = self.img.resize((size, size), Image.LANCZOS)
        mask = Image.new("L", (size * 4, size * 4), 0)
        ImageDraw.Draw(mask).ellipse([0, 0, size * 4 - 1, size * 4 - 1],
                                     fill=255)
        mask = mask.resize((size, size), Image.LANCZOS)
        out = Image.new("RGB", (size, size), (28, 30, 34))
        out.paste(img, (0, 0), mask)
        return out


# --- options -------------------------------------------------------------

def a_current(c: Canvas) -> None:
    ink, pupil = (190, 225, 255), (8, 12, 30)
    for x in (86, 154):
        c.ell(x, 96, 30, 34, ink)
        c.ell(x, 96, 13, 13, pupil)
        c.stroke([(x - 22, 48), (x + 22, 48)], 5, ink)
    c.bezier((82, 172), (120, 181), (158, 172), 8, ink)


def b_pills(c: Canvas) -> None:
    ink = (110, 225, 255)
    for x in (86, 154):
        c.rrect(x, 100, 34, 72, 17, ink)
    c.bezier((100, 168), (120, 178), (140, 168), 7, ink)


def c_grummel(c: Canvas) -> None:
    ink, pupil = (232, 236, 240), (10, 12, 20)
    for x, side in ((82, 1), (158, -1)):
        c.ell(x, 108, 31, 31, ink)
        c.ell(x + side * 5, 112, 13, 13, pupil)
        # Heavy upper lid, slanting down towards the nose: a flat, unimpressed
        # stare. The lid is drawn as black over the eye.
        inner, outer = x + side * 36, x - side * 36
        c.poly([(outer, 60), (inner, 60), (inner, 104), (outer, 94)], BLACK)
        c.stroke([(outer, 94), (inner, 104)], 5, ink)
    # Smirk: flat, with one corner pulled up.
    c.stroke([(96, 176), (126, 178), (146, 170)], 7, ink)


def d_kulleraugen(c: Canvas) -> None:
    for x in (80, 160):
        c.ell(x, 106, 38, 38, (255, 178, 70))
        c.ell(x, 108, 28, 28, (214, 110, 30))
        c.ell(x, 108, 16, 16, (14, 8, 6))
        c.ell(x - 12, 92, 8, 8, (255, 255, 255))
        c.ell(x + 11, 122, 3.5, 3.5, (255, 255, 255))
    c.bezier((108, 176), (120, 184), (132, 176), 6, (255, 190, 100))


def e_zyklop(c: Canvas) -> None:
    c.ell(120, 100, 62, 56, (240, 244, 248))
    c.ell(120, 102, 32, 32, (60, 215, 190))
    c.ell(120, 102, 15, 15, (6, 20, 24))
    c.ell(108, 90, 7, 7, (255, 255, 255))
    c.stroke([(76, 40), (164, 34)], 7, (240, 244, 248))
    c.bezier((98, 180), (120, 190), (142, 180), 7, (240, 244, 248))


def f_retro(c: Canvas) -> None:
    ink = (255, 190, 70)
    for x in (84, 156):
        c.rrect(x, 98, 44, 56, 12, ink)
    c.rrect(120, 172, 60, 10, 5, ink)


def g_strich(c: Canvas) -> None:
    ink = (235, 235, 240)
    for x, side in ((78, 1), (162, -1)):
        c.ell(x, 112, 11, 11, ink)
        c.stroke([(x - side * 24, 80), (x + side * 22, 90)], 6, ink)
    c.bezier((104, 168), (120, 174), (136, 168), 6, ink)


def h_kater(c: Canvas) -> None:
    ink = (190, 230, 90)
    for x in (82, 158):
        c.ell(x, 104, 34, 38, ink)
        c.ell(x, 104, 8, 32, (8, 14, 4))
        c.ell(x - 10, 88, 5, 5, (255, 255, 235))
        # Half-closed upper lid.
        c.poly([(x - 40, 56), (x + 40, 56), (x + 40, 92), (x - 40, 86)], BLACK)
        c.stroke([(x - 36, 88), (x + 36, 92)], 5, ink)
    # Small "w" cat mouth under a nose.
    c.ell(120, 156, 8, 5, (255, 150, 160))
    c.stroke([(120, 160), (120, 168)], 4, (230, 230, 235))
    c.bezier((120, 168), (110, 182), (98, 170), 4, (230, 230, 235))
    c.bezier((120, 168), (130, 182), (142, 170), 4, (230, 230, 235))


MINT = (64, 232, 208)


def i_punkte(c: Canvas) -> None:
    """Closest to the first reference image: solid dots, small smile."""
    for x in (82, 158):
        c.ell(x, 98, 14, 14, MINT)
    c.arc(120, 112, 26, 32, 148, 6, MINT)


def j_ring(c: Canvas) -> None:
    """Closest to the second reference image: ring eyes, small smile."""
    for x in (82, 158):
        c.ring(x, 98, 19, 6, MINT)
        c.ell(x + 2, 100, 4, 4, MINT)
    c.arc(120, 112, 26, 32, 148, 6, MINT)


def k_blush(c: Canvas) -> None:
    for x in (80, 160):
        c.ell(x, 98, 15, 15, MINT)
        c.ell(x - 5, 92, 4.5, 4.5, (14, 70, 62))
    for x in (56, 184):
        c.ell(x, 128, 13, 8, (120, 52, 70))
    c.d.pieslice([c._p(100), c._p(116), c._p(140), c._p(158)], 0, 180,
                 fill=MINT)


def l_bogen(c: Canvas) -> None:
    for x in (82, 158):
        c.arc(x, 108, 20, 205, 335, 7, MINT)
    c.arc(120, 114, 26, 32, 148, 6, MINT)


def m_oval(c: Canvas) -> None:
    for x in (86, 154):
        c.ell(x, 98, 14, 22, MINT)
        c.ell(x - 4, 88, 4.5, 6, (210, 255, 248))
    c.arc(120, 124, 22, 35, 145, 6, MINT)


def n_schlaefrig(c: Canvas) -> None:
    ink = (255, 224, 140)
    for x in (82, 158):
        c.ell(x, 100, 17, 17, ink)
        c.poly([(x - 22, 78), (x + 22, 78), (x + 22, 98), (x - 22, 98)], BLACK)
        c.stroke([(x - 18, 98), (x + 18, 98)], 5, ink)
    c.arc(120, 114, 24, 35, 145, 6, ink)


NETT = [
    ("I  Punkte", i_punkte),
    ("J  Ring", j_ring),
    ("K  Blush", k_blush),
    ("L  Bogen", l_bogen),
    ("M  Oval", m_oval),
    ("N  Gelassen", n_schlaefrig),
]


def o_visor(c: Canvas) -> None:
    c.rrect(120, 104, 176, 84, 30, (20, 26, 34))
    c.rrect(120, 104, 176, 84, 30, (20, 26, 34))
    c.d.rounded_rectangle([c._p(32), c._p(62), c._p(208), c._p(146)],
                          radius=c._p(30), outline=(70, 90, 110),
                          width=int(c._p(3)))
    for x in (86, 154):
        c.rrect(x, 104, 34, 34, 17, (90, 220, 255))


def p_matrix(c: Canvas) -> None:
    step = 10
    lit = set()
    for sx in (-1, 1):
        for gx in range(2, 6):
            for gy in range(-5, 0):
                corner = gx in (2, 5) and gy in (-5, -1)
                if not corner:
                    lit.add((sx * gx if sx > 0 else -gx, gy))
    for gx, gy in [(-4, 2), (-3, 3), (-2, 4), (-1, 4), (0, 4), (1, 4),
                   (2, 4), (3, 3), (4, 2)]:
        lit.add((gx, gy))
    for gy in range(-12, 13):
        for gx in range(-12, 13):
            x, y = 120 + gx * step, 120 + gy * step
            if math.hypot(x - 120, y - 120) > 112:
                continue
            on = (gx, gy) in lit
            c.ell(x, y, 3.9 if on else 2.0, 3.9 if on else 2.0,
                  (80, 235, 255) if on else (24, 40, 46))


def q_welle(c: Canvas) -> None:
    ink = (90, 220, 255)
    for x in (82, 158):
        c.ring(x, 92, 20, 7, ink)
        c.ell(x, 92, 5, 5, ink)
    pts = [(70 + i, 148 + 7 * math.sin(i / 80 * 4 * math.pi))
           for i in range(0, 101, 2)]
    c.stroke(pts, 5, ink)


def r_kuppel(c: Canvas) -> None:
    ink = (110, 225, 255)
    for x in (82, 158):
        c.d.pieslice([c._p(x - 28), c._p(104 - 28), c._p(x + 28),
                      c._p(104 + 28)], 180, 360, fill=ink)
        c.rrect(x, 104, 56, 8, 4, ink)
    c.arc(120, 122, 20, 40, 140, 5, ink)


def s_linse(c: Canvas) -> None:
    for x in (80, 160):
        c.ell(x, 100, 36, 36, (44, 50, 62))
        c.ell(x, 100, 29, 29, (50, 140, 255))
        c.ell(x, 100, 18, 18, (8, 14, 30))
        c.ell(x - 8, 90, 6, 6, (230, 245, 255))
        c.ell(x + 8, 110, 2.5, 2.5, (230, 245, 255))
    c.stroke([(104, 160), (136, 160)], 6, (150, 170, 190))


def t_schlitz(c: Canvas) -> None:
    ink = (255, 150, 60)
    for x in (82, 158):
        c.rrect(x, 100, 56, 14, 7, ink)
    c.stroke([(104, 150), (136, 150)], 6, ink)


ROBOT = [
    ("O  Visor", o_visor),
    ("P  Matrix", p_matrix),
    ("Q  Welle", q_welle),
    ("R  Kuppel", r_kuppel),
    ("S  Linse", s_linse),
    ("T  Schlitz", t_schlitz),
]


OPTIONS = [
    ("A  Aktuell", a_current),
    ("B  Pillen", b_pills),
    ("C  Grummel", c_grummel),
    ("D  Kulleraugen", d_kulleraugen),
    ("E  Zyklop", e_zyklop),
    ("F  Retro", f_retro),
    ("G  Strich", g_strich),
    ("H  Kater", h_kater),
]


def sheet(options, path: Path, cols: int = 4, scale: int = 1) -> None:
    """Writes a labelled contact sheet."""
    tile = SIZE * scale
    pad, label = 20, 40
    rows = math.ceil(len(options) / cols)
    img = Image.new("RGB", (cols * (tile + pad) + pad,
                            rows * (tile + label + pad) + pad), (18, 19, 22))
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 22)
    except OSError:
        font = ImageFont.load_default()
    for i, (name, fn) in enumerate(options):
        c = Canvas()
        fn(c)
        x = pad + (i % cols) * (tile + pad)
        y = pad + (i // cols) * (tile + label + pad)
        img.paste(c.done(scale), (x, y))
        d.text((x + 8, y + tile + 8), name, fill=(220, 220, 225), font=font)
    img.save(path)
    print(path)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    sheet(OPTIONS, OUT / "base_faces.png")
    sheet(NETT, OUT / "round2_nett.png", cols=3)
    sheet(ROBOT, OUT / "round2_robot.png", cols=3)
    for name, fn in OPTIONS + NETT + ROBOT:
        c = Canvas()
        fn(c)
        c.done(3).save(OUT / f"base_{name[0].lower()}.png")
    sys.exit(0)
