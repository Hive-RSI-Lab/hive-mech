"""The fit check: does an enclosure, as assembled, hold this board?

    report = check(board, {"base": base, "lid": lid})
    report["ok"], report["checks"]

Each check is a name, ok, and what it measured; `ok` is all of them.

- board_clear: the board's outline slab touches no part of the enclosure
  (a locating peg inside a mounting hole is fine).
- board_gap: the board drops in: nothing of the enclosure within min_gap
  (default 0.1 mm) of its outline's edge, through its thickness. A wall
  that only touches the board passes board_clear but won't take a printed
  part's tolerance.
- parts_clear: no part's box (courtyard x height, as mech.kicad read it),
  nor the box of a through-hole part's leads under the board, runs into the
  enclosure.
- added_parts_clear: what the script added to the board (Board.add_box: a
  heatsink, a binding post's nut, a second board) doesn't sit inside the
  board's own parts or their leads. Only when something was added.
- parts_apart: the enclosure's own parts (base, lid, buttons) don't run
  into each other as assembled.
- lid_covers: seen from above, the lid and the base's wall tops together
  cover the base's whole outer plan, so nothing is left open over the
  cavity but the holes cut into the lid. Only when there is a "base" and a
  "lid" (lid=, base= name others).
- port_<ref>: the opening the mating plug needs (the connector's face,
  grown to the plug's body for the port's kind: mech.kicad.PLUGS), carried
  straight out through the wall, is open; and the face sits no deeper
  behind the outside than the kind allows (a plug has to reach it).
  max_recess overrides that: a number for every port, or {ref: mm, "*": mm}.
  A round plug (SMA, BNC: kicad.ROUND) needs a round column, its plug's
  diameter across, so a round hole of that size passes.
- reach_<ref>: a switch, button or encoder among the board's top_access
  parts can be worked with the box closed: nothing is over it, or one
  separate printed piece is (a button cap, a knob), within max_play (1 mm)
  of it and standing out past the case round it. The way out is up; down
  through the floor for a part on the board's bottom; and out through the
  wall for one named right-angle at an edge. A tongue cut in the lid itself
  reads as lid: skip the check and say so.
- plug_<ref>: a connector that mates from above has its plug's room: a
  column the size of the plug, from the connector's top out through the lid,
  is clear. plug_known=False says the plug's size isn't known (it is also a
  line in the report's notes) and the column is the connector's own size.
- solid_<part>: the part is closed solids throughout. A surface or an open
  mesh overlaps everything by 0 mm^3, so every check below would pass it.
- measured: only there, and failed, when an overlap couldn't be worked out.
- goes_in, lid_goes_on: the board gets from outside into the base, and the
  lid comes down over it: straight, along the board through an open end, or
  one edge first, tilted (mech.assemble). Every other check sees only the
  shut case, and a connector that stands through a closed hole in the wall
  can be right there and still have no way in. Needs parts of those names.
  Parts the script added (Board.add_box) go into the base on their own:
  goes_in leaves them out, not_moved names them, and nothing says they get in.
- board_rests: only when no hole_ check runs (a board with no holes, or
  holes that hold nothing): something solid is within 0.5 mm under the
  board, on both sides of its middle. It doesn't judge what holds it down.
- hole_<ref>: something solid holds the board under each mounting hole
  (an annulus round the hole, just below the board).
- screw_<ref>: something can go through each mounting hole: under the board
  its axis is open (a pilot or clearance hole for the screw, 2 mm down),
  or a peg fills the hole in the board. A boss left solid under the hole
  holds the board up but can't fix it.
- keepout_<name>: each keep-out volume on the board (Board.add_cone: a
  radar, IR or light sensor's field-of-view cone; Board.add_keepout_box)
  is empty of every enclosure part but the ones it lets through (a clear
  window). A cone with no length runs out past the enclosure.
- bed_<name>: each printed part fits the printer's bed (default 220 x 220 x
  250 mm), turned as `mech build` prints it.
- overhang_<name>, bridge_<name>, wall_<name>: each printed part, turned as
  it prints, prints without support: no surface steeper than 45 degrees
  from upright, every flat downward face held by wall (a bridge at most
  max_bridge across, a ledge at most a nozzle width out), no wall thinner
  than two nozzle widths (mech.printable). Only when the printed parts are
  given (`mech build`, `mech fit` and `mech score` give them); FIT's
  `printing` passes printable.check's keyword args (nozzle, max_bridge, ...).

It also lists which top_access parts (switches, LEDs, IR receivers) have an opening above them (below them, for a part on the
board's bottom side, seen through the floor), without judging the LEDs, IR
receivers and displays (a thin or clear lid can be right over them), every
check FIT's `skip` left out with the reason given, and each part's volume and
mass.
"""
from __future__ import annotations

import ctypes
import gc
import json
import math

from build123d import Axis, CenterOf, Compound, Cylinder, Face, Kind, Part, Polygon, Pos, Rot, extrude, offset

from .assemble import way_in
from .box import block, cylinder, keepout_solid
from .kicad import ADDED, ROUND, Board, is_encoder, is_switch, past_edge, plugs_from_above, switch_edge, top_plug

EPS = 0.01  # mm^3: an overlap smaller than this is touching, not hitting
PETG = 1.27  # g/cm^3
MAX_PLAY = 1.0  # mm between a switch and the cap that works it
MAX_SHAFT = 20.0  # mm an encoder's shaft can stand out of a body drawn without it
KNOB_RING = 10.0  # mm across, round the shaft: the wall of a knob's bore is within it
GUESS_ROOM = 10.0  # mm over a part of guessed height that must be free before the guess stops mattering
SMALL = 4.0  # mm: a surface part no wider than this is lower than the reader's guess
MIN_BORE = 3.0    # mm of a knob's bore that takes hold of a shaft


# What check() couldn't work out: a boolean OCC gave up on. An overlap that
# failed is no proof of a gap, so each one fails the `measured` check.
_FAILED: list[str] = []


def _vol(shape) -> float:
    return abs(shape.volume) if shape is not None else 0.0


def _overlap(a, b) -> float:
    try:
        return _vol(a & b)
    except Exception as e:
        _FAILED.append(f"{type(e).__name__}: {e}"[:160])
        return 0.0


def _not_solid(part) -> str:
    """Why a boolean with this part proves nothing, or "" when it is closed
    solids throughout. A surface (an open mesh, a STEP of faces) overlaps
    everything by 0 mm^3, which would read as clear of everything."""
    solids = part.solids()
    if not solids:
        return "no solid in it: a surface or an open mesh"
    loose = len(part.faces()) - sum(len(s.faces()) for s in solids)
    if loose > 0:
        return f"{loose} face(s) belong to no solid"
    if any(s.volume <= 0 for s in solids):
        return "a solid turned inside out, or with no volume"
    if any(not s.is_valid for s in solids):
        return "a solid that isn't closed or crosses itself"
    return ""


def _rests(board: Board, parts: list, reach: float = 0.5) -> tuple[bool, dict]:
    """Does anything hold the board from below: solid within reach under it
    (card guides leave a little play), on both sides of its middle whichever
    way you look, so it doesn't tip off?"""
    under = Pos(0, 0, -reach) * extrude(Polygon(*[tuple(p) for p in board.outline], align=None), amount=reach)
    face = Polygon(*[tuple(p) for p in board.outline], align=None).center()
    su, area, turns = _span(under), 0.0, []
    for e in parts:
        if not _boxes_meet(su, _span(e), tol=0.0):
            continue
        try:
            held = under & e
        except Exception as x:
            _FAILED.append(f"{type(x).__name__}: {x}"[:160])
            continue
        v = _vol(held)
        if v < EPS:
            continue
        area += v / reach
        turns += [math.atan2(p.Y - face.Y, p.X - face.X) for p in held.vertices()]
        # Round material (a post) has few corners: its box's say where it is.
        for s in held.solids():
            x0, y0, _, x1, y1, _ = _span(s)
            turns += [math.atan2(y - face.Y, x - face.X) for x in (x0, x1) for y in (y0, y1)]
    turns.sort()
    gaps = [b - a for a, b in zip(turns, turns[1:])] + ([turns[0] + 2 * math.pi - turns[-1]] if turns else [])
    return bool(turns) and max(gaps) <= math.pi + 1e-6, {
        "under_mm2": round(area, 1), "within_mm": reach, "around_middle": bool(turns) and max(gaps) <= math.pi + 1e-6}


def _guessed(board: Board, parts: dict) -> list:
    """The parts whose guessed height decides something: a port's (its opening
    is cut round the guess), and one with plastic close enough over it that
    the real part could run into it."""
    ports, out = {q.ref for q in board.ports}, []
    spans = {n: _span(e) for n, e in parts.items()}
    for p in board.parts:
        if p.height_from != "guess" or p.z[1] <= p.z[0]:
            continue
        if p.ref in ports:
            out.append({"ref": p.ref, "guess_mm": round(p.z[1] - p.z[0], 2), "why": "its opening is cut to the guess"})
            continue
        x0, y0, x1, y1 = p.bbox
        if not p.tht and min(x1 - x0, y1 - y0) <= SMALL:
            continue
        up = p.side != "bottom"
        far = p.z[1] + GUESS_ROOM if up else p.z[0] - GUESS_ROOM
        col = block(x0, y0, p.z[1] if up else far, x1, y1, far if up else p.z[0])
        sc, room = _span(col), {}
        for n, e in parts.items():
            if not _boxes_meet(sc, spans[n], tol=0.0) or _overlap(col, e) < EPS:
                continue
            bb = (col & e).bounding_box()
            room[n] = round(bb.min.Z - p.z[1] if up else p.z[0] - bb.max.Z, 1)
        if room:
            near = min(room, key=room.get)
            out.append({"ref": p.ref, "guess_mm": round(p.z[1] - p.z[0], 2), "why": f"{near} is {room[near]} mm past the guess"})
    return out


def _tight(parts: dict, gap: float) -> list:
    """Pairs of parts with no play between them: one pushed gap mm runs into
    the other both ways, east and west or north and south, so it can't have
    gone in. A touch on one side is a rest (a button's flange on the front
    wall), and a lid on the walls touches them only from above."""
    out, names = [], list(parts)
    d = gap - 0.01
    spans = {n: _span(parts[n]) for n in names}
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if not _boxes_meet(spans[a], spans[b], tol=gap) or _overlap(parts[a], parts[b]) >= EPS:
                continue    # apart, or in each other: parts_apart says so
            # Only the slice where the two meet: whole parts pushed through each other took 140 MB on the product's boxes.
            sa, sb = spans[a], spans[b]
            near = block(*(max(sa[k], sb[k]) - gap for k in range(3)), *(min(sa[k + 3], sb[k + 3]) + gap for k in range(3)))
            try:
                pa, pb = parts[a] & near, parts[b] & near
            except Exception as e:
                _FAILED.append(f"{type(e).__name__}: {e}"[:160])
                continue
            if any(q is None or not q.solids() for q in (pa, pb)):
                continue    # their boxes meet there, the parts don't
            held = [w for ways, x, y in (("EW", d, 0), ("NS", 0, d))
                    if _overlap(Pos(x, y, 0) * pb, pa) >= EPS and _overlap(Pos(-x, -y, 0) * pb, pa) >= EPS for w in ways]
            if held:
                out.append({"parts": [a, b], "sides": held})
    return out


def board_solid(board: Board, holes: bool = False) -> Part:
    """The board's outline slab; with holes, its mounting holes cut
    through it, 0.05 mm a side small: a peg in one is no clash, unless it is
    as wide as the hole and wouldn't go in."""
    slab = extrude(Polygon(*[tuple(p) for p in board.outline], align=None), amount=board.thickness)
    for h in board.holes if holes else ():
        slab -= cylinder(h.x, h.y, -1.0, board.thickness + 1.0, h.drill - 0.1)
    return slab


def board_ring(board: Board, gap: float) -> Part:
    """The band gap wide round the board's outline, through its thickness."""
    face = Polygon(*[tuple(p) for p in board.outline], align=None)
    return extrude(offset(face, amount=gap, kind=Kind.INTERSECTION), amount=board.thickness) - board_solid(board)


def part_box(p) -> Part:
    return block(p.bbox[0], p.bbox[1], p.z[0], p.bbox[2], p.bbox[3], p.z[1])


def lead_box(p, size=(1e9, 1e9)) -> Part | None:
    """Where a through-hole part's leads stick out past the board's other
    face: its box, but only over the board (leads go through it), so a
    connector that overhangs the edge doesn't claim the wall under it."""
    x0, y0 = max(p.bbox[0], 0.0), max(p.bbox[1], 0.0)
    x1, y1 = min(p.bbox[2], size[0]), min(p.bbox[3], size[1])
    if x1 - x0 < 0.01 or y1 - y0 < 0.01:
        return None
    if p.side == "top":
        return block(x0, y0, -p.under, x1, y1, 0.0)
    return block(x0, y0, p.z[1], x1, y1, p.z[1] + p.under)


def _box(p) -> tuple:
    return (p.bbox[0], p.bbox[1], p.z[0], p.bbox[2], p.bbox[3], p.z[1])


def _lead_span(p) -> tuple:
    """lead_box's corners, as numbers."""
    z = (-p.under, 0.0) if p.side == "top" else (p.z[1], p.z[1] + p.under)
    return (p.bbox[0], p.bbox[1], z[0], p.bbox[2], p.bbox[3], z[1])


def _boxes_meet(a, b, tol=0.01) -> bool:
    """Two boxes (x0, y0, z0, x1, y1, z1) overlap by more than tol on every axis."""
    return all(min(a[i + 3], b[i + 3]) - max(a[i], b[i]) > tol for i in range(3))


def _span(shape) -> tuple:
    """shape's bounding box as (x0, y0, z0, x1, y1, z1)."""
    bb = shape.bounding_box()
    return (bb.min.X, bb.min.Y, bb.min.Z, bb.max.X, bb.max.Y, bb.max.Z)


def _section(part, z: float, fill: bool) -> list:
    """The faces where the plane at z cuts part, laid down at z = 0; fill: each with its holes filled in."""
    bb = part.bounding_box()
    slab = block(bb.min.X - 1, bb.min.Y - 1, z, bb.max.X + 1, bb.max.Y + 1, z + 0.02)
    try:
        cut = part & slab
    except Exception:
        return []
    out = []
    for f in cut.faces().filter_by(Axis.Z):
        if abs(f.center().Z - z) < 1e-3:
            out.append(Pos(0, 0, -z) * (Face(f.outer_wire()) if fill else f))
    return out


def _plan(part, levels: int = 8, fill: bool = True) -> list:
    """part seen from above, as faces: its sections at `levels` heights through it."""
    bb = part.bounding_box()
    z0, z1 = bb.min.Z + 0.05, bb.max.Z - 0.05
    if z1 <= z0:
        return []
    return [f for i in range(levels) for f in _section(part, z0 + (z1 - z0) * i / (levels - 1), fill)]


def _fuse(faces: list):
    if not faces:
        return None
    out = faces[0]
    for f in faces[1:]:
        out = out + f
    return out


def lid_gap(base, lid, sliver: float = 0.5) -> dict:
    """What of the base's outer plan neither the lid's outline nor the base's
    wall tops cover, from above. Slivers narrower than 2 x sliver (a lid
    dropped inside the walls with a fit gap) don't count."""
    need = _fuse(_plan(base))
    bb = base.bounding_box()
    have = _fuse(_plan(lid) + _section(base, bb.max.Z - 0.05, fill=False))
    if need is None:
        return {"open_mm2": 0.0, "where": []}
    rest = need - have if have is not None else need
    area, where = 0.0, []
    for f in rest.faces():
        try:
            core = offset(f, amount=-sliver, kind=Kind.INTERSECTION)
            if core is None or _vol_area(core) < 1e-3:
                continue
        except Exception:  # shrunk away to nothing
            continue
        area += f.area
        b = f.bounding_box()
        where.append([round(b.min.X, 1), round(b.min.Y, 1), round(b.max.X, 1), round(b.max.Y, 1)])
    return {"open_mm2": round(area, 1), "where": where}


def _way(board: Board, p) -> tuple[int, int]:
    """(axis, sign) of the way a person reaches this part: 2, 1 is up."""
    edge = switch_edge(p, board.size) if is_switch(p) else None
    if edge:
        return {"W": (0, -1), "E": (0, 1), "S": (1, -1), "N": (1, 1)}[edge]
    return 2, -1 if p.side == "bottom" else 1


def _bounds(shape) -> tuple[list, list]:
    bb = shape.bounding_box()
    return [bb.min.X, bb.min.Y, bb.min.Z], [bb.max.X, bb.max.Y, bb.max.Z]


def _column(p, axis: int, sign: int, outer: tuple, across=(1.0, 1.0), back: float = 0.0, round_: bool = False) -> Part:
    """The room straight out of a part's middle along its way: from its face
    (back mm behind it) to 1 mm past the case, or past the part when that
    stands out further."""
    lo, hi = [p.bbox[0], p.bbox[1], p.z[0]], [p.bbox[2], p.bbox[3], p.z[1]]
    face = hi[axis] if sign > 0 else lo[axis]
    end = max(outer[1][axis], face) + 1 if sign > 0 else min(outer[0][axis], face) - 1
    a, b = sorted((face + sign * (0.01 - back), end))
    mid = [(x + y) / 2 for x, y in zip(lo, hi)]
    if axis == 2 and round_:
        return cylinder(mid[0], mid[1], a, b, across[0])
    box = [None, None]
    box[0], box[1] = list(mid), list(mid)
    for i, size in zip([i for i in range(3) if i != axis], across):
        box[0][i], box[1][i] = mid[i] - size / 2, mid[i] + size / 2
    box[0][axis], box[1][axis] = a, b
    return block(*box[0], *box[1])


def _reach(p, way: tuple, col, parts: dict, over: list, fixed: tuple, outer: tuple) -> tuple[bool, dict]:
    """Can the switch p be worked, given the pieces over it? A cap is one
    separate piece, no part of the case: not the lid or the base, and under
    half the case's size seen along the way."""
    if not over:
        return True, {"way_out": "open"}
    axis, sign = way
    flat = [i for i in range(3) if i != axis]

    def area(lo, hi):
        return math.prod(hi[i] - lo[i] for i in flat)

    spans = {n: _bounds(e) for n, e in parts.items()}
    caps = {n for n, s in spans.items() if n not in fixed and area(*s) < 0.5 * area(*outer)}
    if len(over) > 1 or over[0] not in caps:
        return False, {"way_out": "closed", "under": over}
    cap = over[0]
    face = p.z[1 if sign > 0 else 0] if axis == 2 else p.bbox[axis + (2 if sign > 0 else 0)]
    lo, hi = _bounds(col & parts[cap])
    play = max(0.0, sign * ((lo if sign > 0 else hi)[axis] - face))
    on = play <= MAX_PLAY
    info = {"way_out": cap, "play_mm": round(play, 2), "max_play_mm": MAX_PLAY}
    if not on and is_encoder(p):
        # A box script may cut the encoder down to its body, so the shaft can
        # run up the knob's bore. The column then meets the bore's closed end:
        # look at how deep the bore is and how far its mouth is from the body.
        mouth = _bounds(_column(p, axis, sign, outer, (KNOB_RING, KNOB_RING), round_=True) & parts[cap])
        mouth = max(0.0, sign * ((mouth[0] if sign > 0 else mouth[1])[axis] - face))
        on = play - mouth >= MIN_BORE and mouth <= MAX_SHAFT
        info.update(bore_mm=round(play - mouth, 2), shaft_mm=round(mouth, 2), max_shaft_mm=MAX_SHAFT)
    # How far it stands out of the case round it: within 1 mm of the cap's
    # sides, else (a knob in a wide opening) anywhere.
    lo, hi = spans[cap]
    near = [list(outer[0]), list(outer[1])]
    for i in flat:
        near[0][i], near[1][i] = lo[i] - 1.0, hi[i] + 1.0
    near = block(*near[0], *near[1])
    tip = sign * (hi if sign > 0 else lo)[axis]
    case = [e for n, e in parts.items() if n not in caps]
    around = [c for c in (near & e for e in case) if _vol(c) >= EPS] or case
    skin = max((sign * _bounds(c)[1 if sign > 0 else 0][axis] for c in around), default=tip - 1.0)
    return on and tip - skin > 0.05, {**info, "stands_out_mm": round(tip - skin, 2)}


def _vol_area(shape) -> float:
    try:
        return abs(shape.area)
    except Exception:
        return 0.0


def _give_back() -> None:
    """Free the shapes the last checks are done with, and hand their memory back.
    From build123d 0.15 every Solid and Part is in a reference cycle (its
    JointDict points back at it), so it stays until Python's collector runs, and
    that counts objects, not the kernel's megabytes behind them: 170 MB after one
    enclosure. glibc then keeps the pages OCCT frees in small pieces, so trim
    them; where the C library has no malloc_trim (macOS, musl) that is skipped."""
    gc.collect()
    try:
        ctypes.CDLL(None).malloc_trim(0)
    except (AttributeError, OSError, TypeError):
        pass


def check(board: Board, parts: dict, bed=(220.0, 220.0, 250.0), max_recess: float | dict | None = None,
          printed: dict | None = None, lid: str = "lid", base: str = "base",
          printing: dict | None = None, min_gap: float = 0.1, only: set | None = None,
          skip=()) -> dict:
    """parts: name -> build123d Part, assembled. printed: name -> Part as printed (for the bed
    and printability checks). lid, base: which parts lid_covers weighs. printing:
    mech.printable.check's keyword args. min_gap: board_gap's clearance, and parts_gap's. only: run just
    the checks of these names (mech score's planted faults each need one). skip: checks
    not to run, by name or with a trailing * as a prefix ("hole_*": a board held by card
    guides, not its holes), and why: {name: reason}. FIT = {"skip": {...}} in a
    script; a bare list of names works and is reported as having no reason."""
    checks, notes = [], []
    if isinstance(skip, str):
        skip = [skip]
    skips = {k: str(v).strip() if v else "" for k, v in (skip.items() if isinstance(skip, dict) else ((k, "") for k in skip))}
    skipped = {k: set() for k in skips}

    def add(name, ok, **info):
        checks.append({"name": name, "ok": bool(ok), **info})

    def w(name) -> bool:
        hits = [k for k in skips if name == k or (k.endswith("*") and name.startswith(k[:-1]))]
        for k in hits:
            skipped[k].add(name)
        if hits:
            return False
        return only is None or name in only
    enc = list(parts.values())
    whole = enc[0] if len(enc) == 1 else Compound(children=enc)
    outer = whole.bounding_box()
    _FAILED.clear()

    for name, part in parts.items():
        if w(f"solid_{name}"):
            why = _not_solid(part)
            add(f"solid_{name}", not why, **({"why": why} if why else {"solids": len(part.solids())}))

    if w("board_clear"):
        ov = sum(_overlap(board_solid(board, holes=True), e) for e in enc)
        add("board_clear", ov < EPS, overlap_mm3=round(ov, 3))

    if w("board_gap"):
        edge = board_ring(board, min_gap)
        se = _span(edge)
        v = sum(_overlap(edge, e) for e in enc if _boxes_meet(se, _span(e), tol=0.0))
        add("board_gap", v < EPS, min_gap_mm=min_gap, within_mm3=round(v, 3))

    if lid in parts and base in parts and w("lid_covers"):
        g = lid_gap(parts[base], parts[lid])
        add("lid_covers", not g["where"], **g)

    clash = []
    names = list(parts) if w("parts_apart") else []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            v = _overlap(parts[a], parts[b])
            if v >= EPS:
                clash.append({"parts": [a, b], "overlap_mm3": round(v, 3)})
    if w("parts_apart"):
        add("parts_apart", not clash, clashes=clash)

    if len(parts) > 1 and w("parts_gap"):
        tight = _tight(parts, min_gap)
        add("parts_gap", not tight, min_gap_mm=min_gap, tight=tight)

    if w("heights_known"):
        g = _guessed(board, parts)
        add("heights_known", not g, guessed=g)

    if w("edge_parts"):
        out = [{"ref": p.ref, "edge": e, "past_mm": mm} for p, e, mm in past_edge(board)]
        add("edge_parts", not out, no_port=out)

    hits = []
    pc = w("parts_clear")
    boxes = [(p, part_box(p)) for p in board.parts if p.z[1] - p.z[0] > 0 and pc]
    leads = [(p, lead_box(p, board.size)) for p in board.parts if p.under > 0 and pc]
    boxes += [(p, b) for p, b in leads if b is not None]
    # One box against one part at a time, and only where their bounding boxes
    # meet: a Compound of all of them in one boolean took the core board's
    # 290 boxes to 6 GB and 5 minutes (issue #19); this is seconds and MBs.
    spans = [_span(e) for e in enc]
    for p, b in boxes:
        sb = _span(b)
        by, at = {}, None
        for (n, e), se in zip(parts.items(), spans):
            if _boxes_meet(sb, se, tol=0.0) and (v := _overlap(b, e)) >= EPS:
                by[n] = round(v, 3)
                at = at or [round(c, 1) for c in (b & e).center(CenterOf.BOUNDING_BOX)]
        if by:
            hits.append({"ref": p.ref, "overlap_mm3": round(sum(by.values()), 3), "parts": by, "at_mm": at})
    if pc:
        add("parts_clear", not hits, hits=hits)

    added = [p for p in board.parts if p.footprint.startswith(ADDED)] if w("added_parts_clear") else []
    if added:
        own = [(p.ref, _box(p)) for p in board.parts if not p.footprint.startswith(ADDED) and p.z[1] > p.z[0]]
        own += [(p.ref, _lead_span(p)) for p in board.parts if not p.footprint.startswith(ADDED) and p.under > 0]
        clash = sorted({(a.ref, ref) for a in added for ref, b in own if _boxes_meet(_box(a), b)})
        add("added_parts_clear", not clash, added=len(added), clashes=[list(c) for c in clash])

    for port in board.ports:
        if not w(f"port_{port.ref}"):
            continue
        u0, u1, z0, z1 = port.opening()
        lim = max_recess.get(port.ref, max_recess.get("*", port.max_recess())) if isinstance(max_recess, dict) \
            else (max_recess if max_recess is not None else port.max_recess())
        far = 1.0 + max(abs(outer.min.X), abs(outer.max.X), abs(outer.min.Y), abs(outer.max.Y))
        p = port.plane
        far = max(far, abs(p) + 1.0)   # a connector that sticks out past the case
        # The column straight out from the face, 0.05 mm in from each side.
        s = 0.05
        if port.kind in ROUND:   # the plug is round: a cylinder, so a round hole passes
            dia, cu, cz = min(u1 - u0, z1 - z0) - 2 * s, (u0 + u1) / 2, (z0 + z1) / 2
            ax = {"W": (-far, p - s), "E": (p + s, far), "S": (-far, p - s), "N": (p + s, far)}[port.edge]
            if port.edge in "WE":
                col = Pos((ax[0] + ax[1]) / 2, cu, cz) * Rot(0, 90, 0) * Cylinder(dia / 2, ax[1] - ax[0])
            else:
                col = Pos(cu, (ax[0] + ax[1]) / 2, cz) * Rot(90, 0, 0) * Cylinder(dia / 2, ax[1] - ax[0])
            recess = {"W": p - outer.min.X, "E": outer.max.X - p, "S": p - outer.min.Y, "N": outer.max.Y - p}[port.edge]
        elif port.edge == "W":
            col = block(-far, u0 + s, z0 + s, p - s, u1 - s, z1 - s)
            recess = p - outer.min.X
        elif port.edge == "E":
            col = block(p + s, u0 + s, z0 + s, far, u1 - s, z1 - s)
            recess = outer.max.X - p
        elif port.edge == "S":
            col = block(u0 + s, -far, z0 + s, u1 - s, p - s, z1 - s)
            recess = p - outer.min.Y
        else:
            col = block(u0 + s, p + s, z0 + s, u1 - s, far, z1 - s)
            recess = outer.max.Y - p
        v = sum(_overlap(col, e) for e in enc)
        add(f"port_{port.ref}", v < EPS and recess <= lim, edge=port.edge, kind=port.kind,
            blocked_mm3=round(v, 3), recess_mm=round(recess, 2), max_recess_mm=lim)

    limits = _bounds(whole)
    top = []
    for ref in board.top_access:
        p = board.part(ref)
        reach = is_switch(p)
        plug = not reach and plugs_from_above(p)
        name = f"reach_{ref}" if reach else f"plug_{ref}"
        judge = (reach or plug) and w(name)
        if not judge and only is not None:
            continue
        way = _way(board, p)
        # What's in front of it: above a top part, below a bottom one (seen
        # through the floor); 1 mm on, even for a part that stands out of the case.
        col = _column(p, *way, limits, round_=True)
        over = [n for n, e in parts.items() if _overlap(col, e) >= EPS]
        if only is None:
            top.append({"ref": ref, "open_above": not over, "under": over})
        if judge and reach:
            ok, info = _reach(p, way, col, parts, over, (lid, base), limits)
            add(name, ok, **info)
        elif judge:
            px, py, down, kind = top_plug(p)
            col = _column(p, *way, limits, (px - 0.1, py - 0.1), down, kind in ROUND)
            hit = {n: round(v, 3) for n, e in parts.items() if (v := _overlap(col, e)) >= EPS}
            add(name, not hit, kind=kind or "unknown", plug_known=kind is not None,
                plug_mm=[round(px, 2), round(py, 2)], blocked_by=hit)
            if kind is None:
                notes.append(f"{name}: no plug size known for {p.footprint}; checked a column the connector's own size, "
                             f"{px:.1f} x {py:.1f} mm. Check the real plug fits through the lid.")

    for h in board.holes:
        if w(f"hole_{h.ref}"):
            r0, r1 = h.drill / 2 + 0.2, max(h.pad / 2, h.drill / 2 + 1.0)
            ring = cylinder(h.x, h.y, -0.3, 0.0, 2 * r1) - cylinder(h.x, h.y, -0.4, 0.1, 2 * r0)
            want = math.pi * (r1 * r1 - r0 * r0) * 0.3
            got = sum(_overlap(ring, e) for e in enc)
            add(f"hole_{h.ref}", got >= 0.8 * want, supported=round(got / want, 2) if want else 0)
        if not w(f"screw_{h.ref}"):
            continue
        d = min(1.0, 0.5 * h.drill)
        axis = sum(_overlap(cylinder(h.x, h.y, -2.0, -0.1, d), e) for e in enc)
        peg = sum(_overlap(cylinder(h.x, h.y, 0.1, board.thickness - 0.1, d), e) for e in enc)
        add(f"screw_{h.ref}", axis < EPS or peg >= EPS, axis_blocked_mm3=round(axis, 3), peg=peg >= EPS)

    for name, piece in (("goes_in", base), ("lid_goes_on", lid)):
        if piece not in parts or not w(name):
            continue
        _give_back()
        r = way_in(board, parts[piece], flip=name == "lid_goes_on")
        if r["way"] == "clash":     # parts_clear, board_clear and board_gap say where
            continue
        apart = sorted(p.ref for p in board.parts if p.footprint.startswith(ADDED)) if name == "goes_in" else []
        add(name, r["way"] is not None, **r, **({"not_moved": apart} if apart else {}))
        if r["way"] == "corner":
            notes.append(f"{name}: {', '.join(r['blocked'])} stand in walls on two sides that meet. Each side alone tilts in; "
                         "both at once was not worked out. Try it before you print: one corner first, or an open slot up to the rim.")
        elif r["way"] is None:
            notes.append(f"{name}: no way was found to get the board past the plastic over {', '.join(r['blocked'])}. Open the wall "
                         "up to the rim there, or split the case at that height. If that plastic bends out of the way (a clip), "
                         f"skip {name} and give that as the reason.")

    # hole_ is what says the board is held; with none run (a board with no
    # holes, or holes that hold nothing), something else has to say it.
    if not any(c["name"].startswith("hole_") for c in checks) and w("board_rests"):
        ok, info = _rests(board, enc)
        add("board_rests", ok, **info)

    for name, part in (printed or parts).items():
        if not w(f"bed_{name}"):
            continue
        bb = part.bounding_box()
        size = sorted([bb.size.X, bb.size.Y])
        fits = size[0] <= min(bed[:2]) and size[1] <= max(bed[:2]) and bb.size.Z <= bed[2]
        add(f"bed_{name}", fits, size_mm=[round(bb.size.X, 1), round(bb.size.Y, 1), round(bb.size.Z, 1)],
            bed_mm=list(bed))

    keepouts = getattr(board, "keepouts", None) or []
    reach = 2.0 + math.dist((outer.min.X, outer.min.Y, outer.min.Z), (outer.max.X, outer.max.Y, outer.max.Z))
    for k in keepouts:
        if not w(f"keepout_{k.name}"):
            continue
        vol = keepout_solid(k, reach)
        sk = _span(vol)
        hit = {}
        for n, e in parts.items():
            if n in k.through or not _boxes_meet(sk, _span(e), tol=0.0):
                continue
            v = _overlap(vol, e)
            if v >= EPS:
                hit[n] = round(v, 3)
        add(f"keepout_{k.name}", not hit, kind=k.kind, blocked_by=hit, through=list(k.through),
            **({"half_angle": k.half_angle} if k.kind == "cone" else {}))

    if printed:
        from . import printable
        for name, part in printed.items():
            if only is not None and not {f"{k}_{name}" for k in ("overhang", "bridge", "wall")} & only:
                continue
            if _not_solid(part):    # solid_<name> fails it; a surface has no inside to print
                continue
            _give_back()
            for kind, r in printable.check(part, **(printing or {})).items():
                if only is None and not w(f"{kind}_{name}"):
                    continue
                add(f"{kind}_{name}", r.pop("ok"), **r)

    if _FAILED:
        add("measured", False, failed=len(_FAILED), why=sorted(set(_FAILED))[:5])

    mats = {}
    for name, part in parts.items():
        v = _vol(part) / 1000.0
        mats[name] = {"volume_cm3": round(v, 1), "solid_petg_g": round(v * PETG, 1)}
    _give_back()
    return {"ok": all(c["ok"] for c in checks), "checks": checks, "top_access": top,
            "skipped": [{"name": k, "reason": skips[k] or "no reason given", "checks": sorted(v)} for k, v in skipped.items()],
            "notes": notes, "material": mats}


def summary(report: dict) -> str:
    lines = []
    for c in report["checks"]:
        info = ", ".join(f"{k}={v}" for k, v in c.items() if k not in ("name", "ok"))
        lines.append(f"{'ok  ' if c['ok'] else 'FAIL'} {c['name']}: {info}")
    for t in report.get("top_access", []):
        lines.append(f"     top {t['ref']}: " + ('open above' if t['open_above'] else 'under ' + ', '.join(t['under'])))
    lines += [f"skip {_skip_line(s)}" for s in report.get("skipped", [])]
    lines += [f"note {n}" for n in report.get("notes", [])]
    for n, m in report.get("material", {}).items():
        lines.append(f"     {n}: {m['volume_cm3']} cm3, {m['solid_petg_g']} g PETG if solid")
    passed = sum(c["ok"] for c in report["checks"])
    lines.append(f"fit: {passed}/{len(report['checks'])} checks pass{_left_out(report)}")
    return "\n".join(lines)


def _left_out(report: dict) -> str:
    """", 3 skipped": what the total leaves out, or nothing."""
    n = sum(len(s["checks"]) for s in report.get("skipped", []))
    return f", {n} skipped (not checked)" if n else ""


def _skip_line(s: dict) -> str:
    n = s["checks"]
    return f"{s['name']}: {s['reason']}" + ("" if n == [s["name"]] else f" ({', '.join(n)})" if n else " (no such check ran)")


def _cell(v) -> str:
    return (json.dumps(v) if isinstance(v, (list, dict)) else str(v)).replace("|", "\\|")


def markdown(report: dict, title: str = "") -> str:
    """The report as fit.md: a table with one row per check, its second cell
    pass or fail (what a project's own tests can read), then the parts
    reached from above and the material."""
    passed = sum(c["ok"] for c in report["checks"])
    lines = [f"# Fit{': ' + title if title else ''}", "",
             f"{passed}/{len(report['checks'])} checks pass" + ("" if report["ok"] else ", some fail") + _left_out(report) + ".", "",
             "| check | result | measured |", "|---|---|---|"]
    for c in report["checks"]:
        info = ", ".join(f"{k}={_cell(v)}" for k, v in c.items() if k not in ("name", "ok"))
        lines.append(f"| {c['name']} | {'pass' if c['ok'] else 'fail'} | {info} |")
    if report.get("top_access"):
        lines += ["", "## Reached from above", ""]
        for t in report["top_access"]:
            lines.append(f"- {t['ref']}: " + ("open above" if t["open_above"] else "under " + ", ".join(t["under"])))
    if report.get("skipped"):
        lines += ["", "## Not checked", ""] + [f"- {_skip_line(s)}" for s in report["skipped"]]
    if report.get("notes"):
        lines += ["", "## Look at these", ""] + [f"- {n}" for n in report["notes"]]
    if report.get("bought"):
        lines += ["", "## Bought", ""]
        lines += [f"- {n}" + (f": {w}" if w else "") for n, w in report["bought"].items()]
    if report.get("material"):
        lines += ["", "## Material", ""]
        for n, m in report["material"].items():
            if n in report.get("bought", {}):
                continue
            lines.append(f"- {n}: {m['volume_cm3']} cm3, {m['solid_petg_g']} g PETG if solid")
    return "\n".join(lines) + "\n"
