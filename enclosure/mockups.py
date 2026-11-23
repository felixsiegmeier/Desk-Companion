"""Placeholder solids for the bought parts, at their installed positions.

Everything inside the enclosure used to be invisible to the checks: only printed
parts were modelled. That is how the faceplate's screw boss ended up inside the
LED strip's pocket without a single warning - the pocket is air, so the boss
intersected nothing.

These boxes close the gap. They are not models of the parts, only prisms at the
measured sizes, and they are checked against the body and against each other.
A hit means the real part would hit something.
"""

from __future__ import annotations

from build123d import Box, Cylinder, Plane, Pos, RectangleRounded, extrude

import params as p


def display() -> object:
    """Returns the display module: board, back component and pin header.

    Returns:
        Part: 36.16 x 44.1 board, 5.4 mm through, with an 8 mm header at its top.
    """
    # The board's corners are cut, as on the real module; a square box would
    # clash with the opening's 1.5 mm corners. Local x is world x, local y is
    # world z, and the prism runs along -y from the module's back to its front.
    front = p.Y_REBATE_BACK + p.DISPLAY_LIP
    back = front + p.DISPLAY_MODULE_D
    plane = Plane(origin=(0, back, 0), x_dir=(1, 0, 0), z_dir=(0, -1, 0))
    board = extrude(plane * (Pos(0, p.DISPLAY_Z) * RectangleRounded(
        p.DISPLAY_BOARD_W, p.DISPLAY_BOARD_H, 2.5)), p.DISPLAY_MODULE_D)
    top = p.DISPLAY_Z + p.DISPLAY_BOARD_H / 2
    header = Pos(0, front + p.DISPLAY_BOARD_D + 4.0, top - 1.27) * Box(
        20.32, 8.0, 2.54)
    return board + header


def strip() -> object:
    """Returns the LED strip in its pocket.

    Returns:
        Part: 57 x 10.5 board, 2.5 mm through.
    """
    return Pos(0, p.Y_REBATE_BACK + p.STRIP_T / 2, p.STRIP_Z) * Box(
        p.STRIP_W, p.STRIP_T, p.STRIP_H)


def microphone(spec: p.BodySpec) -> object:
    """Returns the INMP441 board as it sits on its pad.

    Args:
        spec (p.BodySpec): Silhouette in use; the pad's depth differs.

    Returns:
        Part: 14.2 x 14.2 board, 1.2 mm thick.
    """
    from body import mic_face

    return Pos(p.MIC_X, mic_face(spec) + p.MIC_BOARD_T / 2, p.MIC_Z) * Box(
        p.MIC_D, p.MIC_BOARD_T, p.MIC_D)


def speaker(spec: p.BodySpec) -> object:
    """Returns the speaker standing in its side pocket.

    Args:
        spec (p.BodySpec): Silhouette in use.

    Returns:
        Part: 34 x 44 frame, 10.57 deep, along the flank's normal.
    """
    plane = p.side_plane(spec, p.SPEAKER_Z, y=p.SPEAKER_Y,
                         inset=p.SPEAKER_WALL)
    return extrude(plane * RectangleRounded(
        p.SPEAKER_PAD_W, p.SPEAKER_PAD_H, 5.0), -p.SPEAKER_DEPTH)


def switch(spec: p.BodySpec) -> object:
    """Returns the panel switch: plate, thread and nut.

    The plate sits in the seat's floor, the thread passes the hole and the nut
    clamps the cavity's ceiling from inside.

    Args:
        spec (p.BodySpec): Silhouette in use.

    Returns:
        Part: Plate, thread and nut.
    """
    floor = spec.height - p.BUTTON_SEAT_DEPTH
    y = (spec.y_front(spec.height - 1.0)
         + spec.depth(spec.height - 1.0) / 2)
    plate = Pos(0, y, floor + p.BUTTON_PLATE_T / 2) * Cylinder(
        p.BUTTON_PLATE_D / 2, p.BUTTON_PLATE_T)
    thread = Pos(0, y, floor - p.BUTTON_THREAD_L / 2) * Cylinder(
        p.BUTTON_THREAD_D / 2, p.BUTTON_THREAD_L)
    washer = Pos(0, y, spec.cavity_ceiling() - p.BUTTON_WASHER_T / 2) * Cylinder(
        p.BUTTON_NUT_D / 2, p.BUTTON_WASHER_T)
    nut = Pos(0, y, spec.cavity_ceiling() - p.BUTTON_WASHER_T
              - p.BUTTON_NUT_T / 2) * Cylinder(
        p.BUTTON_NUT_D / 2, p.BUTTON_NUT_T)
    return plate + thread + washer + nut


def button(spec: p.BodySpec) -> object:
    """Returns the printed cap at its installed height, not its print height.

    The part's own model stands at the origin for printing, so checking it
    against the body says nothing. This is where it really sits.

    Args:
        spec (p.BodySpec): Silhouette in use.

    Returns:
        Part: Ø20 x 9 cap with its actuator pocket, on the switch's plate.
    """
    floor = spec.height - p.BUTTON_SEAT_DEPTH + p.BUTTON_PLATE_T
    y = (spec.y_front(spec.height - 1.0)
         + spec.depth(spec.height - 1.0) / 2)
    cap = Pos(0, y, floor + p.BUTTON_CAP_H / 2) * Cylinder(
        p.BUTTON_CAP_D / 2, p.BUTTON_CAP_H)
    cap -= Pos(0, y, floor + p.BUTTON_ACTUATOR_DEPTH / 2 - 0.05) * Cylinder(
        p.BUTTON_ACTUATOR / 2, p.BUTTON_ACTUATOR_DEPTH)
    return cap


MOCKS = {"display": display, "strip": strip}
BODY_MOCKS = {"mic_board": microphone, "speaker": speaker,
              "switch": switch, "button_installed": button}
