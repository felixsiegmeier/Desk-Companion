"""STL preview: a small z-buffer renderer for checking a part.

There is no viewer running most of the time, so this renders an STL to a PNG
with PIL. It is a visual aid, not a renderer: flat shading, orthographic, no
anti-aliasing. Enough to spot a hole, a floating boss or a wrong cut.
"""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np
from PIL import Image


def load_stl(path: str | Path) -> np.ndarray:
    """Reads a binary STL into an (n, 3, 3) array of triangles.

    Args:
        path (str | Path): STL file.

    Returns:
        np.ndarray: Triangle corners, shape (n, 3, 3).
    """
    data = Path(path).read_bytes()
    count = struct.unpack("<I", data[80:84])[0]
    if 84 + count * 50 != len(data):
        raise ValueError(f"{path}: not a binary STL")
    raw = np.frombuffer(data, dtype=np.uint8, count=count * 50, offset=84)
    corners = raw.reshape(count, 50)[:, 12:48].copy().view("<f4")
    return corners.reshape(count, 3, 3).astype(np.float64)


def render(path: str | Path, out: str | Path, size: tuple[int, int] = (900, 720),
           azimuth: float = 295.0, elevation: float = 14.0,
           background: tuple[int, int, int] = (245, 244, 240)) -> Path:
    """Renders an STL to a PNG with a z-buffer.

    Args:
        path (str | Path): STL file.
        out (str | Path): PNG file.
        size (tuple[int, int]): Image size in pixels.
        azimuth (float): Camera azimuth in degrees; 180 looks at the front.
        elevation (float): Camera elevation in degrees.
        background (tuple[int, int, int]): Background colour.

    Returns:
        Path: The written file.
    """
    tris = load_stl(path)
    if tris.size == 0:
        raise ValueError(f"{path}: empty")

    az = np.radians(azimuth)
    el = np.radians(elevation)
    view = np.array([np.cos(el) * np.cos(az), np.cos(el) * np.sin(az), np.sin(el)])
    right = np.cross(np.array([0.0, 0.0, 1.0]), view)
    right /= np.linalg.norm(right)
    up = np.cross(view, right)

    screen = np.stack([tris @ right, tris @ up], axis=-1)
    depth = tris @ view

    lo = screen.reshape(-1, 2).min(axis=0)
    hi = screen.reshape(-1, 2).max(axis=0)
    scale = min((size[0] - 40) / (hi[0] - lo[0]), (size[1] - 40) / (hi[1] - lo[1]))
    pixels = (screen - (lo + hi) / 2) * scale
    pixels[..., 0] += size[0] / 2
    pixels[..., 1] = size[1] / 2 - pixels[..., 1]

    normal = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    length = np.linalg.norm(normal, axis=1)
    length[length == 0] = 1.0
    normal = normal / length[:, None]
    light = np.array([0.3, -0.6, 0.74])
    light /= np.linalg.norm(light)
    shade = 0.24 + 0.76 * np.clip(np.abs(normal @ light), 0.0, 1.0)
    base = np.array([158, 209, 184], dtype=np.float64)
    colours = np.clip(shade[:, None] * base[None, :], 0, 255)

    zbuffer = np.full((size[1], size[0]), -np.inf)
    image = np.array(background, dtype=np.float64) * np.ones((size[1], size[0], 1))

    for index in range(len(tris)):
        p = pixels[index]
        x0 = max(int(np.floor(p[:, 0].min())), 0)
        x1 = min(int(np.ceil(p[:, 0].max())), size[0] - 1)
        y0 = max(int(np.floor(p[:, 1].min())), 0)
        y1 = min(int(np.ceil(p[:, 1].max())), size[1] - 1)
        if x1 < x0 or y1 < y0:
            continue

        xs = np.arange(x0, x1 + 1) + 0.5
        ys = np.arange(y0, y1 + 1) + 0.5
        grid_x, grid_y = np.meshgrid(xs, ys)

        ax, ay = p[0]
        bx, by = p[1]
        cx, cy = p[2]
        denominator = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(denominator) < 1e-12:
            continue
        wa = ((by - cy) * (grid_x - cx) + (cx - bx) * (grid_y - cy)) / denominator
        wb = ((cy - ay) * (grid_x - cx) + (ax - cx) * (grid_y - cy)) / denominator
        wc = 1.0 - wa - wb
        inside = (wa >= 0) & (wb >= 0) & (wc >= 0)
        if not inside.any():
            continue

        z = wa * depth[index, 0] + wb * depth[index, 1] + wc * depth[index, 2]
        patch = zbuffer[y0:y1 + 1, x0:x1 + 1]
        closer = inside & (z > patch)
        if not closer.any():
            continue
        patch[closer] = z[closer]
        target = image[y0:y1 + 1, x0:x1 + 1]
        target[closer] = colours[index]

    path_out = Path(out)
    path_out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(image.clip(0, 255).astype(np.uint8)).save(path_out)
    return path_out
