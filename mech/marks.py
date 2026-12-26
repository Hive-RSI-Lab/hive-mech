"""Where a printed part fails its print check, as marks the dash's 3D view shows on the part.

    mech marks PART.step [--rot X Y Z] [-o PART.marks.json]

It runs printable.check on the part as it is printed (--rot, degrees, the same turn build.py uses) and writes
PART.marks.json beside the file. The viewer reads that file by its name. One row a fault:

    {"part": "", "at": [x, y, z], "what": "Wall too thin", "value": "0.16 mm", "limit": "0.8 mm or more", "level": "stop"}

part is the part's name in the CAD file; "" is the file's only part. at is on the part's surface, in the CAD file's own
millimetres with Z up. level: "stop" (it won't print right) or "look" (check it before you print).
Any other tool can write the same file: a drill check, a fit check, a stress run.
"""
from __future__ import annotations

import json
from pathlib import Path

from build123d import Pos, Rot, Vector, Vertex, import_step

from . import printable


def seat(part, rot):
    """part as it is printed, and the way back: (seated part, point on it -> point on the file's part)."""
    p = Rot(*rot) * part
    b = p.bounding_box()
    loc = Pos(-(b.min.X + b.max.X) / 2, -(b.min.Y + b.max.Y) / 2, -b.min.Z) * Rot(*rot)
    inv = loc.inverse()
    return loc * part, lambda v: (inv * Pos(*v)).position


def _on(part, v):
    """The point of part's surface nearest to v."""
    return min((f.distance_to_with_closest_points(Vertex(*v)) for f in part.faces()), key=lambda r: r[0])[1]


def _mid(at):
    return Vector((at[0] + at[3]) / 2, (at[1] + at[4]) / 2, at[2])


def rows(part, rot=(0, 0, 0), name="", nozzle=0.4, **kw):
    q, back = seat(part, rot)
    r = printable.check(q, nozzle=nozzle, **kw)
    out = []

    def add(at, what, value, limit, level):
        p = back(_on(q, _mid(at)))
        out.append({"part": name, "at": [round(p.X, 2), round(p.Y, 2), round(p.Z, 2)],
                    "what": what, "value": value, "limit": limit, "level": level})
    w = r["wall"]
    for t in w["thin"]:
        add(t, "Wall too thin", f"{t[5]} mm", f"{w['min_wall_mm']} mm or more", "stop" if t[5] < nozzle else "look")
    b = r["bridge"]
    for u in b["unsupported"]:
        kind, _, size = u["why"].partition(" ")
        if kind == "bridge":
            add(u["at"], "Gap too wide to print across", size, f"{b['max_bridge_mm']} mm or less", "look")
        elif kind == "ledge":
            add(u["at"], "Ledge printed in the air", size, f"{b['max_ledge_mm']} mm or less", "look")
        else:
            add(u["at"], "Starts in the air", "nothing under it", "must be held from below", "stop")
    if not r["overhang"]["ok"]:
        for f in r["overhang"]["faces"]:
            add(f["at"], "Too steep to print without support", f"{f['mm2']} mm² of it",
                f"{r['overhang']['max_deg']:g}° from upright or less", "look")
    out.sort(key=lambda m: m["level"] != "stop")
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="mech marks", description="marks for the dash's 3D view from the print check")
    ap.add_argument("step", type=Path)
    ap.add_argument("--rot", nargs=3, type=float, default=(0, 0, 0), metavar=("X", "Y", "Z"), help="how the part is turned to print, degrees")
    ap.add_argument("--nozzle", type=float, default=0.4)
    ap.add_argument("-o", type=Path)
    a = ap.parse_args(argv)
    m = rows(import_step(str(a.step)), a.rot, nozzle=a.nozzle)
    to = a.o or a.step.with_suffix(".marks.json")
    to.write_text(json.dumps({"marks": 1, "check": "Print check", "rows": m}, indent=1, ensure_ascii=False) + "\n")
    print(f"{len(m)} marks -> {to}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
