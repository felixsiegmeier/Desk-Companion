# Face v1: two eyes

The first face, replaced by the cyclops (see `docs/face/`). Two white ellipse
eyes with dark pupils, two brows, a bezier mouth, seven moods.

- `ui.cpp`, `ui.h` — the whole UI as it was when the face was replaced
  (includes the LED strip code of that day).
- `face_test.cpp` — the standalone mood tour for `pio run -e face_test`.
- `preview.png` — the neutral face.

To get it back, copy `ui.cpp` to `src/app/ui.cpp` and `face_test.cpp` to
`src/face_test.cpp`, and drop `src/app/face.*` from the `face_test` env.
Not built by PlatformIO: only `src/` is.
