"""Sends a part to the OCP CAD Viewer.

The viewer is a receiver, not an editor: start it in VS Code
("OCP CAD Viewer: Start"), then run this script. Nothing is read from disk,
the geometry is built and handed over.

    ../.venv/bin/python show.py body_a
    ../.venv/bin/python show.py all            # assembled, one colour per part
    ../.venv/bin/python show.py body_b --no-assembly

In VS Code: open this file, pick the interpreter ``.venv/bin/python``, press
F5 — the part appears in the viewer window.
"""

from __future__ import annotations

import argparse

from ocp_vscode import Camera, show

import base
import body
import button
import diffuser
import faceplate
import fit_coupon
import params

MINT = "#9ed0b4"
CREAM = "#efe3c8"
CORAL = "#e8897d"
WHITE = "#f2f2ee"

CHOICES = ("body_a", "body_b", "faceplate", "base_a", "base_b", "button",
           "diffuser", "coupon", "all")


def build(name: str) -> list[tuple[str, object, str]]:
    """Builds one part or the whole device.

    Args:
        name (str): One of :data:`CHOICES`.

    Returns:
        list[tuple[str, object, str]]: ``(name, shape, colour)`` per object.

    Raises:
        ValueError: If the name is unknown.
    """
    single = {
        "body_a": lambda: body.build(params.BODY_A),
        "body_b": lambda: body.build(params.BODY_B),
        "faceplate": faceplate.build,
        "base_a": lambda: base.build(params.BODY_A),
        "base_b": lambda: base.build(params.BODY_B),
        "button": button.build,
        "diffuser": diffuser.build,
        "coupon": fit_coupon.build,
    }
    if name in single:
        colour = {"faceplate": CREAM, "button": CORAL, "diffuser": WHITE}.get(
            name, MINT)
        return [(name, single[name](), colour)]
    if name != "all":
        raise ValueError(f"unknown part {name!r}, choose from {CHOICES}")

    objects = []
    for suffix, spec in (("a", params.BODY_A), ("b", params.BODY_B)):
        if suffix != "a":
            continue  # the viewer gets one device, not two on top of each other
        objects.append((f"body_{suffix}", body.build(spec), MINT))
        objects.append((f"base_{suffix}", base.build(spec), CREAM))
        seat = spec.height - params.BUTTON_SEAT_DEPTH
        y = spec.y_front(spec.height - 1.0) + spec.depth(spec.height - 1.0) / 2
        objects.append(("button", button.build().translate((0, y, seat)), CORAL))
    objects.append(("faceplate", faceplate.build(), CREAM))
    objects.append(("diffuser", diffuser.build(), WHITE))
    return objects


def main() -> None:
    """Parses the part name and shows it."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("part", choices=CHOICES, help="what to show")
    parser.add_argument("--no-assembly", action="store_true",
                        help="hide the other parts for a single part")
    args = parser.parse_args()

    objects = build(args.part)
    for name, shape, colour in objects:
        print(f"{name:12s} {shape.volume / 1000:6.2f} cm3  {colour}")
    show(*[shape for _, shape, _ in objects],
         names=[name for name, _, _ in objects],
         colors=[colour for _, _, colour in objects],
         reset_camera=Camera.RESET)


if __name__ == "__main__":
    main()
