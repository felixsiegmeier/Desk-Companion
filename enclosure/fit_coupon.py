"""Fit coupon: one test piece for every critical interface.

Print it first. It carries the display ring with its screw pilot, the LED
window with the strip pocket, the button seat, the USB-C recess and opening,
one M3 insert boss and one faceplate screw pocket. Every dimension is read from
``params``, so the coupon cannot drift away from the body.

Print it flat, no supports. The USB-C opening bridges on its top edge; if that
sags, the recess needs a chamfer, not a new coupon.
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

PLATE_W = 150.0
PLATE_H = 100.0
PLATE_T = 6.0


def _prism(shape, z_front: float, z_back: float):
    """Extrudes a section drawn in XY from one height to another.

    Args:
        shape (Sketch): Outline.
        z_front (float): Lower plane.
        z_back (float): Upper plane.

    Returns:
        Part: The prism.
    """
    lo, hi = sorted((z_front, z_back))
    return extrude(Plane.XY.offset(lo) * shape, hi - lo)


def build() -> object:
    """Builds the coupon.

    Returns:
        Part: Closed test plate.
    """
    plate = Pos(0, 0, PLATE_T / 2) * Box(PLATE_W, PLATE_H, PLATE_T)
    top = PLATE_T

    # Display: the opening the board sits in, and the 1 mm lip its glass rests
    # on. The top face stands in for the rebate's floor, so the board is pushed
    # in from below.
    dx, dy = -42.0, 20.0
    plate -= _prism(Pos(dx, dy) * RectangleRounded(
        p.DISPLAY_OPENING_W, p.DISPLAY_OPENING_H, 1.5), top - p.DISPLAY_LIP, -1.0)
    plate -= _prism(Pos(dx, dy - p.DISPLAY_GLASS_SHIFT) * Circle(
        p.DISPLAY_WINDOW / 2), top, top - p.DISPLAY_LIP)

    # LED window and strip pocket.
    lx, ly = -42.0, -24.0
    plate -= _prism(Pos(lx, ly + p.STRIP_Z) * RectangleRounded(
        p.STRIP_POCKET_W, p.STRIP_POCKET_H, 2.0), top, top - p.STRIP_POCKET_D)
    plate -= _prism(Pos(lx, ly + p.PILL_Z) * RectangleRounded(
        p.PILL_W + 0.6, p.PILL_H + 0.6, 1.0),
        top - p.STRIP_POCKET_D, -1.0)

    # Microphone hole.
    plate -= _prism(Pos(-42.0, -6.0) * Circle(p.MIC_HOLE / 2 + 0.1), top, -1.0)

    # Button seat and thread hole.
    bx, by = 16.0, 26.0
    plate -= _prism(Pos(bx, by) * Circle(p.BUTTON_SEAT_D / 2),
                    top, top - p.BUTTON_SEAT_DEPTH)
    plate -= _prism(Pos(bx, by) * Circle(p.BUTTON_HOLE / 2),
                    top - p.BUTTON_SEAT_DEPTH, -1.0)

    # Faceplate screw: pocket, web and clearance hole.
    fx, fy = 46.0, 26.0
    plate -= _prism(Pos(fx, fy) * Circle(p.FACE_POCKET_D / 2),
                    top, top - p.FACE_POCKET_L)
    plate -= _prism(Pos(fx, fy) * Circle(p.FACE_SCREW_CLEAR / 2),
                    top - p.FACE_POCKET_L, -1.0)

    # M3 insert boss.
    ix, iy = 46.0, -8.0
    plate += Pos(ix, iy, p.BASE_BOSS_H / 2) * Cylinder(p.BASE_BOSS_D / 2, p.BASE_BOSS_H)
    plate -= Pos(ix, iy, p.BASE_BOSS_H - p.BASE_INSERT_DEPTH / 2) * Cylinder(
        p.BASE_INSERT_D / 2, p.BASE_INSERT_DEPTH)

    # USB-C: a block on the edge gives the 20 mm the recess and the plug need.
    block_x, block_y, block_z = 8.0, 24.0, 20.0
    block = Pos(PLATE_W / 2 - block_x / 2, 6.0, PLATE_T + block_z / 2) * Box(
        block_x, block_y, block_z)
    plate += block
    plane = Plane(origin=(PLATE_W / 2, 6.0, PLATE_T + block_z / 2),
                  x_dir=(0, 1, 0), z_dir=(1, 0, 0))
    plate -= extrude(plane * RectangleRounded(
        p.USB_RECESS_W, p.USB_RECESS_H, 1.5), -p.USB_RECESS_D)
    plate -= extrude(plane * RectangleRounded(p.USB_CUT_W, p.USB_CUT_H, 1.5),
                     -(block_x + 1.0))

    return plate
