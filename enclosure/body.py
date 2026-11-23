"""Body of the desk companion: a lofted shell with the front cut-outs.

The shell is a loft of horizontal sections (see ``params``). A block behind the
faceplate thickens the front locally, because a 2 mm wall cannot hold the
display, its screws and the faceplate's screw bosses.

Everything is built in place; call :func:`build` with one of the
:data:`params.VARIANTS`.
"""

from __future__ import annotations

from build123d import (
    Box,
    Circle,
    Cylinder,
    Plane,
    Pos,
    RectangleRounded,
    Sketch,
    extrude,
    loft,
    offset,
)

import params as p


def _prism_y(shape: Sketch, y_front: float, y_back: float) -> object:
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


def outer(spec: p.BodySpec) -> object:
    """Builds the outer silhouette as a closed solid.

    Args:
        spec (p.BodySpec): Silhouette to use.

    Returns:
        Part: Solid body outline.
    """
    sections = [Plane.XY.offset(z) * p.outer_section(spec, z)
                for z in p.section_loft_heights(spec)]
    return loft(sections, ruled=False)


def cavity(spec: p.BodySpec) -> object:
    """Builds the hollow inside, open at the floor.

    Args:
        spec (p.BodySpec): Silhouette to use.

    Returns:
        Part: Solid cavity to subtract.
    """
    ceiling = spec.cavity_ceiling()
    heights = [z for z in (0.0, 2.0, 6.0, 12.0, 20.0, 28.0, 36.0, 44.0,
                           52.0, 58.0) if z < ceiling]
    heights.append(ceiling)
    sections = [Plane.XY.offset(z) * p.inner_section(spec, z) for z in heights]
    return loft(sections, ruled=False)


def base_bosses(spec: p.BodySpec) -> list[tuple[float, float]]:
    """Returns the centres of the four base screw bosses.

    The bosses are 18 mm long in Y so they reach into the front and back walls:
    that holds them without ribs and without breaking the outside surface.

    Args:
        spec (p.BodySpec): Silhouette to use.

    Returns:
        list[tuple[float, float]]: Four (x, y) centres.
    """
    box = p.inner_section(spec, 4.0).bounding_box()
    x = p.BASE_BOSS_X
    return [(-x, box.min.Y + 9.0), (x, box.min.Y + 9.0),
            (-x, box.max.Y - 9.0), (x, box.max.Y - 9.0)]


def _front_block() -> object:
    """Returns the thickened front panel behind the faceplate.

    Returns:
        Part: Box 68 wide, 66 tall, from the rebate's back to the block's back.
    """
    # It reaches 1.5 mm into the shell's front wall: touching it exactly would
    # leave a coincident face, and the tessellation turns that into slivers.
    front = p.Y_REBATE_BACK - 1.5
    depth = p.Y_BLOCK_BACK - front
    return Pos(0, front + depth / 2, 35.0) * Box(68.0, depth, 66.0)


def _rebate(body: object) -> object:
    """Cuts the 2 mm rebate the faceplate sits in.

    Args:
        body (Part): Body to cut.

    Returns:
        Part: Body with the rebate.
    """
    pocket = _prism_y(Pos(0, p.PLATE_Z) * RectangleRounded(
        p.PLATE_W + 2 * p.FIT, p.PLATE_H + 2 * p.FIT, p.PLATE_R + p.FIT),
        p.Y_FRONT - 1.0, p.Y_REBATE_BACK)
    # cut() rather than the operator: the rebate's back face is coplanar with
    # the cavity's front, and the operator returned the body unchanged.
    return body.cut(pocket)


def _display(body: object) -> object:
    """Cuts the opening the display board sits in and the lip under its glass.

    The module is inserted from the front. Its board and the 8 mm header behind
    it hang into the cavity, so the opening is a through-hole: the depth of the
    module never has to be pocketed. Only the front millimetre narrows to the
    visible window, and that ring is what stops the glass falling through.

    Args:
        body (Part): Body to cut.

    Returns:
        Part: Body with the display opening.
    """
    lip = p.Y_REBATE_BACK + p.DISPLAY_LIP
    body -= _prism_y(Pos(0, p.DISPLAY_Z) * RectangleRounded(
        p.DISPLAY_OPENING_W, p.DISPLAY_OPENING_H, 1.5), lip, p.Y_BLOCK_BACK)
    # The window follows the glass, which sits 1.15 mm below the board's centre.
    body -= _prism_y(Pos(0, p.DISPLAY_Z - p.DISPLAY_GLASS_SHIFT) * Circle(
        p.DISPLAY_WINDOW / 2), p.Y_REBATE_BACK - 1.0, lip)
    return body


def _led(body: object) -> object:
    """Cuts the LED window and the pocket that carries the strip.

    The strip is pushed in from the front and ends flush with the faceplate's
    back plane, so the air gap to the diffuser is a little over half a
    millimetre.

    Args:
        body (Part): Body to cut.

    Returns:
        Part: Body with the LED features.
    """
    floor = p.Y_REBATE_BACK + p.STRIP_POCKET_D
    # 1 mm corners, not 2: at 2 the rounded corner cuts 0.3 mm into the strip's
    # square corner and the board would not sit flat.
    body -= _prism_y(Pos(0, p.STRIP_Z) * RectangleRounded(
        p.STRIP_POCKET_W, p.STRIP_POCKET_H, 1.0), p.Y_REBATE_BACK, floor)
    body -= _prism_y(Pos(0, p.STRIP_Z) * RectangleRounded(
        p.PILL_WINDOW_W, p.PILL_WINDOW_H, 1.0), floor, p.Y_BLOCK_BACK)
    return body


def mic_face(spec: p.BodySpec) -> float:
    """Returns the y of the flat face the microphone board is glued to.

    The board's upper corner must stay inside the cavity, and above the block the
    dome's front rules that. Body B's dome rises later and leans further, so its
    face sits 2 mm deeper than A's.

    Args:
        spec (p.BodySpec): Silhouette in use.

    Returns:
        float: y of the pad's face.
    """
    top = p.MIC_Z + p.MIC_D / 2
    cave = p.inner_section(spec, min(top, spec.cavity_ceiling() - 0.1))
    return max(p.Y_BLOCK_BACK + 0.1, cave.bounding_box().min.Y + p.MIC_FACE)


def _mic(body: object, shell: object, spec: p.BodySpec) -> object:
    """Cuts the sound hole and the pad the microphone is glued to.

    The hole sits above the faceplate, in the body, not in the plate. Behind it
    the front is no longer the thick block but the dome's shell, so the pad is
    cut against the shell shrunk by one wall: it follows the curve instead of
    poking through it. The board sits 8 mm behind the shell, on the pad's face.

    Args:
        body (Part): Body to cut.
        shell (Part): Outer solid, used as the offset reference.

    Returns:
        Part: Body with the microphone hole and pad.
    """
    guard = offset(shell, -p.WALL)
    face = mic_face(spec)
    pad = _prism_y(Pos(p.MIC_X, p.MIC_Z) * Circle(p.MIC_BOSS_D / 2),
                   p.Y_FRONT, face) & guard
    if pad is not None:
        body += pad
    body -= _prism_y(Pos(p.MIC_X, p.MIC_Z) * Circle(p.MIC_HOLE / 2 + 0.1),
                     p.Y_FRONT - 1.0, face + 1.0)
    return body


def _face_screws(body: object) -> object:
    """Cuts the pockets and clearance holes for the faceplate screws.

    The faceplate carries two bosses that reach back into these pockets; the
    screws come from inside the cavity and press the plate against its rebate.

    Args:
        body (Part): Body to cut.

    Returns:
        Part: Body with the screw features.
    """
    for sx in (-p.FACE_SCREW_X, p.FACE_SCREW_X):
        body -= _prism_y(Pos(sx, p.FACE_SCREW_Z) * Circle(p.FACE_POCKET_D / 2),
                         p.Y_REBATE_BACK, p.Y_REBATE_BACK + p.FACE_POCKET_L)
        body -= _prism_y(Pos(sx, p.FACE_SCREW_Z) * Circle(p.FACE_SCREW_CLEAR / 2),
                         p.Y_REBATE_BACK + p.FACE_POCKET_L, p.Y_BLOCK_BACK + 1.0)
    return body


def _tongue(body: object) -> object:
    """Cuts the slot that takes the faceplate's top lip.

    Args:
        body (Part): Body to cut.

    Returns:
        Part: Body with the slot.
    """
    pocket = _prism_y(Pos(0, p.TONGUE_Z) * RectangleRounded(
        p.TONGUE_W + 0.4, p.TONGUE_H + 0.3, 0.5),
        p.Y_REBATE_BACK, p.Y_REBATE_BACK + p.TONGUE_D + 0.2)
    return body - pocket


def _button(body: object, spec: p.BodySpec) -> object:
    """Cuts the button seat and its thread hole.

    Args:
        body (Part): Body to cut.
        spec (p.BodySpec): Silhouette in use.

    Returns:
        Part: Body with the button features.
    """
    seat = spec.height - p.BUTTON_SEAT_DEPTH
    y = spec.y_front(spec.height - 1.0) + spec.depth(spec.height - 1.0) / 2
    body -= Pos(0, y, seat + 10.0) * Cylinder(p.BUTTON_SEAT_D / 2, 20.0)
    body -= Pos(0, y, (seat + spec.cavity_ceiling()) / 2) * Cylinder(
        p.BUTTON_HOLE / 2, seat - spec.cavity_ceiling())
    return body


def _speaker(body: object, spec: p.BodySpec, shell: object) -> object:
    """Cuts the pad, the grille and the room behind it.

    The pad is not a plain prism: the flank curves away towards the back, and a
    straight pocket breaks through it. Intersecting the prism with a copy of the
    shell shrunk by the wall thickness keeps a constant 1.5 mm in front of the
    cone, whatever the curve does.

    Args:
        body (Part): Body to cut.
        spec (p.BodySpec): Silhouette in use.
        shell (Part): Outer solid, used as the offset reference.

    Returns:
        Part: Body with the speaker opening.
    """
    guard = offset(shell, -p.SPEAKER_WALL)
    pocket = extrude(
        p.side_plane(spec, p.SPEAKER_Z, y=p.SPEAKER_Y, inset=p.SPEAKER_WALL)
        * RectangleRounded(p.SPEAKER_PAD_W, p.SPEAKER_PAD_H, 5.0), -11.0) & guard
    if pocket is not None:
        body -= pocket

    holes = Sketch()
    for iy in range(-8, 9):
        for iz in range(-11, 12):
            x = iy * p.GRILLE_PITCH
            z = iz * p.GRILLE_PITCH
            if (x / 12.0) ** 2 + (z / 16.5) ** 2 <= 1.0:
                holes += Pos(x, z) * Circle(p.GRILLE_HOLE / 2)
    return body - extrude(
        p.side_plane(spec, p.SPEAKER_Z, y=p.SPEAKER_Y) * holes, -3.0)


def _vents(body: object) -> object:
    """Cuts the exhaust and intake slots in the back.

    Two rows: high above the amplifier where the heat collects, low behind the
    base so a chimney can form. Each slot is 3 mm wide and vertical, so its top
    edge is a 3 mm bridge instead of a 12 mm one.

    Args:
        body (Part): Body to cut.

    Returns:
        Part: Body with the vents.
    """
    for centre, height in ((p.VENT_EXHAUST_Z, p.VENT_EXHAUST_H),
                           (p.VENT_INTAKE_Z, p.VENT_INTAKE_H)):
        for index in range(p.VENT_COUNT):
            x = (index - (p.VENT_COUNT - 1) / 2) * p.VENT_PITCH
            body -= _prism_y(
                Pos(x, centre) * RectangleRounded(p.VENT_W, height, 1.4),
                10.0, 45.0)
    return body


def _usb(body: object, spec: p.BodySpec) -> object:
    """Cuts the USB-C flange recess and the connector opening.

    Args:
        body (Part): Body to cut.
        spec (p.BodySpec): Silhouette in use.

    Returns:
        Part: Body with the USB-C opening.
    """
    plane = p.side_plane(spec, p.USB_Z)
    body -= extrude(plane * RectangleRounded(
        p.USB_RECESS_W, p.USB_RECESS_H, 1.5), -p.USB_RECESS_D)
    body -= extrude(plane * RectangleRounded(
        p.USB_CUT_W, p.USB_CUT_H, 1.5), -3.0)
    return body


def _base(body: object, spec: p.BodySpec) -> object:
    """Adds the base bosses and their insert holes.

    Args:
        body (Part): Body to cut.
        spec (p.BodySpec): Silhouette in use.

    Returns:
        Part: Body with the base interface.
    """
    top = p.BASE_FLOOR + p.BASE_BOSS_H
    for x, y in base_bosses(spec):
        body += Pos(x, y, (p.BASE_FLOOR + top) / 2) * Box(
            9.0, 18.0, top - p.BASE_FLOOR)
    for x, y in base_bosses(spec):
        body -= Pos(x, y, p.BASE_FLOOR + p.BASE_INSERT_DEPTH / 2) * Cylinder(
            p.BASE_INSERT_D / 2, p.BASE_INSERT_DEPTH)
    return body


def build(spec: p.BodySpec) -> object:
    """Builds the complete body for one silhouette.

    Args:
        spec (p.BodySpec): Silhouette to use.

    Returns:
        Part: Finished, closed body.
    """
    shell = outer(spec)
    body = shell - cavity(spec)
    body += _front_block()
    body = _rebate(body)
    body = _display(body)
    body = _led(body)
    body = _mic(body, shell, spec)
    body = _face_screws(body)
    body = _tongue(body)
    body = _button(body, spec)
    body = _vents(body)
    body = _speaker(body, spec, shell)
    body = _usb(body, spec)
    body = _base(body, spec)
    return body
