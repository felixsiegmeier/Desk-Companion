"""Small fit tiles, one interface each, instead of a single 80 g coupon.

The first coupon carried every interface at once: 80 g and hours of print time
for four checks. These tiles carry one each and a few grams, so only the
interface you are unsure about has to be printed.

Every dimension comes from ``params``, so a tile cannot drift away from the body.
Print them flat, no supports.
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

DISPLAY_T = 3.5
# The button tile's thickness is the interface: the switch's thread has to pass
# the seat plus the body's material and still take washer and nut.
BUTTON_T = p.BUTTON_SEAT_DEPTH + (p.BODY_A.height - p.BUTTON_SEAT_DEPTH
                                  - p.BODY_A.cavity_ceiling())
LED_T = 6.0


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


def display() -> object:
    """Builds the display tile: the opening and the lip its glass rests on.

    The **lip is on the bed**. The other way round the 1 mm plate spanned the
    36.8 x 44.7 opening with nothing under it: the slicer puts a top skin over
    7.7 cm2 of air and the window's rim tears away. Printed this way the bed
    carries the lip and the frame grows on its outer edge, so there is no
    overhang at all. The module is laid in from above, glass down.

    Returns:
        Part: 49 x 57 x 3.5 tile.
    """
    plate = Pos(0, 0, DISPLAY_T / 2) * Box(
        p.DISPLAY_OPENING_W + 12.0, p.DISPLAY_OPENING_H + 12.0, DISPLAY_T)
    plate -= _prism(Pos(0, 0) * RectangleRounded(
        p.DISPLAY_OPENING_W, p.DISPLAY_OPENING_H, 1.5),
        p.DISPLAY_LIP, DISPLAY_T + 1.0)
    plate -= _prism(Pos(0, -p.DISPLAY_GLASS_SHIFT) * Circle(
        p.DISPLAY_WINDOW / 2), -1.0, p.DISPLAY_LIP)
    return plate


def button() -> object:
    """Builds the button tile: the seat and the thread hole.

    Returns:
        Part: 30 x 30 x 6 tile.
    """
    plate = Pos(0, 0, BUTTON_T / 2) * Box(30.0, 30.0, BUTTON_T)
    plate -= Pos(0, 0, BUTTON_T - p.BUTTON_SEAT_DEPTH / 2 + 1.0) * Cylinder(
        p.BUTTON_SEAT_D / 2, p.BUTTON_SEAT_DEPTH + 2.0)
    plate -= Pos(0, 0, BUTTON_T / 2) * Cylinder(
        p.BUTTON_HOLE / 2, BUTTON_T + 2.0)
    return plate


def led() -> object:
    """Builds the LED tile: the strip pocket and the slot behind it.

    Returns:
        Part: 66 x 19 x 6 tile.
    """
    plate = Pos(0, 0, LED_T / 2) * Box(
        p.STRIP_POCKET_W + 8.0, p.STRIP_POCKET_H + 8.0, LED_T)
    plate -= _prism(Pos(0, 0) * RectangleRounded(
        p.STRIP_POCKET_W, p.STRIP_POCKET_H, 1.0),
        LED_T - p.STRIP_POCKET_D, LED_T + 1.0)
    plate -= _prism(Pos(0, 0) * RectangleRounded(
        p.PILL_WINDOW_W, p.PILL_WINDOW_H, 1.0), -1.0, LED_T - p.STRIP_POCKET_D)
    return plate


TILES = {"tile_display": display, "tile_button": button, "tile_led": led}
