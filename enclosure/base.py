"""Base plate: closes the floor opening and carries four M3 inserts.

The plate drops into the floor opening from below and ends flush with the body,
so the seam is a hairline. Four screws come from underneath into Ruthex
RX-M3x5.7 inserts in bosses that reach into the front and back walls.
"""

from __future__ import annotations

from build123d import Cylinder, Pos, extrude

import params as p
from body import base_bosses


def build(spec: p.BodySpec) -> object:
    """Builds the base plate for one silhouette.

    Args:
        spec (p.BodySpec): Silhouette to use.

    Returns:
        Part: Closed base plate with screw holes and feet.
    """
    # Plane.XY, not a plane pointing down: the latter maps local +y to world -y
    # and silently mirrors the outline, which puts the round side at the front.
    plate = extrude(p.base_outline(spec), p.BASE_THICKNESS)

    for x, y in base_bosses(spec):
        plate -= Pos(x, y, p.BASE_THICKNESS / 2) * Cylinder(
            p.BASE_SCREW_CLEAR / 2, p.BASE_THICKNESS + 1.0)
        plate -= Pos(x, y, 0.8) * Cylinder(3.2, 1.6)

    for x, y in p.FEET:
        plate += Pos(x, y, -0.6) * Cylinder(p.FEET_D / 2, 1.2)

    return plate
