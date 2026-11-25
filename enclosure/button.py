"""Button cap: the coral dome over the 10 mm panel button.

The cap floats 2 mm above the seat's floor and drops onto it when the switch
bottoms out, so the floor is the stop. Two recesses from the underside, one
above the other:

- Ø11.5 × 4 for the 10.6 mm nut. It dives into the cap as the cap is pressed.
- Ø5.9 × 4 above it for the red stem, which is glued in.

Inside height is 8 mm, the roof is 2 mm, so the cap is 10 mm high. The dome is a
filleted cylinder rather than an ellipsoid: the same silhouette at this size,
and a tessellation without a pole, which keeps the STL closed.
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
    # Each cutter overlaps the one below by 0.5 mm. Stopping them exactly on
    # each other left a 0.05 mm membrane across the stem's socket.
    cap -= Pos(0, 0, (p.BUTTON_RECESS_DEPTH - 0.05) / 2) * Cylinder(
        p.BUTTON_RECESS_D / 2, p.BUTTON_RECESS_DEPTH + 0.05)
    cap -= Pos(0, 0, p.BUTTON_RECESS_DEPTH + p.BUTTON_ACTUATOR_DEPTH / 2 - 0.25) * Cylinder(
        p.BUTTON_ACTUATOR / 2, p.BUTTON_ACTUATOR_DEPTH + 0.5)
    return cap
