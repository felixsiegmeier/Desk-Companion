# Enclosure

The printable shell for the desk companion, modelled with
[build123d](https://build123d.readthedocs.io). Everything is parametric:
`params.py` holds every dimension, the part modules only build from it.

Target is `~/Documents/Obsidian Vault/Attachments/desk-companion-zielbild-2.png`:
a broad pebble, mint body, cream faceplate, coral button.

![body a](export/preview/body_a.png)

## Toolchain

| Piece | Version |
| --- | --- |
| Python | 3.12.13, managed by `uv` |
| build123d | 0.13.0 |
| ocp-vscode | 4.3.0 |
| VS Code extension | `bernhard-42.ocp-cad-viewer` 4.3.0 |

```sh
cd enclosure
uv venv --python 3.12 ../.venv
uv pip install --python ../.venv/bin/python -r requirements.txt
../.venv/bin/python build.py
```

`build.py` builds every part, checks it, writes `export/*.stl` and renders
`export/preview/*.png`. `--no-stl` stops after the checks, `--no-preview` skips
the images.

For the interactive viewer, start "OCP CAD Viewer: Start" in VS Code, then

```sh
../.venv/bin/python show.py all        # assembled, mint / cream / coral
../.venv/bin/python show.py body_a     # one part
```

The viewer has no file dialog: it displays whatever a Python process sends with
`show()`. `show.py` is that entry point; the geometry itself is generated from
`params.py` on every run.

## Parts

| File | Size | Volume | Notes |
| --- | --- | --- | --- |
| `body_a.stl` | 95.0 × 72.1 × 81.7 | 55.2 cm³ | belly low, tight taper |
| `body_b.stl` | 97.0 × 74.1 × 81.7 | 55.1 cm³ | fuller mid-body, rounder |
| `faceplate.stl` | 64.0 × 64.0 × 2.1 | 5.7 cm³ | fits both bodies |
| `base_a.stl` | 89.5 × 66.8 × 3.2 | 11.7 cm³ | fits `body_a` only |
| `base_b.stl` | 92.0 × 69.1 × 3.2 | 12.4 cm³ | fits `body_b` only |
| `button.stl` | Ø20 × 9.0 | 2.2 cm³ | fits both |
| `diffuser.stl` | 54.0 × 4.6 × 1.0 | 0.3 cm³ | fits both |
| `tile_display.stl` | 48.8 × 56.7 × 3.5 | 4.7 cm³ | the display's opening and lip |
| `tile_led.stl` | 65.7 × 19.2 × 6.0 | 4.4 cm³ | the strip pocket |
| `tile_button.stl` | 30 × 30 × 3.5 | 2.3 cm³ | seat and thread hole, as thick as the body |

The two bodies differ only in silhouette; faceplate, button and diffuser are
shared, the base follows the footprint.

`export/paper/` holds two 1:1 PDFs, the faceplate's front and the body's front.
Print them without scaling and lay the parts on top - the window, the LED bar and
the microphone hole can be checked for two sheets of paper. The 50 mm bar proves
the scale. The tiles exist because a single coupon with every interface weighed
82 g and took hours; each tile carries one interface and a few grams.

## Layout

Front is `-Y`, up is `+Z`, the floor is `z = 0`.

- Faceplate 64 × 64 in a 2.1 mm rebate, its face 0.1 mm behind the body's front.
- Display: a 36.8 × 44.7 through-opening at `z = 40`, narrowed to a Ø33.4
  window in the front millimetre; the glass's rim rests on that lip. The board
  and its 8 mm header hang in the cavity, so the module's depth (4.3 mm, 5.4
  with the tallest part on its back) never has to be pocketed. The window sits
  1.15 mm below the opening's centre because the glass is off-centre on the
  board: its top is 38.7 mm above the board's bottom edge.
- LED: the strip is 57 × 10.5 and its eight LEDs occupy 54.5 × 5 flush with
  one long edge; the other half carries the resistors. Pocket 57.7 × 11.2 × 2.6
  at `z = 9.25` with 1 mm corners, the LED row (and the 54 × 4.6 bar) at `z = 12`. Faceplate
  aperture 54.6 × 5.2, diffuser 54 × 4.6 glued into it. A 56 × 8 slot behind the
  board takes the cables from the back pads; the board lands on its 1.25 mm rim.
- Microphone Ø2.2 at `(0, 70)`, above the faceplate, in the body - the plate
  has no hole. The board is glued on a Ø12 pad 8 mm behind the shell; the pad is
  cut against the shell shrunk by one wall, so it follows the dome instead of
  poking through it. It only fits because the display sits 2 mm lower: above the
  module the cavity is 14.15 mm high and the board is 14.2.
- Button seat Ø21 × 2.3 on top, Ø7.2 thread hole (thread 6.72, bezel 9.6, thread
  length 5.5, nut 2.25, spring ring 1.5, stroke 1.7). The seat's depth is the
  switch's thread budget: 1.2 mm of material leaves 0.55 mm with ring and nut,
  and it puts the cap's bottom level with the seat's rim.
- Button cap: a 2.3 mm pocket for the 6.4 stem plus a Ø10 × 1.5 counterbore for
  the 9.6 bezel under it. The pocket leaves 1.9 mm of travel for the 1.7 stroke;
  the counterbore keeps the cap off the bezel, which would block it after 0.7.
- Speaker: pad 34 × 44 on the right flank, 8 mm forward of the flank's
  centre, Ø1.2 grille. The pocket is cut against the shell shrunk by 1.5 mm,
  not as a straight prism, so it follows the curve and cannot break through.
- USB-C: 13 × 7 opening in a 16 × 10 × 1.2 flange recess, right flank at
  `z = 13`.
- Base: 2 mm plate flush in the floor opening, four M3 insert bosses at
  `x = ±35` - at ±30 their 9 mm width reached into the LED pocket.
- Vents: 5 slots 3 x 12 on the back at `z = 60`, 5 slots 3 x 8 at `z = 14`,
  pitch 6.5. Vertical, so the top edge is a 3 mm bridge; 3.5 mm pillars
  between them keep the shell stiff.

## Assembly order

1. Display from the front into the opening, glass rim on the 1 mm lip; a few
   drops of hot glue along the board's edge from behind. The faceplate covers
   it, its window is the same Ø33.4 and sits on the same centre.
2. LED strip into its pocket with the LED row towards the display, wires
   through the rear slot. Diffuser glued into the faceplate's aperture.
3. Microphone glued face-down on the pad 8 mm behind the shell, port over the
   hole; a foam ring around the port keeps it sealed.
4. Speaker glued into the side pad.
5. Faceplate: top tongue into the slot, then 2× M3×6 from inside through the
   1 mm web into the bosses.
6. Button: nut on the inside of the thread, cap pressed onto the 6 mm
   stem; its pocket is 2.3 mm deep so the switch can travel its 1.7 mm.
7. Base: 4× Ruthex RX-M3x5.7 pressed into the bosses from below, plate in,
   4× M3×8 from underneath.
8. Electronics last; the cavity is 90 × 66 at the floor and 50 mm deep at the
   display.

## Printing

- Body PETG, the rest PLA, 0.4 mm nozzle; body bottom-down, faceplate and base
  flat, button dome up, diffuser flat.
- The outside has no overhang steeper than the taper; no supports on the
  visible shell.
- **Supports inside the body, in PETG.** The dome's inside faces down: 3.6-3.9 cm2
  of it is steeper than 45° (z 70 up), plus a flat ceiling 36 × 27 mm at
  `z = H - 3.44`. Tree supports from the bed, overhang threshold 45-50°, with a
  roof of two layers. They stay in the cavity; the outside is untouched. About
  0.4 cm2 more sits at z 10-20 and 60-70 (pocket tops, vents, mic pad).
- Walls are 2.0 mm everywhere on the shell (see Checks), so 3 perimeters leave
  room for infill. The button panel is 1.14 mm and the base inserts have a
  1.3 mm roof; both are on purpose.
- The USB-C opening bridges 13 mm on its top edge. If it sags, chamfer it and
  do not add supports.
- The vents are vertical for that reason: a horizontal slot would bridge its own
  length, a vertical one only its 3 mm width.
- `body_a` is 81.7 mm tall, not 82: the apex is a small flat hidden under the
  button's seat.

## Checks

`build.py` reports for every part: solid count, `is_valid`, volume, bounding
box, then re-reads the exported STL and counts open and non-manifold edges
(a closed surface has none) plus the signed volume (negative means inverted
normals). Finally it intersects the body with faceplate, base, button and
diffuser; each overlap must be 0.

`thin_shell()` shoots every large triangle of the outer skin along its inward
normal and reports regions where four or more samples in one 8 mm cube find a
wall under 0.95 mm. It exists because the dome's shoulders were 0.2-0.8 mm of a
nominal 2.0 and nothing measured it: the cavity was a cone cut per horizontal
slice, and a horizontal inset of one wall leaves `2 * sin(slope)` on a shallow
dome. The previous `body_b.stl` fails it with 31 regions. The designed 1.0 mm
lips (display and LED) pass because the limit is 0.95.

A ray cast from outside over the speaker pad measures the first two crossings;
a wall reads as a short gap, a breakout as one several millimetres deep.

That is how three real defects were found: the front block only touched the
shell's wall, which left coincident faces and sliver triangles; the base plate
was mirrored because its build plane pointed down; and the speaker pocket, cut
as a straight prism, broke through the rounded corner of the flank and left an
L-shaped hole.

## Deviations from the master prompt

Each one has a reason; none is cosmetic.

1. **Rebate 2.1 mm, not 2.0.** A cut whose back face lies exactly on the
   cavity's front face makes the OCC boolean return the body unchanged. The
   0.1 mm offset also gives the faceplate a shadow line.
2. **Microphone in the body above the plate, not in the plate.** The front stays
   symmetric and the plate keeps no hole. It only fits because the display drops
   2 mm: above the module the cavity is 14.15 mm high and the board is 14.2. Its
   pad is cut against the shell shrunk by one wall, or a plain cylinder would
   poke out of the dome above `z = 70`.
3. **Display pocket corners 1.5 mm.** At 4 mm the wall between pocket and
   window was 0.4 mm and the boolean punched a hole through the front.
4. **Short dome.** The 64 mm faceplate needs a flat front up to `z = 66.3`, so
   only 12–14 mm of dome remain. A rounder top needs a narrower faceplate.
5. **Base as a flush plate.** A 2 mm rebate in a 2 mm wall leaves a knife edge,
   so the plate fills the floor opening and the seam is a hairline.
6. **Button pocket 2.3 mm, not 7.2 and not 4.2.** 7.2 bottomed out on the switch,
   and 4.2 left exactly zero travel (bench test, 2026-11-23). 2.3 = head 4.2 -
   stroke 1.7 - 0.2. **Counterbore 1.5 mm** for the 9.6 bezel: without it the cap
   lands on the bezel after 0.7 mm instead of on the stem.
7. **Button hole 7.2 mm, not 10.3.** The switch's thread is 6.72 mm across and
   its chrome plate 9.6 mm; a 10.3 mm hole let the whole switch drop through.
8. **The visible bar is 4.6 mm, not the strip's 10.5.** The LEDs are 5 mm wide
   and sit at one edge of the board; a 10 mm aperture would show the resistors
   on the other half. The window follows the LED row, not the board.
9. **Faceplate screws beside the display, at `(±24, 22)`.** The LED pocket owns
   the whole lower strip and the strip sits in it; the old bosses at `z = 6`
   pressed into it by 4.75 mm. The 1:1 paper sheet showed it.
   **Strip air gap 0.5 mm** follows from the strip's thickness.
   **Speaker wall 1.18–2.38 mm**: the pocket keeps 1.5 mm perpendicular to the
   shell, and the samples run along the pad's normal, so where the flank curves
   away they read thicker. The speaker's flat face only touches the curved wall
   near its centre; a foam gasket carries the seal.
10. **Cavity above z = 58 is the 3D offset of the shell.** Below it the loft is
    fine, the walls are steep. Above it a horizontal inset left the shoulders
    0.2-0.8 mm thick. The loft ends 0.3 mm inside the offset, so a clean ledge
    joins them: with surfaces within hundredths of each other the boolean left a
    sliver and the STL open edges. The ceiling is 0.06 mm above `H - 3.5`, which
    only exists because at exactly 78.5 the mesher overlaps its own triangles in
    the ceiling plane.
11. **USB recess has a pad behind it, and the cutters start outside.** A flat
    1.2 mm recess on a curving flank left 0.2 mm at the top of B, and cutters
    that began on the tangent plane left a 0.04-0.2 mm skin over the opening.
12. **Insert bosses 7.0 mm, not 6.5.** The roof over the insert hole was 0.8 mm.
9. **One trapezoidal coat instead of a smooth pebble curve.** The taper is a
   power curve per axis; a real superellipse would need a different loft.

## Open

- The vents are 1.5 cm2 of free area. That is enough to stop the shell from
  being a sealed box, not enough to cool a sustained 5 W. If the amplifier turns
  out to run hot, add a third row rather than widening these.

- The bought parts are modelled as placeholder prisms (`mockups.py`) at their
  installed positions and checked in all 36 pairs against the body, the plate,
  the base, the diffuser and the button. That is the check that found the
  faceplate's screw boss inside the LED strip, the base boss inside its pocket
  and the LED pocket's corner radius.
- The fits are measured, not guessed: faceplate 64.0 in a 64.6 rebate, the M3
  insert in Ø4.6, the strip in a 57.7 x 11.2 pocket, the display's board in
  36.8 x 44.7. The three tiles re-check the ones that changed without printing
  a body.
- The grille's hole pattern is a plain ellipse; the reference has a finer,
  denser grid.
- Cable routing inside is undefined beyond "generous cavity".
- The speaker has no decoupling; it is glued to a 1.5 mm wall, and its flat
  frame meets a curved wall, so the gasket does real work.
