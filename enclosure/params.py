"""Shared dimensions and profile maths for the desk companion enclosure.

Every length is in millimetres. The origin sits in the middle of the footprint
on the bottom plane: +X is right, +Y is back, +Z is up. The front face is the
plane ``y = Y_FRONT``; the flat area in that plane carries the faceplate.

The body is a loft. ``BodySpec`` describes the silhouette with two curves: the
width tapers from the base to ``dome_start``, then an ellipsoidal dome closes
the top. The front stays a flat plane in the taper so the faceplate, the
display and the button have something square to sit on.
"""

from __future__ import annotations

from dataclasses import dataclass

from build123d import (
    Axis,
    Kind,
    Plane,
    Rectangle,
    Sketch,
    Vector,
    fillet,
    offset,
)

WALL = 2.0
"""Nominal shell thickness."""

Y_FRONT = -36.0
"""Depth of the flat front plane, where the faceplate's surface sits."""

# 0.1 mm past the wall on purpose: a cut whose back face sits exactly on the
# cavity's front face makes the OCC boolean return the body unchanged. The
# offset also leaves the faceplate a hairline shadow line at the front.
Y_REBATE_BACK = Y_FRONT + WALL - 0.1
"""Back of the faceplate rebate, also the faceplate's back face."""

Y_BLOCK_BACK = Y_REBATE_BACK + 6.0
"""Back of the thickened front panel that carries display and screws."""

FRONT_FLAT = 70.0
"""Width of the flat front area inside which the faceplate sits."""

FIT = 0.3
"""Clearance per side for parts that slide into a recess."""

# --- faceplate ------------------------------------------------------------

PLATE_W = 64.0
PLATE_H = 64.0
PLATE_Z = 34.0  #: centre height of the faceplate
PLATE_R = 8.0

DISPLAY_Z = 40.0  #: centre of the module's opening; 2 mm lower than first
# planned, because above the module the cavity is only 14.15 mm high and the
# microphone board is 14.2 - the two millimetres come from the display.
DISPLAY_WINDOW = 33.4  #: bezel opening, in the body and in the faceplate
# Measured on the face-up module, 2026-11-23: board 36.16 x 44.1, glass
# 35.6 x 38.4 with its flex at the bottom edge. Header at the top.
DISPLAY_OPENING_W = 36.8  #: board 36.16 + 0.3 per side
DISPLAY_OPENING_H = 44.7  #: board 44.1 + 0.3 per side
# The glass's top is 38.7 mm above the board's bottom edge, so the circle's
# centre sits 1.15 mm below the board's centre. The opening follows the board,
# the window follows the glass.
DISPLAY_GLASS_SHIFT = 1.15
# Front lip the glass's rim rests on. 1 mm thick; behind it the opening is a
# through-hole, so the board's 4.3 mm and the 8 mm header simply hang in the
# cavity.
DISPLAY_LIP = 1.0
DISPLAY_BOARD_W = 36.16
DISPLAY_BOARD_H = 44.1
DISPLAY_BOARD_D = 4.3  #: board and glass
DISPLAY_MODULE_D = 5.4  #: with the tallest part on its back

# Measured on the strip, 2026-11-23: the board is 57 x 10.5, the eight LEDs
# occupy 54.5 x 5 and sit flush with one long edge, the other half carries the
# resistors. So the visible bar is 5 mm high, not the board's 10.5, and it has
# to follow the LED row, not the board's centreline.
PILL_W = 54.0  #: diffuser and visible bar, a hair inside the 54.5 LED row
PILL_H = 4.6
DIFFUSER_W = 54.6  #: the aperture's width, so the plate sits in it without a side gap
PILL_Z = 12.0  #: centre of the LED row and of the bar
LED_ROW_H = 5.0
STRIP_W = 57.0
STRIP_H = 10.5
STRIP_T = 2.5
STRIP_FIT = 0.35  #: per side in the pocket
STRIP_POCKET_W = STRIP_W + 2 * STRIP_FIT
STRIP_POCKET_H = STRIP_H + 2 * STRIP_FIT
# The row is flush with the board's upper edge: board centre = bar centre
# minus half the row, plus half the board.
STRIP_Z = PILL_Z + LED_ROW_H / 2 - STRIP_H / 2
# Slot behind the board for the wires. The solder pads sit on the smooth back,
# so the cables leave straight back; the slot runs almost the full length and is
# only 8 high, which leaves the board a 1.25 mm rim above and below to land on.
PILL_WINDOW_W = 56.0
PILL_WINDOW_H = 8.0
# 0.1 more than the board, so its front sits just behind the rebate's floor
# instead of holding the faceplate off.
STRIP_POCKET_D = STRIP_T + 0.1
DIFFUSER_T = 1.0

# The board is 4.3 mm through with 1.1 mm more on its back, and the display's
# opening is a through-hole: the module's back reaches 0.4 mm past the block's
# back. A microphone glued to the block behind the opening would sit in front of
# that, so the centreline between LED and display is dead. The mic goes beside
# the display, where the block is solid and a glue pad has something to hold.
MIC_X = 0.0
MIC_Z = 70.0  #: above the faceplate, 3.7 mm over its edge
MIC_FACE = 0.1  #: the pad's face sits this far behind the cavity's front
MIC_HOLE = 2.2
MIC_D = 14.2  #: INMP441 board
MIC_BOARD_T = 1.2
MIC_BOSS_D = 12.0

# Beside the display's lower flanks, not at the bottom: the LED pocket owns the
# whole lower strip (57.7 wide, z 3.65 .. 14.85) and the strip sits in it, so a
# boss at z = 6 would press into the strip. Found on the 1:1 paper sheet.
FACE_SCREW_X = 24.0
FACE_SCREW_Z = 22.0
FACE_BOSS_D = 5.5
FACE_BOSS_L = 4.0
FACE_POCKET_D = 5.8
FACE_POCKET_L = 5.0
FACE_SCREW_CLEAR = 3.4

TONGUE_W = 20.0
TONGUE_H = 3.0
TONGUE_D = 1.4
TONGUE_Z = PLATE_Z + PLATE_H / 2 - TONGUE_H / 2  #: centre, flush with the top edge

# --- button ---------------------------------------------------------------

# Measured on the switch, 2026-11-23: 6.72 mm across the thread, 9.6 mm across
# the chrome plate behind the cap. The hole must clear the thread and still be
# smaller than that plate, otherwise the whole switch drops through - which is
# exactly what the 10.3 mm hole did.
BUTTON_HOLE = 7.2
BUTTON_SEAT_D = 21.0  #: 0.5 mm per side around the 20 mm cap
# The seat's depth is the switch's thread budget. Measured: thread 5.5, nut
# 2.25, spring ring 1.5. With the ring the material may be up to
# 5.5 - 1.5 - 2.25 = 1.75. 2.3 leaves 1.2 mm of material, 0.55 spare, and puts
# the cap's bottom level with the seat's rim.
BUTTON_SEAT_DEPTH = 2.3
BUTTON_CAP_D = 20.0
BUTTON_CAP_H = 10.0  #: 8 mm of inside from the underside, 2 mm roof
# The cap's underside rests this far above the seat's floor. The seat is a guide
# only: the cap floats over the recess, and the switch's stroke ends when the
# cap reaches the floor. The gap must be at least the stroke.
BUTTON_GAP = 2.0
BUTTON_STROKE = 1.7  #: measured; 2.0 at most
BUTTON_RECESS_D = 11.5  #: nut Ø10.6 plus clearance, the nut dives in here
BUTTON_RECESS_DEPTH = 4.0
BUTTON_ACTUATOR = 5.9  #: red stem, measured 5.8-6.4 across; glued into this hole
BUTTON_ACTUATOR_DEPTH = 4.0  #: the stem goes 4 mm into the cap
BUTTON_PLATE_D = 9.6  #: chrome bezel under the cap, measured
BUTTON_PLATE_T = 1.2
BUTTON_THREAD_D = 6.72  #: measured across the thread
BUTTON_THREAD_L = 5.5  #: measured
BUTTON_NUT_D = 10.6  #: measured, the widest part the cap passes over
BUTTON_NUT_T = 2.25  #: caliper; the sketch's 1.5 is its one wrong number
BUTTON_WASHER_T = 1.5  #: the spring ring, measured

# --- base -----------------------------------------------------------------

BASE_FLOOR = 2.0
"""Height of the plate's top face; the bosses start here."""
BASE_THICKNESS = 2.0
BASE_BOSS_D = 8.0
BASE_BOSS_H = 7.0  #: 1.3 mm roof over the insert hole; 0.8 let a pressed insert bulge it
BASE_INSERT_D = 4.6  #: Ruthex RX-M3x5.7
BASE_INSERT_DEPTH = 5.7
BASE_SCREW_CLEAR = 3.4
# The front pair sits at x = +-35, not +-30: at 30 their 9 mm width reaches into
# the LED strip's pocket (x +-28.85, z 3.65 .. 14.85) and filled its lower
# corners, so the strip would not have gone in.
BASE_BOSS_X = 35.0
FEET_D = 10.0
FEET = ((-32.0, -18.0), (32.0, -18.0), (-32.0, 18.0), (32.0, 18.0))

# --- speaker and USB-C ----------------------------------------------------

SPEAKER_PAD_W = 34.0  #: in Y
SPEAKER_PAD_H = 44.0  #: in Z
SPEAKER_Z = 42.0
# 8 mm forward of the flank's centre: there the side is still straight over the
# speaker's width, so its flat face sits almost flush on the wall.
SPEAKER_Y = -8.0
SPEAKER_WALL = 1.5  #: remaining wall over the grille
SPEAKER_DEPTH = 10.57
GRILLE_HOLE = 1.2
GRILLE_PITCH = 2.3

# Vents: vertical slots on the back, exhaust high above the amplifier, intake
# low behind the base. Vertical because a horizontal slot would have to bridge
# its own width; 3.5 mm pillars between the slots keep the shell stiff.
VENT_W = 3.0
VENT_PITCH = 6.5
VENT_COUNT = 5
VENT_EXHAUST_Z = 60.0
VENT_EXHAUST_H = 12.0
VENT_INTAKE_Z = 14.0
VENT_INTAKE_H = 8.0

USB_Z = 13.0
USB_CUT_W = 13.0
USB_CUT_H = 7.0
USB_RECESS_W = 16.0
USB_RECESS_H = 10.0
USB_RECESS_D = 1.2
USB_BACKING = 1.6  #: material behind the recess floor, wherever the flank falls away


# ponytail: 0.06 mm that is not a design decision. Where the flat ceiling meets
# the offset dome at body A's front corners, the tessellator's triangulation of
# the plane overlaps itself at exactly 78.5 (a stray non-manifold edge in the
# STL) and is clean from 78.56 up. The panel under the button is 1.14 mm
# instead of 1.2; build.py prints the thread budget. The upgrade is a different
# mesher, not a different number.
CEILING_NUDGE = 0.06


@dataclass(frozen=True)
class BodySpec:
    """A body silhouette.

    Attributes:
        name (str): Short name used in file names.
        width_bottom (float): Outer width at the floor.
        width_top (float): Outer width where the dome starts.
        depth_bottom (float): Outer depth at the floor.
        depth_top (float): Outer depth where the dome starts.
        height (float): Total height.
        dome_start (float): Height at which the dome begins.
        width_pow (float): Exponent of the width taper, larger keeps it wide
            lower down and gives a belly.
        depth_pow (float): Same for the depth.
    """

    name: str
    width_bottom: float
    width_top: float
    depth_bottom: float
    depth_top: float
    height: float
    dome_start: float
    width_pow: float
    depth_pow: float

    def dome_scale(self, z: float) -> float:
        """Returns the shrinking factor of the dome at a height.

        Args:
            z (float): Height above the floor.

        Returns:
            float: 1 at ``dome_start``, 0 at the apex.
        """
        u = (z - self.dome_start) / (self.height - self.dome_start)
        u = min(max(u, 0.0), 1.0)
        return max(0.0, 1.0 - u * u) ** 0.5

    def scale(self, z: float) -> float:
        """Returns the section scale that applies at a height.

        Args:
            z (float): Height above the floor.

        Returns:
            float: 1 in the taper, less inside the dome.
        """
        return 1.0 if z <= self.dome_start else self.dome_scale(z)

    def width(self, z: float) -> float:
        """Returns the outer width at a height.

        Args:
            z (float): Height above the floor.

        Returns:
            float: Width in millimetres.
        """
        if z <= self.dome_start:
            t = z / self.dome_start
            return self.width_top + (self.width_bottom - self.width_top) * (1 - t) ** self.width_pow
        return self.width_top * self.dome_scale(z)

    def depth(self, z: float) -> float:
        """Returns the outer depth at a height.

        Args:
            z (float): Height above the floor.

        Returns:
            float: Depth in millimetres.
        """
        if z <= self.dome_start:
            t = z / self.dome_start
            return self.depth_top + (self.depth_bottom - self.depth_top) * (1 - t) ** self.depth_pow
        return self.depth_top * self.dome_scale(z)

    def y_front(self, z: float) -> float:
        """Returns the front plane's position at a height.

        Args:
            z (float): Height above the floor.

        Returns:
            float: y of the front face.
        """
        if z <= self.dome_start:
            return Y_FRONT
        centre = Y_FRONT + self.depth_top / 2
        return centre - self.depth(z) / 2

    def cavity_ceiling(self) -> float:
        """Returns the height of the flat cavity ceiling."""
        return self.height - 3.5 + CEILING_NUDGE


BODY_A = BodySpec(
    name="a",
    width_bottom=95.0,
    width_top=76.0,
    depth_bottom=72.0,
    depth_top=58.0,
    height=82.0,
    dome_start=70.0,
    width_pow=1.6,
    depth_pow=1.4,
)

# 82, not 80: the cavity ceiling is height - 3.5, and above the display module
# (top 62.35) the 14.2 mm microphone board needs 14.15 mm, so B lacked exactly the
# two millimetres it was shorter.
BODY_B = BodySpec(
    name="b",
    width_bottom=97.0,
    width_top=78.0,
    depth_bottom=74.0,
    depth_top=61.0,
    height=82.0,
    dome_start=68.0,
    width_pow=0.8,
    depth_pow=0.85,
)

VARIANTS = {"a": BODY_A, "b": BODY_B}


def rounded_section(width: float, depth: float, y_front: float,
                    flat: float, back_radius: float) -> Sketch:
    """Builds one horizontal section with a flat front and a round back.

    Args:
        width (float): Section width in X.
        depth (float): Section depth in Y.
        y_front (float): y of the flat front edge.
        flat (float): Width of the straight part of the front.
        back_radius (float): Corner radius at the two back corners.

    Returns:
        Sketch: Closed face centred on the origin in Y, shifted to ``y_front``.
    """
    flat = max(0.4, min(flat, width - 0.8))
    front_radius = max(0.2, (width - flat) / 2)
    front_radius = min(front_radius, depth / 2 - 0.2)
    back_radius = min(back_radius, width / 2 - 0.2, depth / 2 - 0.2)
    if front_radius + back_radius > depth - 0.4:
        back_radius = max(0.2, depth - 0.4 - front_radius)

    shape = Rectangle(width, depth)
    shape = fillet(shape.vertices().sort_by(Axis.Y)[:2], front_radius)
    shape = fillet(shape.vertices().sort_by(Axis.Y)[-2:], back_radius)
    return shape.translate((0, y_front + depth / 2))


def outer_section(spec: BodySpec, z: float) -> Sketch:
    """Returns the outer section of a body at a height.

    Args:
        spec (BodySpec): Silhouette to use.
        z (float): Height above the floor.

    Returns:
        Sketch: Section face.
    """
    width = spec.width(z)
    depth = spec.depth(z)
    flat = min(FRONT_FLAT * spec.scale(z), width - 0.8)
    back = 22.0 * spec.scale(z)
    return rounded_section(width, depth, spec.y_front(z), flat, back)


def inner_section(spec: BodySpec, z: float) -> Sketch:
    """Returns the cavity section, offset by one wall thickness.

    Args:
        spec (BodySpec): Silhouette to use.
        z (float): Height above the floor.

    Returns:
        Sketch: Section face of the cavity.
    """
    width = spec.width(z) - 2 * WALL
    depth = spec.depth(z) - 2 * WALL
    flat = min(FRONT_FLAT * spec.scale(z), width + 2 * WALL - 0.8) - 2 * WALL
    back = 22.0 * spec.scale(z) - WALL
    return rounded_section(width, depth, spec.y_front(z) + WALL, flat, back)


def side_plane(spec: BodySpec, z: float, y: float = 0.0,
               inset: float = 0.0) -> Plane:
    """Builds a plane on the right flank, normal pointing outward.

    The wall leans inwards towards the top, so the plane is tilted as well; a
    flat pad cut with it keeps a constant wall thickness.

    Args:
        spec (BodySpec): Silhouette to use.
        z (float): Height of the plane's origin.
        y (float): Depth position of the plane's origin.
        inset (float): Distance to sink the plane into the wall.

    Returns:
        Plane: Local x points back, local y points up, local z points out.
    """
    dz = 0.5
    slope = (spec.width(z + dz) - spec.width(z - dz)) / (2 * dz)
    normal = Vector(1.0, 0.0, -slope).normalized()
    origin = Vector(spec.width(z) / 2, y, z) - normal * inset
    return Plane(origin=origin, x_dir=(0, 1, 0), z_dir=normal)


def section_loft_heights(spec: BodySpec) -> list[float]:
    """Returns the heights sampled by the outer loft.

    The dome needs denser sampling than the taper, otherwise the flat top
    becomes visible and the apex does not close.

    Args:
        spec (BodySpec): Silhouette to use.

    Returns:
        list[float]: Ascending heights, the last one at ``height``.
    """
    heights = [0.0, 2.0, 6.0, 12.0, 20.0, 28.0, 36.0, 44.0, 52.0, 58.0]
    heights = [z for z in heights if z < spec.dome_start]
    heights.append(spec.dome_start)
    # The last section stops just short of the apex: a zero-sized face cannot
    # be lofted, and the small flat it leaves is hidden under the button.
    for u in (0.06, 0.16, 0.28, 0.4, 0.52, 0.63, 0.73, 0.81,
              0.875, 0.925, 0.962, 0.985, 0.999):
        heights.append(spec.dome_start + u * (spec.height - spec.dome_start))
    return heights


def base_outline(spec: BodySpec) -> Sketch:
    """Returns the outline of the base plate.

    The plate closes the floor opening from below and sits flush. Its outline is
    taken at the plate's top edge, not at the floor: the cavity tapers, so the
    upper section is the narrow one and a straight prism must clear it.

    Args:
        spec (BodySpec): Silhouette to use.

    Returns:
        Sketch: Outline, ``FIT`` inside the cavity on every side.
    """
    return offset(inner_section(spec, BASE_THICKNESS), -FIT, kind=Kind.ARC)
