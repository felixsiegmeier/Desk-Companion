"""Builds, checks and exports the enclosure.

Run from ``enclosure/`` with the repository's virtualenv::

    ../.venv/bin/python build.py            # build, check, export, render
    ../.venv/bin/python build.py --no-stl   # checks only

Each part is reported with its solid count, validity, volume and bounding box.
The exported STL is re-read and checked again: a closed surface has every edge
in exactly two triangles, and the sign of the volume tells whether the normals
point outward.
"""

from __future__ import annotations

import argparse
import struct
from pathlib import Path

import numpy as np
from build123d import export_stl

import base
import body
import button
import diffuser
import faceplate
import fit_coupon
import params
import preview

EXPORT = Path(__file__).parent / "export"
PREVIEW = EXPORT / "preview"


def stl_stats(path: Path) -> dict:
    """Checks an exported STL for closure and volume.

    Vertices are welded on a 0.1 um grid so that a shared edge is recognised as
    one, then every undirected edge must appear in exactly two triangles.

    Args:
        path (Path): STL file.

    Returns:
        dict: ``triangles``, ``open_edges``, ``non_manifold``, ``volume``.
    """
    data = path.read_bytes()
    count = struct.unpack("<I", data[80:84])[0]
    raw = np.frombuffer(data, dtype=np.uint8, count=count * 50, offset=84)
    tris = raw.reshape(count, 50)[:, 12:48].copy().view("<f4").reshape(count, 3, 3)

    key = np.round(tris.reshape(-1, 3).astype(np.float64) * 10000).astype(np.int64)
    _, inverse = np.unique(key, axis=0, return_inverse=True)
    index = inverse.reshape(-1, 3)

    edges = np.concatenate([index[:, [0, 1]], index[:, [1, 2]], index[:, [2, 0]]])
    edges.sort(axis=1)
    _, counts = np.unique(edges, axis=0, return_counts=True)

    volume = float(np.einsum(
        "ij,ij->i", tris[:, 0], np.cross(tris[:, 1], tris[:, 2])).sum() / 6.0)
    return {
        "triangles": int(count),
        "open_edges": int((counts == 1).sum()),
        "non_manifold": int((counts > 2).sum()),
        "volume": volume,
    }


def describe(name: str, part) -> dict:
    """Prints and returns the shape report for one part.

    Args:
        name (str): Part name.
        part (Part): The solid.

    Returns:
        dict: Report entries.
    """
    box = part.bounding_box()
    report = {
        "name": name,
        "solids": len(part.solids()),
        "valid": bool(part.is_valid),
        "volume": part.volume,
        "size": (box.size.X, box.size.Y, box.size.Z),
    }
    print(f"{name:12s} solids={report['solids']} valid={report['valid']} "
          f"volume={report['volume'] / 1000:.2f} cm3  "
          f"size={box.size.X:.1f} x {box.size.Y:.1f} x {box.size.Z:.1f}")
    return report


def interference(name: str, left, right, limit: float = 0.01) -> str | None:
    """Checks that two parts do not occupy the same space.

    Args:
        name (str): Label for the report.
        left (Part): First solid.
        right (Part): Second solid.
        limit (float): Allowed overlap in mm3.

    Returns:
        str | None: A failure message, or None when the parts are clear.
    """
    overlap = left & right
    volume = 0.0 if overlap is None else overlap.volume
    print(f"  {name:28s} overlap {volume:7.2f} mm3")
    if volume > limit:
        return f"{name}: parts interfere ({volume:.1f} mm3)"
    return None


def main() -> int:
    """Builds every part, checks it and writes the exports.

    Returns:
        int: Process exit code, non-zero when a check failed.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-stl", action="store_true", help="skip the export")
    parser.add_argument("--no-preview", action="store_true", help="skip the PNGs")
    args = parser.parse_args()

    parts = {
        "body_a": body.build(params.BODY_A),
        "body_b": body.build(params.BODY_B),
        "faceplate": faceplate.build(),
        "base_a": base.build(params.BODY_A),
        "base_b": base.build(params.BODY_B),
        "button": button.build(),
        "diffuser": diffuser.build(),
        "fit_coupon": fit_coupon.build(),
    }

    reports = [describe(name, part) for name, part in parts.items()]

    failures = []
    for report in reports:
        if report["solids"] != 1:
            failures.append(f"{report['name']}: {report['solids']} solids")
        if not report["valid"]:
            failures.append(f"{report['name']}: invalid")

    print("\ninterference checks")
    for suffix, spec in (("a", params.BODY_A), ("b", params.BODY_B)):
        plate = parts["faceplate"]
        failures += filter(None, [
            interference(f"body_{suffix} vs faceplate", parts[f"body_{suffix}"], plate),
            interference(f"body_{suffix} vs base", parts[f"body_{suffix}"], parts[f"base_{suffix}"]),
            interference(f"body_{suffix} vs button", parts[f"body_{suffix}"], parts["button"]),
            interference(f"body_{suffix} vs diffuser", parts[f"body_{suffix}"], parts["diffuser"]),
        ])

    if args.no_stl:
        print("\nno export requested")
        return 1 if failures else 0

    EXPORT.mkdir(exist_ok=True)
    print()
    for name, part in parts.items():
        path = EXPORT / f"{name}.stl"
        # 0.15 mm chordal deviation is finer than the nozzle can print.
        export_stl(part, str(path), tolerance=0.15, angular_tolerance=0.25)
        stats = stl_stats(path)
        print(f"{name:12s} {path.stat().st_size / 1024:7.0f} kB  "
              f"tris={stats['triangles']:6d} open={stats['open_edges']} "
              f"nonmanifold={stats['non_manifold']} "
              f"volume={stats['volume'] / 1000:.2f} cm3")
        if stats["open_edges"] or stats["non_manifold"]:
            failures.append(f"{name}: not closed")
        if stats["volume"] <= 0:
            failures.append(f"{name}: inside out")
        if not args.no_preview:
            preview.render(path, PREVIEW / f"{name}.png")

    print()
    if failures:
        for line in failures:
            print("FAIL", line)
        return 1
    print("all parts closed, valid and exported")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
