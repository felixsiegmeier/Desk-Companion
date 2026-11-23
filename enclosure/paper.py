"""1:1 paper templates, so positions can be checked before spending filament.

Writes two A4 PDFs at exactly 1:1: the faceplate's front and the body's front.
Print them without scaling, lay the parts on top, and the window, the LED bar
and the microphone hole can be checked for the price of two sheets of paper.

Every length comes from ``params``. The 50 mm bar on each sheet is the check that
the printer did not scale the page.
"""

from __future__ import annotations

from pathlib import Path

import params as p

MM = 72.0 / 25.4
KAPPA = 0.5522847498307936
EXPORT = Path(__file__).parent / "export" / "paper"
A4 = (210.0, 297.0)


class Sheet:
    """One A4 page of vector lines, written as a 1:1 PDF.

    Model coordinates are millimetres; ``ox`` and ``oy`` place the model's origin
    on the page, which has its own origin in the bottom-left corner.

    Attributes:
        title (str): Printed in the corner of the page.
        ox (float): Page x of the model origin.
        oy (float): Page y of the model origin.
    """

    def __init__(self, title: str, ox: float, oy: float) -> None:
        self.title = title
        self.ox = ox
        self.oy = oy
        self.ops: list[str] = []

    def _at(self, x: float, y: float) -> str:
        return f"{(self.ox + x) * MM:.3f} {(self.oy + y) * MM:.3f}"

    def _stroke(self, dash: str | None, width: float) -> None:
        self.ops.append(f"{width} w")
        self.ops.append(f"[{dash}] 0 d" if dash else "[] 0 d")
        self.ops.append("0 0 0 RG")

    def line(self, x1: float, y1: float, x2: float, y2: float,
             dash: str | None = None, width: float = 0.25) -> None:
        """Draws a line between two model points."""
        self._stroke(dash, width)
        self.ops.append(f"{self._at(x1, y1)} m {self._at(x2, y2)} l S")

    def rect(self, x: float, y: float, w: float, h: float,
             dash: str | None = None, width: float = 0.25) -> None:
        """Draws an axis-aligned rectangle from its lower-left corner."""
        self._stroke(dash, width)
        self.ops.append(f"{self._at(x, y)} {w * MM:.3f} {h * MM:.3f} re S")

    def circle(self, cx: float, cy: float, r: float,
               dash: str | None = None, width: float = 0.25) -> None:
        """Draws a circle as four cubic segments."""
        k = KAPPA * r

        def pt(x: float, y: float) -> str:
            return self._at(x, y)

        self._stroke(dash, width)
        self.ops.append(f"{pt(cx + r, cy)} m")
        self.ops.append(f"{pt(cx + r, cy + k)} {pt(cx + k, cy + r)} {pt(cx, cy + r)} c")
        self.ops.append(f"{pt(cx - k, cy + r)} {pt(cx - r, cy + k)} {pt(cx - r, cy)} c")
        self.ops.append(f"{pt(cx - r, cy - k)} {pt(cx - k, cy - r)} {pt(cx, cy - r)} c")
        self.ops.append(f"{pt(cx + k, cy - r)} {pt(cx + r, cy - k)} {pt(cx + r, cy)} c")
        self.ops.append("S")

    def text(self, x: float, y: float, label: str, size: float = 7.0) -> None:
        """Writes a label; the point is the baseline's left end."""
        safe = label.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        self.ops.append(f"BT /F1 {size} Tf {self._at(x, y)} Td ({safe}) Tj ET")

    def bar(self, x: float, y: float) -> None:
        """Draws a 50 mm measuring bar with ticks every 10 mm."""
        self.line(x, y, x + 50.0, y, width=0.5)
        for step in range(6):
            tick = 3.0 if step % 5 == 0 else 1.5
            self.line(x + step * 10.0, y, x + step * 10.0, y + tick, width=0.4)
        self.text(x, y - 5.0, "50 mm - muss genau so lang sein", 6.0)

    def save(self, path: Path) -> Path:
        """Writes the sheet as a single-page PDF.

        Args:
            path (Path): Target file.

        Returns:
            Path: The written file.
        """
        content = ("\n".join(self.ops)).encode("latin-1")
        header = (f"BT /F1 10 Tf {(self.ox - 30) * MM:.2f} "
                  f"{(A4[1] - 15) * MM:.2f} Td ({self.title}) Tj ET\n").encode("latin-1")
        content = header + content
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            (f"<< /Type /Page /Parent 2 0 R "
             f"/MediaBox [0 0 {A4[0] * MM:.2f} {A4[1] * MM:.2f}] "
             f"/Contents 4 0 R "
             f"/Resources << /Font << /F1 5 0 R >> >> >>").encode(),
            (b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n"
             + content + b"\nendstream"),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        ]
        out = bytearray(b"%PDF-1.4\n")
        offsets = []
        for index, body in enumerate(objects, start=1):
            offsets.append(len(out))
            out += f"{index} 0 obj\n".encode() + body + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {len(objects) + 1}\n".encode()
        out += b"0000000000 65535 f \n"
        for start in offsets:
            out += f"{start:010d} 00000 n \n".encode()
        out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
                f"startxref\n{xref}\n%%EOF\n").encode()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(out)
        return path


def faceplate() -> Sheet:
    """Draws the faceplate's front at 1:1, for cutting out and laying on the body.

    Returns:
        Sheet: The finished page.
    """
    sheet = Sheet("Faceplate, Vorderseite 1:1 - ausschneiden", 105.0, 115.0)
    sheet.rect(-(p.PLATE_W + 2 * p.FIT) / 2,
               p.PLATE_Z - (p.PLATE_H + 2 * p.FIT) / 2,
               p.PLATE_W + 2 * p.FIT, p.PLATE_H + 2 * p.FIT,
               dash="2 1", width=0.2)
    sheet.rect(-p.PLATE_W / 2, p.PLATE_Z - p.PLATE_H / 2, p.PLATE_W, p.PLATE_H,
               width=0.8)
    sheet.circle(0, p.DISPLAY_Z - p.DISPLAY_GLASS_SHIFT, p.DISPLAY_WINDOW / 2)
    sheet.rect(-(p.PILL_W + 0.6) / 2, p.PILL_Z - (p.PILL_H + 0.6) / 2,
               p.PILL_W + 0.6, p.PILL_H + 0.6)
    for sx in (-p.FACE_SCREW_X, p.FACE_SCREW_X):
        sheet.circle(sx, p.FACE_SCREW_Z, p.FACE_BOSS_D / 2, dash="2 1", width=0.2)
        sheet.circle(sx, p.FACE_SCREW_Z, 1.25)
    sheet.text(-32, 70, "Fenster Ø33,4 - Mitte auf die Scheibe, nicht auf die Platine")
    sheet.text(-32, -2, "LED 54,6 x 5,2")
    sheet.bar(-95.0, 25.0)
    return sheet


def front() -> Sheet:
    """Draws the body's front at 1:1 with every opening in it.

    Returns:
        Sheet: The finished page.
    """
    spec = p.BODY_A
    sheet = Sheet(f"Korper {spec.name.upper()}, Vorderseite 1:1", 105.0, 70.0)
    step = 0.5
    heights = [index * step for index in range(int(spec.height / step))]
    heights.append(spec.height - 0.1)
    for low, high in zip(heights, heights[1:]):
        for sign in (-1, 1):
            sheet.line(sign * spec.width(low) / 2, low,
                       sign * spec.width(high) / 2, high, width=0.4)
    # Close the silhouette at the floor and at the top flat; sampling never
    # reaches the apex itself.
    for z in (0.0, heights[-1]):
        sheet.line(-spec.width(z) / 2, z, spec.width(z) / 2, z, width=0.4)

    sheet.rect(-(p.PLATE_W + 2 * p.FIT) / 2, p.PLATE_Z - (p.PLATE_H + 2 * p.FIT) / 2,
               p.PLATE_W + 2 * p.FIT, p.PLATE_H + 2 * p.FIT, width=0.6)
    sheet.rect(-p.DISPLAY_OPENING_W / 2, p.DISPLAY_Z - p.DISPLAY_OPENING_H / 2,
               p.DISPLAY_OPENING_W, p.DISPLAY_OPENING_H)
    sheet.circle(0, p.DISPLAY_Z - p.DISPLAY_GLASS_SHIFT, p.DISPLAY_WINDOW / 2)
    sheet.rect(-p.STRIP_POCKET_W / 2, p.STRIP_Z - p.STRIP_POCKET_H / 2,
               p.STRIP_POCKET_W, p.STRIP_POCKET_H, dash="2 1", width=0.2)
    sheet.rect(-p.PILL_WINDOW_W / 2, p.STRIP_Z - p.PILL_WINDOW_H / 2,
               p.PILL_WINDOW_W, p.PILL_WINDOW_H)
    sheet.circle(p.MIC_X, p.MIC_Z, p.MIC_HOLE / 2)
    for sx in (-p.FACE_SCREW_X, p.FACE_SCREW_X):
        sheet.circle(sx, p.FACE_SCREW_Z, p.FACE_POCKET_D / 2, dash="2 1", width=0.2)
    # Bought parts, dashed: lay them on the sheet and the collisions show.
    sheet.rect(-p.DISPLAY_BOARD_W / 2, p.DISPLAY_Z - p.DISPLAY_BOARD_H / 2,
               p.DISPLAY_BOARD_W, p.DISPLAY_BOARD_H, dash="2 1", width=0.2)
    sheet.rect(-p.STRIP_W / 2, p.STRIP_Z - p.STRIP_H / 2,
               p.STRIP_W, p.STRIP_H, dash="2 1", width=0.2)
    sheet.rect(-p.MIC_D / 2, p.MIC_Z - p.MIC_D / 2, p.MIC_D, p.MIC_D,
               dash="2 1", width=0.2)
    top = spec.height - p.BUTTON_SEAT_DEPTH
    sheet.circle(0, top, p.BUTTON_NUT_D / 2, dash="1 1", width=0.2)
    sheet.circle(0, top, p.BUTTON_PLATE_D / 2, dash="2 1", width=0.2)
    sheet.text(-16, 46, "Display 36,16 x 44,1")
    sheet.text(-24, p.STRIP_Z + 6.4, "Streifen 57 x 10,5")
    sheet.text(p.MIC_D / 2 + 2, p.MIC_Z + 5.5, "Board 14,2")
    sheet.text(9, top - 1, "Schalter")
    sheet.text(p.MIC_X + 6, p.MIC_Z - 1, "Mikro Ø2,2")
    sheet.text(-18, 63, "Display-Ausschnitt 36,8 x 44,7")
    sheet.text(-28, 2, "LED-Tasche 57,7 x 11,2 / Fenster 56 x 8")
    sheet.bar(-95.0, 25.0)
    return sheet


def main() -> int:
    """Writes both sheets into ``export/paper``.

    Returns:
        int: Process exit code.
    """
    for name, sheet in (("faceplate", faceplate()), ("front", front())):
        print("paper", sheet.save(EXPORT / f"{name}.pdf"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
