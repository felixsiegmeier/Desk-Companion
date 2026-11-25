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
from OCP.BRepTools import BRepTools

import base
import body
import button
import diffuser
import faceplate
import mockups
import paper
import testpieces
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


def ray_hits(tris: np.ndarray, origin: np.ndarray,
             direction: np.ndarray) -> np.ndarray:
    """Returns the sorted distances at which a ray crosses the surface.

    Moller-Trumbore, vectorised over triangles. A wall is the gap between the
    first two crossings, which makes the measurement independent of how the
    surface curves.

    Args:
        tris (np.ndarray): Triangle corners, shape (n, 3, 3).
        origin (np.ndarray): Ray start, outside the part.
        direction (np.ndarray): Unit direction, pointing inwards.

    Returns:
        np.ndarray: Ascending distances, empty when the ray misses.
    """
    edge1 = tris[:, 1] - tris[:, 0]
    edge2 = tris[:, 2] - tris[:, 0]
    pvec = np.cross(direction, edge2)
    det = np.einsum("ij,ij->i", edge1, pvec)
    usable = np.abs(det) > 1e-12
    inv = np.where(usable, 1.0 / np.where(usable, det, 1.0), 0.0)
    tvec = origin - tris[:, 0]
    u = np.einsum("ij,ij->i", tvec, pvec) * inv
    qvec = np.cross(tvec, edge1)
    v = np.einsum("j,ij->i", direction, qvec) * inv
    distance = np.einsum("ij,ij->i", edge2, qvec) * inv
    hit = usable & (u >= 0) & (v >= 0) & (u + v <= 1) & (distance > 1e-6)
    return np.sort(distance[hit])


def thin_shell(tris: np.ndarray, limit: float = 0.95, cell: float = 8.0,
               crowd: int = 4) -> list[tuple[float, np.ndarray, int]]:
    """Finds regions where the wall is thinner than a nozzle can print.

    Every large triangle of the outer skin is shot along its inward normal and
    the wall is the distance to the next crossing. The skin is told from pockets
    and hole walls by a ray outwards that escapes. A single low sample is a
    tessellation artefact at a hole's rim (a Ø1.2 grille hole cut at a slant
    reads 0.14 mm), a crowd of them is a real thin wall: that is how the dome's
    shoulders (0.2-0.8 mm of 2.0) went unnoticed until the 3D offset.

    Args:
        tris (np.ndarray): Triangle corners, shape (n, 3, 3).
        limit (float): Wall thickness below which a sample counts, in mm.
        cell (float): Edge of the cube samples are grouped in.
        crowd (int): Samples in one cell that make a region.

    Returns:
        list[tuple[float, np.ndarray, int]]: (thinnest wall, centre, samples)
        per region, thinnest first.
    """
    cross = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    length = np.linalg.norm(cross, axis=1)
    big = np.where(length / 2 > 0.5)[0]
    cells: dict[tuple, list] = {}
    for i in big:
        normal = cross[i] / length[i]
        centre = tris[i].mean(axis=0)
        if len(ray_hits(tris, centre + normal * 1e-3, normal)):
            continue
        hits = ray_hits(tris, centre - normal * 1e-3, -normal)
        if len(hits) and hits[0] < limit:
            key = tuple((centre // cell).astype(int))
            cells.setdefault(key, []).append((hits[0], centre))
    found = []
    for samples in cells.values():
        if len(samples) >= crowd:
            found.append((min(t for t, _ in samples),
                          np.mean([c for _, c in samples], axis=0),
                          len(samples)))
    return sorted(found, key=lambda r: r[0])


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
        **{name: build() for name, build in testpieces.TILES.items()},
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

    print("\nbutton stack")
    for suffix, spec in (("a", params.BODY_A), ("b", params.BODY_B)):
        panel = spec.height - params.BUTTON_SEAT_DEPTH - spec.cavity_ceiling()
        nut = params.BUTTON_NUT_T
        ring = params.BUTTON_WASHER_T
        spare = params.BUTTON_THREAD_L - panel - nut - ring
        bare = params.BUTTON_THREAD_L - panel - nut
        gap = params.BUTTON_GAP
        print(f"  body_{suffix}: panel {panel:.2f}, thread "
              f"{params.BUTTON_THREAD_L:.2f}, nut {nut:.2f}, ring {ring:.2f} -> "
              f"{spare:+.2f} with ring, {bare:+.2f} without; "
              f"cap gap {gap:.2f} vs stroke {params.BUTTON_STROKE:.2f}, "
              f"recess {params.BUTTON_RECESS_DEPTH:.1f} deep, nut {params.BUTTON_NUT_T:.2f} tall, dia {params.BUTTON_NUT_D:.1f}")
        if spare < 0:
            failures.append(f"body_{suffix}: button thread {spare:.2f} mm short")
        if gap < params.BUTTON_STROKE:
            failures.append(f"body_{suffix}: cap gap {gap:.2f} mm under the "
                            f"{params.BUTTON_STROKE:.2f} stroke")
        if params.BUTTON_NUT_T > params.BUTTON_RECESS_DEPTH:
            failures.append(f"body_{suffix}: recess {params.BUTTON_RECESS_DEPTH:.1f} "
                            f"mm does not take the {params.BUTTON_NUT_T:.2f} mm nut")
        if params.BUTTON_RECESS_D < params.BUTTON_NUT_D + 0.6:
            failures.append(f"body_{suffix}: recess {params.BUTTON_RECESS_D:.1f} mm "
                            f"clears the nut by under 0.3 mm a side")

    print("\npart checks: bought parts as placeholders, every pair")
    for suffix, spec in (("a", params.BODY_A), ("b", params.BODY_B)):
        solids = {
            f"body_{suffix}": parts[f"body_{suffix}"],
            "faceplate": parts["faceplate"],
            "base": parts[f"base_{suffix}"],
            "diffuser": parts["diffuser"],
            **{name: build() for name, build in mockups.MOCKS.items()},
            **{name: build(spec) for name, build in mockups.BODY_MOCKS.items()},
        }
        # The speaker's frame is designed to bridge the curved flank, and its
        # size is not measured; its wall over the cone is checked separately.
        solids.pop("speaker", None)
        names = list(solids)
        hits = 0
        for index, first in enumerate(names):
            for second in names[index + 1:]:
                found = interference(f"{first} vs {second}",
                                     solids[first], solids[second])
                hits += found is not None
                if found:
                    failures.append(found)
        print(f"  body_{suffix}: {len(names) * (len(names) - 1) // 2} pairs, {hits} hits")

    if args.no_stl:
        print("\nno export requested")
        return 1 if failures else 0

    EXPORT.mkdir(exist_ok=True)
    print()
    for name, part in parts.items():
        path = EXPORT / f"{name}.stl"
        # 0.15 mm chordal deviation is finer than the nozzle can print. The
        # offset faces of the dome tessellate differently with every setting
        # and a few settings leave a stray edge where the ceiling plane meets
        # them, so the first setting that closes the mesh is the one kept.
        for tolerance, angular in ((0.15, 0.25), (0.2, 0.5), (0.1, 0.3),
                                   (0.12, 0.2), (0.25, 0.5), (0.08, 0.2)):
            # OCC keeps the first triangulation unless it is cleared.
            BRepTools.Clean_s(part.wrapped)
            export_stl(part, str(path), tolerance=tolerance,
                       angular_tolerance=angular)
            stats = stl_stats(path)
            if not (stats["open_edges"] or stats["non_manifold"]):
                break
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

    print("\nwall thickness")
    for suffix, spec in (("a", params.BODY_A), ("b", params.BODY_B)):
        tris = preview.load_stl(EXPORT / f"body_{suffix}.stl")
        plane = params.side_plane(spec, params.SPEAKER_Z, y=params.SPEAKER_Y)
        measured = []
        for step in range(12):
            angle = 2 * np.pi * step / 12
            offset = (plane.x_dir * 14.5 * np.cos(angle)
                      + plane.y_dir * 19.0 * np.sin(angle))
            surface = plane.origin + offset
            start = surface + plane.z_dir * 10
            crossings = ray_hits(
                tris, np.array([start.X, start.Y, start.Z]),
                np.array([-plane.z_dir.X, -plane.z_dir.Y, -plane.z_dir.Z]))
            measured.append(float(crossings[1] - crossings[0])
                            if len(crossings) > 1 else float("inf"))
        low, high = min(measured), max(measured)
        print(f"  body_{suffix} speaker wall: {low:.2f} .. {high:.2f} mm "
              f"(nominal {params.SPEAKER_WALL})")
        # The samples run along the pad's normal, not the local surface normal,
        # so where the flank curves away the wall reads thicker. A breakout
        # reads as a jump into the cavity, well past 4 mm.
        if low < 1.0 or high > 4.0:
            failures.append(f"body_{suffix}: speaker wall {low:.2f}..{high:.2f} mm")

        thin = thin_shell(tris)
        print(f"  body_{suffix} thin regions (< 0.95 mm, 4+ samples): {len(thin)}")
        for wall, at, count in thin[:5]:
            print(f"    {wall:.2f} mm at x={at[0]:.0f} y={at[1]:.0f} z={at[2]:.0f} "
                  f"({count} samples)")
        if thin:
            failures.append(f"body_{suffix}: {len(thin)} regions thinner than 0.95 mm")

    print()
    paper.main()
    if failures:
        for line in failures:
            print("FAIL", line)
        return 1
    print("all parts closed, valid and exported")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
