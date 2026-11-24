# Face

Roboter's face is a cyclops: one big white eye with a green iris, a brow and a
mouth. It was picked from the options below by the child the device is for; the
green is the eye colour of option H (Kater).

| File | What it is |
| --- | --- |
| `cyclops_expressions.png` | All seven moods and every device state, 2x, unsmoothed |
| `cyclops_idle.gif` | Idle: blinks and glances |
| `cyclops_talking.gif` | Speaking: mouth at syllable rate, small bob |
| `cyclops_tour.gif` | Blends through moods and states |
| `expressions/*.png` | The same expressions, one file each |
| `options/` | The designs that were considered, including the first face |

The images are rendered from the real firmware code (`src/app/face.cpp`)
through a host stand-in for the display library, so edges are as hard as on
the device. Regenerate with:

    cd prototypes/faces && ../../.venv/bin/python make_demo.py

## Code

- `src/app/face.h/.cpp` — look, expressions, blending, blink and glances.
- `src/app/ui.cpp` — maps device state and mood to an expression and a colour
  for the white of the eye; the iris stays green.
- `src/face_test.cpp` — `pio run -e face_test -t upload` loops through every
  mood and state on the device.

An expression is a `face::Params` set: lids (top, bottom, angle, skew), eye
size, where the iris looks, iris and pupil size, brow raise/tilt/skew, mouth
curve/skew/open. To change a mood, edit its row in `face.h` and re-run the demo.

## The first face

Two eyes, two brows, one mouth. Kept in `archive/face-v1-two-eyes/`, with
instructions to restore it.
