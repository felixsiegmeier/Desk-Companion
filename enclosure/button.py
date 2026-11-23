"""Button cap: the coral dome over the 10 mm panel button.

The cap sits in the 21 mm seat at the top and covers the switch's head. Two
recesses, not one:

- a 2.3 mm pocket for the 6.4 mm stem. The head is 4.2 tall and the stroke is
  1.7, so 2.3 leaves the cap's bottom 1.9 mm above the seat's floor - the stroke
  fits with 0.2 to spare. Deeper and the cap cannot be pressed, shallower and it
  rides too high.
- a 10 mm counterbore, 1.5 deep, for the 9.6 mm chrome bezel under it. Without
  it the cap lands on the bezel after 0.7 mm instead of on the stem.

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
    cap -= Pos(0, 0, p.BUTTON_BEZEL_CLEAR / 2 - 0.05) * Cylinder(
        p.BUTTON_BEZEL_CLEAR_D / 2, p.BUTTON_BEZEL_CLEAR)
    return cap
