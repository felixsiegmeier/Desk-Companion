"""Diffuser: the 1 mm white plate in front of the LED strip.

It is 54.6 x 4.6, not the strip's 57 x 10.5: the aperture is 54.6 wide, and
the plate fills it, so there is no side gap for the light to leak through. the eight LEDs only occupy a 5 mm
band along one edge of the board, and the other half carries the resistors.
It sits in the faceplate's aperture, 0.4 mm behind the front surface, and the
strip ends 0.5 mm behind it. That gap is what turns eight points into one soft
bar; without it the individual LEDs stay visible.
"""

from __future__ import annotations

from build123d import Plane, Pos, RectangleRounded, extrude

import params as p


def build() -> object:
    """Builds the diffuser plate.

    Returns:
        Part: 54.6 x 4.6 x 1 plate with rounded corners.
    """
    y_front = p.Y_FRONT + 0.5
    y_back = y_front + p.DIFFUSER_T
    plane = Plane(origin=(0, y_back, 0), x_dir=(1, 0, 0), z_dir=(0, -1, 0))
    shape = Pos(0, p.PILL_Z) * RectangleRounded(p.DIFFUSER_W, p.PILL_H, 1.0)
    return extrude(plane * shape, y_back - y_front)
