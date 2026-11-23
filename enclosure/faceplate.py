"""Faceplate: the cream front panel with the display, LED and microphone holes.

It drops into a 2 mm rebate from the front, so its outer face is flush with the
body. A lip at the top hooks into a slot; two M3 screws from inside the body
pull it into the rebate. No screw is visible from the front.
"""

from __future__ import annotations

from build123d import (
    Box,
    Circle,
    Cylinder,
    Plane,
    Pos,
    RectangleRounded,
    extrude,
)

import params as p


def _prism_y(shape, y_front: float, y_back: float):
    """Extrudes a section drawn in the XZ plane along +Y.

    Args:
        shape (Sketch): Feature outline, local x is X and local y is Z.
        y_front (float): Front plane of the prism.
        y_back (float): Back plane of the prism.

    Returns:
        Part: The prism.
    """
    lo, hi = sorted((y_front, y_back))
    plane = Plane(origin=(0, hi, 0), x_dir=(1, 0, 0), z_dir=(0, -1, 0))
    return extrude(plane * shape, hi - lo)


def build() -> object:
    """Builds the faceplate.

    Returns:
        Part: Closed faceplate, ready to print flat.
    """
    plate = _prism_y(Pos(0, p.PLATE_Z) * RectangleRounded(
        p.PLATE_W, p.PLATE_H, p.PLATE_R), p.Y_FRONT, p.Y_REBATE_BACK)

    # Display: the window is the visible aperture, the counterbore takes the
    # module's front rim so the bezel stays thin.
    plate -= _prism_y(Pos(0, p.DISPLAY_Z) * Circle(p.DISPLAY_WINDOW / 2),
                      p.Y_FRONT - 1.0, p.Y_REBATE_BACK + 1.0)
    plate -= _prism_y(Pos(0, p.DISPLAY_Z) * Circle(p.DISPLAY_POCKET_W / 2),
                      p.Y_FRONT + 1.0, p.Y_REBATE_BACK + 1.0)

    # 0.3 mm per side around the diffuser, and smaller than the body's window
    # so the window never becomes the limiting aperture.
    plate -= _prism_y(Pos(0, p.PILL_Z) * RectangleRounded(
        p.PILL_W + 2 * 0.3, p.PILL_H + 2 * 0.3, 1.0),
        p.Y_FRONT - 1.0, p.Y_REBATE_BACK + 1.0)

    plate -= _prism_y(Pos(0, p.MIC_Z) * Circle(p.MIC_HOLE / 2),
                      p.Y_FRONT - 1.0, p.Y_REBATE_BACK + 1.0)

    tongue = _prism_y(Pos(0, p.TONGUE_Z) * RectangleRounded(
        p.TONGUE_W, p.TONGUE_H, 0.5),
        p.Y_REBATE_BACK, p.Y_REBATE_BACK + p.TONGUE_D)
    plate += tongue

    for sx in (-p.FACE_SCREW_X, p.FACE_SCREW_X):
        boss = _prism_y(Pos(sx, p.FACE_SCREW_Z) * Circle(p.FACE_BOSS_D / 2),
                        p.Y_REBATE_BACK, p.Y_REBATE_BACK + p.FACE_BOSS_L)
        plate += boss

    for sx in (-p.FACE_SCREW_X, p.FACE_SCREW_X):
        pilot = _prism_y(Pos(sx, p.FACE_SCREW_Z) * Circle(1.25),
                         p.Y_REBATE_BACK - 0.2, p.Y_REBATE_BACK + p.FACE_BOSS_L)
        plate -= pilot

    return plate
