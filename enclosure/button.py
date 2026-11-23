"""Button cap: the coral dome over the 10 mm panel button.

The cap sits in the 21 mm seat at the top and covers the actuator. The pocket is
4.2 mm deep, not deeper: the cap has to travel before it bottoms out on the
switch, otherwise it cannot be pressed at all. It is held by friction on the
6 mm actuator; a drop of glue or a small grub screw from the side is enough if it
ever works loose.

The dome is a filleted cylinder rather than an ellipsoid: the same silhouette at
this size, and a tessellation without a pole, which keeps the STL closed.
"""

from __future__ import annotations

from build123d import Axis, Cylinder, GeomType, Pos, fillet

import params as p


def build() -> object:
    """Builds the button cap.

    Returns:
        Part: Cap with the actuator pocket, ready to print dome up.
    """
    cap = Pos(0, 0, p.BUTTON_CAP_H / 2) * Cylinder(p.BUTTON_CAP_D / 2, p.BUTTON_CAP_H)
    top = cap.edges().filter_by(GeomType.CIRCLE).sort_by(Axis.Z)[-1]
    cap = fillet(top, 6.4)
    cap -= Pos(0, 0, p.BUTTON_ACTUATOR_DEPTH / 2 - 0.05) * Cylinder(
        p.BUTTON_ACTUATOR / 2, p.BUTTON_ACTUATOR_DEPTH)
    return cap
