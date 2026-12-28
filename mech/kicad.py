"""Pull what an enclosure needs out of a KiCad board file.

    board = read_board("boards/lite/kicad/lite-main.kicad_pcb")
    board.to_json()

What it reads, all from the .kicad_pcb itself (no KiCad needed; files from
KiCad 4 and 5, with their `module`s and centre-and-angle arcs, too):

- outline: the Edge.Cuts loops; the largest is the board, the rest cutouts.
- holes: mounting holes (MountingHole footprints, or an H/MH reference with
  a plated or bare hole of 2 mm or more), with drill and pad size.
- parts: every footprint's courtyard box on the board, its side, and its
  height: from its 3D model (STEP through nanocct when the venv has it, VRML
  read directly), else an H<n> in its footprint or model name, else a table
  of common packages, else a guess (height_from says which). A heights file
  (read_heights) overrides any of them: models are often of another part.
- ports: connectors that sit at the board's edge (within edge_tol of the
  outline's box, or overhanging it), each with the edge it faces and the
  rectangle of its face on that edge. A connector that mates from above
  (mates_from_above: a pin header, socket or IDC header not named
  horizontal or right-angle, or any connector named Vertical) is no port
  wherever it sits: it goes to top_access, with a warning when it is at an
  edge.
- top_access: parts a person reaches or sees through the lid (switches,
  LEDs, IR receivers, displays, encoders, connectors that mate from above);
  the enclosure decides which get a hole, light pipe, window or slot.

The frame: millimetres, X right and Y up (KiCad's Y is flipped), origin at
the outline box's lower-left corner, z = 0 the board's bottom face. Top-side
parts span z from the board's thickness up; bottom-side parts go below 0.
`kicad_origin` maps back: kicad_x = x + ox, kicad_y = oy - y.
"""
from __future__ import annotations

import json
import math
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import sexpr
from .sexpr import find, find_all, head, value

EDGE_TOL = 2.0  # mm: a connector this close to the outline's box faces that edge

_CONN_REF = re.compile(r"^(J|P|CN|X|USB|XS|XP)\d", re.I)
_CONN_FP = re.compile(r"conn|usb|jack|rca|header|terminal|barrel|hdmi|rj[-_]?(?:45|11|12|lb)|dc[-_]?jack|socket|banana|xlr|audio"
                      r"|(?:micro|mini|\b)[-_]?sd[-_]?(?:card|slot)|(?:^|[-_])(?:tfc?|sd)[-_]?card", re.I)
# The library says it too: Olimex keeps an RJ45 as OLIMEX_Connectors-FP:RJLBC-060TC1, LAN_CON1.
_CONN_LIB = re.compile(r"connector", re.I)
# Parts that stand out past the board and stay inside the case: a radio module's antenna end.
_ANTENNA_FP = re.compile(r"antenna|(?:^|[-_:])ant(?:[-_]|\d|$)|rf[-_]?module|esp32|esp8266|esp-?\d\d|wroom|wrover|nrf5|rfm\d|wifi|bluetooth|(?:^|[-_:])ble", re.I)
_TOP_REF = re.compile(r"^(SW|S|BTN|LED|DS|ENC|RV|DISP|LCD|IR)\d", re.I)
_TOP_FP = re.compile(r"\bsw[-_]|switch|button|tact|led|encoder|irm|ir[-_]?recv|display|oled|lcd|pot", re.I)
# Connectors whose plug comes down from above, not in through a wall: pin
# headers and sockets unless named sideways, and anything named upright
# (KiCad's _Vertical, EasyEDA's -V-).
_PIN_FP = re.compile(r"pin[-_]?header|pin[-_]?socket|pin[-_]?strip|\bhdr|header|\bidc", re.I)
_UPRIGHT_FP = re.compile(r"vertical|top[-_]?entry|(?:^|[-_])V(?=[-_]|$)", re.I)
_SIDEWAYS_FP = re.compile(r"horizontal|right[-_ ]?angle|angled|(?:^|[-_])(?:RA|H|R)(?=[-_]|$)", re.I)
# Switches a finger works: of the top_access parts, the ones the fit check
# holds to a way out (fit's reach_<ref>). Not a lamp or a display that
# answers to "sw" by its reference or name.
_SWITCH_REF = re.compile(r"^(SW|S|BTN|ENC)\d", re.I)
_SWITCH_FP = re.compile(r"\bsw[-_]|switch|button|(?<!con)tact|encoder", re.I)
_JUMPER_REF = re.compile(r"^(JP|SJ)\d", re.I)
_ENCODER_FP = re.compile(r"encoder|(?<![a-z0-9])ec1[12]", re.I)
_NOT_SWITCH_FP = re.compile(r"^led|irm|ir[-_]?recv|display|oled|lcd", re.I)
_SIDE_SWITCH_FP = re.compile(r"horizontal|right[-_ ]?angle|angled|side[-_ ]?(?:push|press|actuat)", re.I)
HANDLE_OUT = 0.5  # a switch this far past the board (mm) is worked through that edge
_HOLE_FP = re.compile(r"mounting[-_ ]?hole", re.I)
_HOLE_REF = re.compile(r"^(H|MH)\d", re.I)
_H_HINT = re.compile(r"(?:^|[-_])H(\d+(?:\.\d+)?)(?=[-_.]|$)")

# Heights in mm by footprint name, when no model or H<n> says.
_HEIGHTS = [
    # Copper and ink, nothing standing on the board.
    (re.compile(r"^TestPoint_(?:Pad|THTPad|Plated)|^Fiducial|^SolderJumper|^NetTie|^Tag-Connect", re.I), 0.0),
    # A USB-C receptacle lying on the board: the shell is 3.16 by the USB-IF's drawing, 3.26 seated (HRO TYPE-C-31-M-12).
    (re.compile(r"^(?!.*(?:vertical|plug|upright)).*(?:usb[-_]?c(?![a-z])|usb[-_]?type[-_]?c|type-c-31)", re.I), 3.3),
    (re.compile(r"0201|0402"), 0.5),
    (re.compile(r"0603|1608Metric"), 0.9),
    (re.compile(r"0805|2012Metric"), 1.3),
    (re.compile(r"1206|3216Metric|1210|3225Metric"), 1.7),
    (re.compile(r"SOT-?23|SOT-?323|SC-?70|TSOT"), 1.2),
    (re.compile(r"QFN|DFN|SON"), 1.0),
    (re.compile(r"SOIC|SOP|SSOP|TSSOP|MSOP"), 1.8),
    (re.compile(r"LQFP|TQFP|QFP"), 1.7),
    (re.compile(r"SMA|SMB|SMC|SOD"), 2.4),
    (re.compile(r"ESP32-WROVER|WROVER"), 3.3),
    (re.compile(r"ESP32-WROOM|WROOM"), 3.2),
]
_GUESS = 5.0

# What mates with a port from outside: (width, height) of the plug's body
# that must pass the wall, and how far behind the outside the port's face
# may sit for the plug to still seat (mm).
PLUGS = {
    "usb-c": (12.4, 6.6, 3.0),  # USB-IF's largest overmold, 12.35 x 6.5
    "usb-micro": (10.6, 7.0, 2.0),
    "usb-a": (16.0, 8.5, 2.0),
    "terminal": (0.0, 0.0, 6.0),  # wires go in at the face; screws from above
    "sma": (9.5, 9.5, 2.0),  # the plug's 5/16" coupling nut, 9.2 across corners, on the jack's thread
    "bnc": (14.6, 14.6, 3.0),  # the plug's bayonet sleeve, about 14.5 across, over the jack's pins
    "generic": (0.0, 0.0, 3.0),
}
# Kinds whose plug is round: a round opening (mech.box, mech.bought) and a
# round column in the fit check, the plug's (width) across.
ROUND = {"sma", "bnc"}
_KINDS = [
    (re.compile(r"(?:^|[-_:])SMA(?:[-_]|$)|sma[-_]?(?:edge|jack|female|plug)|rp[-_]?sma", re.I), "sma"),
    (re.compile(r"(?:^|[-_:])BNC(?:[-_]|$)", re.I), "bnc"),
    (re.compile(r"usb[-_]?c(?![a-z])|type[-_]?c|usb4105|usb-3\.1-smd_16p", re.I), "usb-c"),
    (re.compile(r"micro[-_]?usb|usb[-_]?micro", re.I), "usb-micro"),
    (re.compile(r"usb[-_]?a(?![a-z])", re.I), "usb-a"),
    (re.compile(r"terminal|screw|DB128|KF128|KF301|DG301|phoenix|5\.08|3\.81", re.I), "terminal"),
]
ADDED = "enclosure:"  # footprint prefix of a part a script added (Board.add_box), not a footprint
THT_LEAD = 2.5  # mm a through-hole lead sticks out when its model doesn't say


@dataclass
class Hole:
    ref: str
    x: float
    y: float
    drill: float
    pad: float
    plated: bool


@dataclass
class Part:
    ref: str
    value: str
    footprint: str
    side: str  # top | bottom
    x: float
    y: float
    rot: float
    bbox: list[float]  # x0, y0, x1, y1 on the board
    z: list[float]  # z0, z1
    height_from: str  # model | name | table | guess
    tht: bool
    model: str | None = None
    under: float = 0.0  # mm its leads stick out past the board's other face


@dataclass
class Port:
    ref: str
    edge: str  # W E S N: the side of the outline's box it faces
    face: list[float]  # u0, u1 along the edge (y for W/E, x for S/N), z0, z1
    plane: float  # x (W/E) or y (S/N) of the connector's outer face
    overhang: float  # mm the part sticks out past the outline's box (negative: set back)
    side: str
    kind: str = "generic"  # a key of PLUGS: what mates with it from outside

    def opening(self) -> list[float]:
        """u0, u1, z0, z1 the mating plug needs: the face, grown to the
        plug's size about the face's centre."""
        u0, u1, z0, z1 = self.face
        pw, ph, _ = PLUGS.get(self.kind, PLUGS["generic"])
        cu, cz = (u0 + u1) / 2, (z0 + z1) / 2
        w, h = max(u1 - u0, pw), max(z1 - z0, ph)
        return [cu - w / 2, cu + w / 2, cz - h / 2, cz + h / 2]

    def max_recess(self) -> float:
        return PLUGS.get(self.kind, PLUGS["generic"])[2]


@dataclass
class Keepout:
    """A volume the enclosure must leave empty: a sensor's field of view (a
    cone from apex along axis, half_angle degrees off it, r0 wide at the
    apex, length long; None runs it out past the enclosure) or a box
    (box = [x0, y0, z0, x1, y1, z1]). through: the enclosure parts allowed
    in it (a window or lens printed clear, a radome). The fit check's
    keepout_<name> says whether anything else is."""
    name: str
    kind: str = "cone"  # cone | box
    apex: list = field(default_factory=lambda: [0.0, 0.0, 0.0])
    axis: list = field(default_factory=lambda: [0.0, 0.0, 1.0])
    half_angle: float = 30.0
    r0: float = 0.0
    length: float | None = None
    box: list | None = None
    through: list = field(default_factory=list)
    note: str = ""


AXES = {"+z": [0, 0, 1], "-z": [0, 0, -1], "+x": [1, 0, 0], "-x": [-1, 0, 0], "+y": [0, 1, 0], "-y": [0, -1, 0],
        "N": [0, 1, 0], "S": [0, -1, 0], "E": [1, 0, 0], "W": [-1, 0, 0], "up": [0, 0, 1], "down": [0, 0, -1]}


@dataclass
class Board:
    source: str
    thickness: float
    outline: list[list[float]]
    cutouts: list[list[list[float]]]
    size: list[float]
    kicad_origin: list[float]
    holes: list[Hole] = field(default_factory=list)
    parts: list[Part] = field(default_factory=list)
    ports: list[Port] = field(default_factory=list)
    top_access: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    keepouts: list[Keepout] = field(default_factory=list)

    def part(self, ref: str) -> Part:
        for p in self.parts:
            if p.ref == ref:
                return p
        raise KeyError(ref)

    def add_box(self, ref: str, x0: float, y0: float, z0: float, x1: float, y1: float, z1: float,
                what: str = "") -> Part:
        """Something that isn't a footprint on this board but must fit in the
        box (a heatsink, a binding post's nut, a second board), as a part the
        fit check knows: parts_clear checks it against the enclosure, and
        added_parts_clear against the board's own parts."""
        p = Part(ref, what, ADDED + what, "top", (x0 + x1) / 2, (y0 + y1) / 2, 0.0,
                 [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)], [min(z0, z1), max(z0, z1)], "added", False)
        self.parts.append(p)
        return p

    def set_height(self, ref: str, above: float, below: float | None = None) -> Part:
        """The part's real height over its side of the board (a datasheet's
        seated height), for a board read back from a board.json: as a
        heights file does for a .kicad_pcb. Its port's face moves with it.
        below: how far its leads stick out past the other face."""
        p = self.part(ref)
        p.z = [-above, 0.0] if p.side == "bottom" else [self.thickness, round(self.thickness + above, 3)]
        p.height_from = "override"
        if below is not None:
            p.under = below
        for q in self.ports:
            if q.ref == ref:
                q.face[2:] = p.z
        return p

    def add_port(self, ref: str, edge: str | None = None, kind: str | None = None) -> Port:
        """Make part `ref` a port: something is plugged into it through the
        wall at `edge` (W E S N; the one it is nearest to unless given), so
        cut_ports opens the wall and port_<ref> checks it. kind: a key of
        PLUGS, else what its name says."""
        p = self.part(ref)
        b = p.bbox
        gaps = edge_gaps(p, self.size)
        edge = edge or min(gaps, key=gaps.get)
        name = p.footprint.split(":", 1)[-1]
        kind = kind or next((k for rx, k in _KINDS if rx.search(name) or rx.search(p.value)), "generic")
        u = (b[1], b[3]) if edge in "WE" else (b[0], b[2])
        q = Port(ref, edge, [*u, *p.z], {"W": b[0], "E": b[2], "S": b[1], "N": b[3]}[edge], round(-gaps[edge], 3), p.side, kind)
        self.ports = [o for o in self.ports if o.ref != ref] + [q]
        return q

    def add_cone(self, name: str, ref: str | None = None, half_angle: float = 30.0, axis="+z",
                 apex: tuple | None = None, r0: float | None = None, length: float | None = None,
                 through=(), note: str = "") -> Keepout:
        """A field-of-view cone the enclosure must leave open (a radar, IR
        or light sensor, a camera, a PIR's lens). From part `ref`: the apex
        at the middle of its face that axis points out of (top: +z; a side
        looker: "N", "+x", ...), r0 half its smaller courtyard side unless
        given. Or give apex = (x, y, z) in the board's frame. axis: a name
        (+z, -z, +x, ..., N/S/E/W) or a vector. through: parts allowed in
        it (a clear window). The fit check's keepout_<name> judges it."""
        a = list(AXES[axis]) if isinstance(axis, str) else [float(v) for v in axis]
        if apex is None:
            if ref is None:
                raise ValueError("add_cone: give ref or apex")
            p = self.part(ref)
            x0, y0, x1, y1 = p.bbox
            c = [(x0 + x1) / 2, (y0 + y1) / 2, (p.z[0] + p.z[1]) / 2]
            half = [(x1 - x0) / 2, (y1 - y0) / 2, (p.z[1] - p.z[0]) / 2]
            n = math.sqrt(sum(v * v for v in a)) or 1.0
            # the face the axis leaves through: the box's support point along it
            t = min(half[i] / abs(a[i] / n) for i in range(3) if abs(a[i]) > 1e-9)
            apex = [c[i] + a[i] / n * t for i in range(3)]
            if r0 is None:   # half the smaller side of the face it looks out of
                dims = [x1 - x0, y1 - y0, p.z[1] - p.z[0]]
                main = max(range(3), key=lambda i: abs(a[i]))
                r0 = min(d for i, d in enumerate(dims) if i != main) / 2
        k = Keepout(name, "cone", [round(float(v), 4) for v in apex], a, float(half_angle), float(r0 or 0.0),
                    length, None, list(through), note or (f"{ref}'s field of view" if ref else ""))
        self.keepouts.append(k)
        return k

    def add_keepout_box(self, name: str, x0: float, y0: float, z0: float, x1: float, y1: float, z1: float,
                        through=(), note: str = "") -> Keepout:
        """A box the enclosure must leave empty (a beam's path, a heat
        plume, where a finger reaches), corner to corner in the board's frame."""
        k = Keepout(name, "box", box=[min(x0, x1), min(y0, y1), min(z0, z1), max(x0, x1), max(y0, y1), max(z0, z1)],
                    through=list(through), note=note)
        self.keepouts.append(k)
        return k

    def port(self, ref: str) -> Port:
        for p in self.ports:
            if p.ref == ref:
                return p
        raise KeyError(ref)

    def top_height(self) -> float:
        return max([p.z[1] for p in self.parts if p.side == "top"] + [self.thickness])

    def bottom_depth(self) -> float:
        """How far below z=0 the lowest bottom part or top part's lead goes, >= 0."""
        return max([-p.z[0] for p in self.parts if p.side == "bottom"]
                   + [p.under for p in self.parts if p.side == "top"] + [0.0])

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=1)

    @classmethod
    def from_dict(cls, d: dict) -> "Board":
        d = dict(d)
        d["holes"] = [Hole(**h) for h in d.get("holes", [])]
        d["parts"] = [Part(**p) for p in d.get("parts", [])]
        d["ports"] = [Port(**p) for p in d.get("ports", [])]
        d["keepouts"] = [Keepout(**k) for k in d.get("keepouts", [])]
        return cls(**d)


def load(path: str | os.PathLike) -> Board:
    """A board from a .kicad_pcb (read now) or a board.json (read back). A
    height that was a guess when the json was written, and that its name says
    by now, is that one: a pinned board gains what the table has learnt."""
    p = Path(path)
    if p.suffix == ".json":
        board = Board.from_dict(json.loads(p.read_text(encoding="utf-8")))
        for q in board.parts:
            h, how = _table_height(q.footprint.split(":", 1)[-1])
            if q.height_from == "guess" and how != "guess":
                board.set_height(q.ref, h).height_from = how
                board.warnings = [w for w in board.warnings if not w.startswith(f"{q.ref} (") or "guessed" not in w]
        return board
    return read_board(p)


# --- geometry ---------------------------------------------------------------

def _rot(x: float, y: float, deg: float) -> tuple[float, float]:
    """KiCad's RotatePoint in its Y-down frame: positive degrees turn CCW on screen."""
    if not deg:
        return x, y
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return x * c + y * s, -x * s + y * c


def _full_circle(start, mid, end, tol=1e-5) -> tuple[float, float, float] | None:
    """(x, y, radius) of an arc that turns all the way round: its ends meet
    and its middle is straight across. None for any other arc."""
    if start is None or mid is None or end is None:
        return None
    across = math.dist(start, mid)
    if math.dist(start, end) > tol or across <= 10 * tol:
        return None
    return (start[0] + mid[0]) / 2, (start[1] + mid[1]) / 2, across / 2


def _arc_points(start, mid, end, step_deg=10.0) -> list[tuple[float, float]]:
    if (full := _full_circle(start, mid, end)):
        pts = _circle_points(*full)
        return pts + pts[:1]
    (x1, y1), (x2, y2), (x3, y3) = start, mid, end
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-12:
        return [start, end]
    ux = ((x1**2 + y1**2) * (y2 - y3) + (x2**2 + y2**2) * (y3 - y1) + (x3**2 + y3**2) * (y1 - y2)) / d
    uy = ((x1**2 + y1**2) * (x3 - x2) + (x2**2 + y2**2) * (x1 - x3) + (x3**2 + y3**2) * (x2 - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    a1 = math.atan2(y1 - uy, x1 - ux)
    a2 = math.atan2(y2 - uy, x2 - ux)
    a3 = math.atan2(y3 - uy, x3 - ux)

    def ccw(a, b):  # sweep from a to b counter-clockwise, in [0, 2pi)
        return (b - a) % (2 * math.pi)
    sweep = ccw(a1, a3)
    if ccw(a1, a2) > sweep:  # mid isn't on the CCW path: go the other way
        sweep -= 2 * math.pi
    n = max(2, int(abs(math.degrees(sweep)) / step_deg) + 1)
    return [(ux + r * math.cos(a1 + sweep * i / n), uy + r * math.sin(a1 + sweep * i / n)) for i in range(n + 1)]


def _arc_from_angle(centre, start, deg) -> tuple[tuple, tuple, tuple]:
    """(start, mid, end) of an arc given as KiCad 4 and 5 store it: its
    centre, one end, and the degrees it turns (clockwise on screen, Y down);
    360 is a whole circle, and nothing turns further."""
    deg = max(-360.0, min(360.0, deg))
    dx, dy = start[0] - centre[0], start[1] - centre[1]

    def at(a):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        return centre[0] + dx * c - dy * s, centre[1] + dx * s + dy * c
    return tuple(start), at(deg / 2), at(deg)


def _arc_ends(g) -> tuple[tuple, tuple, tuple]:
    """(start, mid, end) of a gr_arc or fp_arc, whichever way its file stores
    it. Up to KiCad 5 `start` is the centre, `end` the arc's start, and there
    is an `angle` in place of a `mid`."""
    if find(g, "mid") is None and find(g, "angle") is not None:
        return _arc_from_angle(_xy(g, "start"), _xy(g, "end"), value(g, "angle"))
    return _xy(g, "start"), _xy(g, "mid"), _xy(g, "end")


def _circle_points(cx, cy, r, n=48):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def _area(poly) -> float:
    return 0.5 * sum(poly[i - 1][0] * poly[i][1] - poly[i][0] * poly[i - 1][1] for i in range(len(poly)))


def _xy(node, name):
    c = find(node, name)
    return (c[1], c[2]) if c is not None else None


def _curve_points(pts, n=24):
    """Points along a cubic Bezier (gr_curve): its two ends and two handles."""
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = pts
    out = []
    for i in range(n + 1):
        t = i / n
        a, b, c, d = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
        out.append((a * x0 + b * x1 + c * x2 + d * x3, a * y0 + b * y1 + c * y2 + d * y3))
    out[0], out[-1] = tuple(pts[0]), tuple(pts[3])
    return out


def _edge_segments(root) -> tuple[list[list[tuple]], list[list[tuple]]]:
    """Edge.Cuts as open chains (lines, arcs, curves) and closed loops
    (circles, rects, polys): the board's own, and those a footprint draws (a
    connector's cut-out, a card-edge outline), turned and placed as it is."""
    chains, loops = [], []

    def read(node, kind, put):
        for g in node[1:]:
            h = head(g)
            if not (isinstance(h, str) and h.startswith(kind)) or value(g, "layer") != "Edge.Cuts":
                continue
            h = h[len(kind):]
            if h == "line":
                chains.append(put([_xy(g, "start"), _xy(g, "end")]))
            elif h == "arc":
                chains.append(put(_arc_points(*_arc_ends(g))))
            elif h == "curve":
                pts = [(p[1], p[2]) for p in find_all(find(g, "pts"), "xy")]
                chains.append(put(_curve_points(pts) if len(pts) == 4 else pts))
            elif h == "circle":
                c, e = _xy(g, "center"), _xy(g, "end")
                loops.append(put(_circle_points(c[0], c[1], math.hypot(e[0] - c[0], e[1] - c[1]))))
            elif h == "rect":
                (x0, y0), (x1, y1) = _xy(g, "start"), _xy(g, "end")
                loops.append(put([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]))
            elif h == "poly":
                loops.append(put([(p[1], p[2]) for p in find_all(find(g, "pts"), "xy")]))

    read(root, "gr_", lambda pts: pts)
    for fp in root[1:]:
        at = find(fp, "at") if head(fp) in ("footprint", "module") else None
        if at is not None:
            turn = at[3] if len(at) > 3 and isinstance(at[3], float) else 0.0

            def put(pts, x=at[1], y=at[2], turn=turn):
                return [(x + dx, y + dy) for dx, dy in (_rot(px, py, turn) for px, py in pts)]
            read(fp, "fp_", put)
    return chains, loops


def _join(chains, tol=0.02) -> tuple[list[list[tuple]], int]:
    """Chains joined end to end into closed loops; also how many stayed open."""
    # A chain that is closed as drawn is a loop already: a line that ends on
    # it must not take it in.
    loops = [list(c[:-1]) for c in chains if len(c) > 3 and c[0] == c[-1]]
    left = [list(c) for c in chains if not (len(c) > 3 and c[0] == c[-1])]
    open_ = 0

    def near(a, b):
        return abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol
    while left:
        cur = left.pop(0)
        grown = True
        while grown and not near(cur[0], cur[-1]):
            grown = False
            for i, c in enumerate(left):
                if near(cur[-1], c[0]):
                    cur += c[1:]
                elif near(cur[-1], c[-1]):
                    cur += c[::-1][1:]
                elif near(cur[0], c[-1]):
                    cur = c[:-1] + cur
                elif near(cur[0], c[0]):
                    cur = c[::-1][:-1] + cur
                else:
                    continue
                left.pop(i)
                grown = True
                break
        if near(cur[0], cur[-1]) and len(cur) > 3:
            loops.append(cur[:-1])
        else:
            open_ += 1
    return loops, open_


# --- 3D models --------------------------------------------------------------

_model_cache: dict[str, tuple | None] = {}


def _resolve_model(path: str, pcb_dir: Path) -> Path | None:
    def sub(m):
        name = m.group(1) or m.group(2)
        if name == "KIPRJMOD":
            return str(pcb_dir)
        v = os.environ.get(name)
        if v:
            return v
        if re.match(r"KICAD\d*_3DMODEL_DIR|KISYS3DMOD$", name):   # KISYS3DMOD: KiCad 5 and older
            d = kicad_3dmodels()
            if d:
                return str(d)
        return m.group(0)
    p = Path(re.sub(r"\$\{(\w+)\}|\$\((\w+)\)", sub, path))
    if not p.is_absolute():
        p = pcb_dir / p
    # The file the footprint names first: its offset and rotation are for
    # that model (easyeda2kicad's STEP twins sit in another frame). Then the
    # other format, as KiCad swaps a missing .wrl for a .step and back.
    cands = [p, p.with_suffix(".wrl"), p.with_suffix(".step"), p.with_suffix(".stp")]
    for c in cands:
        if c.is_file():
            return c
    return None


def kicad_3dmodels() -> Path | None:
    """KiCad's stock 3D model folder: $MECH_KICAD_3DMODELS, else the newest KiCad in the Hive's tools."""
    env = os.environ.get("MECH_KICAD_3DMODELS")
    if env and Path(env).is_dir():
        return Path(env)
    tools = Path(os.environ.get("HIVE_TOOLS", "/hive/tools"))
    for d in sorted(tools.glob("kicad-*"), reverse=True):
        m = d / "share" / "kicad" / "3dmodels"
        if m.is_dir():
            return m
    return None


def model_bbox(path: Path) -> tuple | None:
    """(xmin, ymin, zmin, xmax, ymax, zmax) of a model in mm, in its own frame."""
    key = str(path)
    if key in _model_cache:
        return _model_cache[key]
    bb = None
    try:
        if path.suffix.lower() in (".step", ".stp"):
            bb = _step_bbox(path)
        elif path.suffix.lower() == ".wrl":
            bb = _wrl_bbox(path)
    except Exception:  # a model we can't read falls back to the name or table
        bb = None
    _model_cache[key] = bb
    return bb


def _step_bbox(path: Path):
    try:
        from nanocct.Bnd import Bnd_Box
        from nanocct.BRepBndLib import BRepBndLib
        from nanocct.STEPControl import STEPControl_Reader
        from nanocct.IFSelect import IFSelect_RetDone
    except ImportError:
        return None
    r = STEPControl_Reader()
    if r.ReadFile(str(path)) != IFSelect_RetDone:
        return None
    r.TransferRoots()
    shape = r.OneShape()
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, False)
    if box.IsVoid():
        return None
    lo, hi = box.CornerMin(), box.CornerMax()
    return (lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z())


_WRL_POINTS = re.compile(r"point\s*\[([^\]]*)\]", re.S)


def _wrl_bbox(path: Path):
    """VRML models are in KiCad's 0.1-inch units: 1 unit = 2.54 mm."""
    text = path.read_text(encoding="utf-8", errors="replace")
    lo = [math.inf] * 3
    hi = [-math.inf] * 3
    for block in _WRL_POINTS.findall(text):
        nums = [float(v) for v in re.split(r"[\s,]+", block.strip()) if v]
        for i in range(0, len(nums) - 2, 3):
            for k in range(3):
                v = nums[i + k]
                lo[k] = min(lo[k], v)
                hi[k] = max(hi[k], v)
    if lo[0] == math.inf:
        return None
    return tuple(v * 2.54 for v in lo) + tuple(v * 2.54 for v in hi)


def _rotate_xyz(p, rx, ry, rz):
    """KiCad places a model rotated by -rx, -ry, -rz about X, then Y, then Z."""
    x, y, z = p
    a = math.radians(-rx)
    y, z = y * math.cos(a) - z * math.sin(a), y * math.sin(a) + z * math.cos(a)
    a = math.radians(-ry)
    x, z = x * math.cos(a) + z * math.sin(a), -x * math.sin(a) + z * math.cos(a)
    a = math.radians(-rz)
    x, y = x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)
    return x, y, z


def _model_z(fp, pcb_dir: Path) -> tuple[float, float, str] | None:
    """The z span of the footprint's first readable model above its side's surface."""
    for m in find_all(fp, "model"):
        if value(m, "hide") == "yes" or "hide" in m[1:]:
            continue
        path = _resolve_model(str(m[1]), pcb_dir)
        if not path:
            continue
        bb = model_bbox(path)
        if not bb:
            continue

        def xyz(name, default):
            c = find(m, name)
            c = find(c, "xyz") if c is not None else None
            return (c[1], c[2], c[3]) if c is not None else default
        sc, rt, of = xyz("scale", (1, 1, 1)), xyz("rotate", (0, 0, 0)), xyz("offset", (0, 0, 0))
        if find(m, "offset") is None and find(m, "at") is not None:   # KiCad 5 and older: `at`, in inches
            of = tuple(v * 25.4 for v in xyz("at", (0, 0, 0)))
        zs = []
        for cx in (bb[0], bb[3]):
            for cy in (bb[1], bb[4]):
                for cz in (bb[2], bb[5]):
                    zs.append(_rotate_xyz((cx * sc[0], cy * sc[1], cz * sc[2]), *rt)[2] + of[2])
        return min(zs), max(zs), path.name
    return None


def _table_height(name: str) -> tuple[float, str]:
    m = _H_HINT.search(name)
    if m:
        return float(m.group(1)), "name"
    for rx, h in _HEIGHTS:
        if rx.search(name):
            return h, "table"
    return _GUESS, "guess"


# --- the board ----------------------------------------------------------------

def is_connector(ref: str, footprint: str) -> bool:
    lib, _, name = footprint.rpartition(":")
    return bool(_CONN_REF.match(ref) or _CONN_FP.search(name) or _CONN_LIB.search(lib))


def edge_gaps(part: "Part", size) -> dict:
    """How far the part's box stays inside each edge of the outline's box; negative past it."""
    b = part.bbox
    return {"W": b[0], "E": size[0] - b[2], "S": b[1], "N": size[1] - b[3]}


def past_edge(board: "Board", out: float = EDGE_TOL) -> list[tuple["Part", str, float]]:
    """(part, edge, mm past it) of parts that stand out past the board as a
    socket does, and that no port names: a jack or card slot the reader
    didn't know. Not switches (reach_<ref> has those), radio modules (the
    antenna end stands out and stays inside), or what a script added."""
    got = []
    for p in board.parts:
        if p.footprint.startswith(ADDED) or is_switch(p) or p.z[1] <= p.z[0] or _ANTENNA_FP.search(p.footprint):
            continue
        gaps = edge_gaps(p, board.size)
        edge = min(gaps, key=gaps.get)
        if gaps[edge] > -out:
            continue
        a, b = (p.bbox[1], p.bbox[3]) if edge in "WE" else (p.bbox[0], p.bbox[2])
        # A script may split one part into several ports (a stacked pair of jacks).
        if any(q.ref == p.ref or (q.edge == edge and q.face[0] < b and q.face[1] > a) for q in board.ports):
            continue
        got.append((p, edge, round(-gaps[edge], 2)))
    return got


def mates_from_above(name: str) -> bool:
    """A connector footprint whose plug comes down onto the board (a
    vertical pin header, socket or IDC header; any connector named
    Vertical), so it isn't a port in a wall even at the edge."""
    if _SIDEWAYS_FP.search(name):
        return False
    return bool(_UPRIGHT_FP.search(name) or _PIN_FP.search(name))


def plugs_from_above(part: "Part") -> bool:
    """A connector (by its reference or name) whose plug comes down onto the
    board. A jumper (JP1) takes a small shunt that stays inside, no cable."""
    name = part.footprint.rpartition(":")[2]
    if _JUMPER_REF.match(part.ref):
        return False
    return is_connector(part.ref, part.footprint) and mates_from_above(name)


def is_switch(part: "Part") -> bool:
    """A part worked by a finger (a button, a slide or toggle switch, an
    encoder), so sealed in it is no use. Lamps, IR receivers, displays and
    trimmers are not: a lid over them can be right."""
    name = part.footprint.rpartition(":")[2]
    if _NOT_SWITCH_FP.search(name) or part.footprint.startswith(ADDED):
        return False
    return bool(_SWITCH_REF.match(part.ref) or _SWITCH_FP.search(name))


def is_encoder(part: "Part") -> bool:
    """A rotary encoder: a knob goes over its shaft."""
    return is_switch(part) and bool(re.match(r"ENC\d", part.ref, re.I)
                                    or _ENCODER_FP.search(part.footprint.rpartition(":")[2]))


def switch_edge(part: "Part", size, edge_tol: float = EDGE_TOL) -> str | None:
    """The edge (W E S N) a switch is worked through: one named right-angle
    that sits at an edge, or one whose handle stands out past the board (a
    slide switch such as the MSK12C02). None for one pressed from above (or
    below, on the board's bottom)."""
    gaps = edge_gaps(part, size)
    edge = min(gaps, key=gaps.get)
    if gaps[edge] <= -HANDLE_OUT and not is_encoder(part):
        return edge
    named = _SIDE_SWITCH_FP.search(part.footprint.rpartition(":")[2])
    return edge if named and gaps[edge] <= edge_tol else None


def top_plug(part: "Part") -> tuple[float, float, float, str | None]:
    """What comes down onto a connector that mates from above: (across x,
    across y, how far below the connector's top it reaches, the kind of
    PLUGS or "header"). The kind is None when nothing says how big the plug
    is; the size is then the connector's own, half a millimetre in from its
    courtyard all round."""
    name = part.footprint.rpartition(":")[2]
    w, d = part.bbox[2] - part.bbox[0], part.bbox[3] - part.bbox[1]
    pins = re.search(r"(\d{1,2})x(\d{1,3}).*?P(\d+(?:\.\d+)?)mm", name, re.I)
    kind = next((k for rx, k in _KINDS if rx.search(name) or rx.search(part.value)), None)
    if pins and re.search(r"pin[-_]?(header|socket|strip)", name, re.I):
        rows, cols, pitch = int(pins[1]), int(pins[2]), float(pins[3])
        a, b, kind = max(rows, cols) * pitch, min(rows, cols) * pitch, "header"
    elif kind and PLUGS[kind][0]:
        a, b = PLUGS[kind][:2]
    else:
        return max(w - 1.0, 0.5), max(d - 1.0, 0.5), 0.0, None
    # A plug on bare pins comes down over them, to the header's plastic.
    down = min(6.0, max(0.0, part.z[1] - part.z[0] - 2.5)) if re.search(r"pin[-_]?(header|strip)", name, re.I) else 0.0
    return (a, b, down, kind) if w >= d else (b, a, down, kind)


def read_heights(path: str | os.PathLike) -> dict:
    """A heights file: {key: {"above": mm, "below": mm, "note": ...}}, key a
    reference (J2) or a footprint name with or without its library
    (CONN-TH_XDJK-0271-1650). Keys starting with _ and "default" are skipped:
    a part no key names keeps what its model, name or the table says."""
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    return {k: v for k, v in d.items() if not k.startswith("_") and k != "default" and isinstance(v, dict)}


def read_board(path: str | os.PathLike, edge_tol: float = EDGE_TOL, heights: dict | None = None) -> Board:
    """heights: overrides from read_heights, which win over models: a
    datasheet's seated height beats a model drawn for another part."""
    path = Path(path)
    heights = heights or {}
    root = sexpr.parse(path.read_text(encoding="utf-8"))
    if head(root) != "kicad_pcb":
        raise ValueError(f"{path}: not a kicad_pcb file")
    warnings: list[str] = []
    thickness = value(find(root, "general") or ["general"], "thickness", 1.6)

    chains, loops = _edge_segments(root)
    joined, open_ = _join(chains)
    loops += joined
    if open_:
        warnings.append(f"Edge.Cuts: {open_} chain(s) don't close; the outline may be wrong")
    if not loops:
        raise ValueError(f"{path}: no closed outline on Edge.Cuts")
    loops.sort(key=lambda lp: abs(_area(lp)), reverse=True)
    allx = [p[0] for p in loops[0]]
    ally = [p[1] for p in loops[0]]
    ox, oy = min(allx), max(ally)  # KiCad's left and bottom (Y down)

    def tf(x, y):
        return [round(x - ox, 4), round(oy - y, 4)]

    def to_loop(lp):
        pts = [tf(*p) for p in lp]
        if _area(pts) < 0:
            pts.reverse()
        return pts
    outline = to_loop(loops[0])
    cutouts = [to_loop(lp) for lp in loops[1:]]
    size = [round(max(allx) - min(allx), 4), round(max(ally) - min(ally), 4)]

    board = Board(str(path), thickness, outline, cutouts, size, [ox, oy], warnings=warnings)
    holes, parts, top_access = board.holes, board.parts, board.top_access
    # Absolute: ${KIPRJMOD} expands to this folder, and a relative one would
    # be joined to itself again in _resolve_model, losing every project model.
    pcb_dir = path.absolute().parent   # not resolve(): the models lie beside a linked file, too
    for fp in [n for n in root[1:] if head(n) in ("footprint", "module")]:   # KiCad 4 and 5: module
        lib = str(fp[1])
        at = find(fp, "at")
        fx, fy, frot = at[1], at[2], (at[3] if len(at) > 3 and isinstance(at[3], float) else 0.0)
        side = "bottom" if value(fp, "layer") == "B.Cu" else "top"
        ref = val = ""
        for prop in find_all(fp, "property"):
            if prop[1] == "Reference":
                ref = str(prop[2])
            elif prop[1] == "Value":
                val = str(prop[2])
        if not ref:  # KiCad 6/7: (fp_text reference "R1")
            for t in find_all(fp, "fp_text"):
                if t[1] == "reference":
                    ref = str(t[2])
                elif t[1] == "value":
                    val = str(t[2])
        attr = find(fp, "attr")
        tht = attr is not None and "through_hole" in attr[1:]
        if head(fp) == "module":   # no such attribute yet: neither smd nor virtual, and a plated hole
            tht = attr is None and any(len(p) > 2 and p[2] == "thru_hole" for p in find_all(fp, "pad"))
        name = lib.split(":", 1)[-1]

        # Mounting holes.
        if _HOLE_FP.search(lib) or _HOLE_REF.match(ref):
            best = None
            for pad in find_all(fp, "pad"):
                dr = find(pad, "drill")
                if dr is None:
                    continue
                d = next((v for v in dr[1:] if isinstance(v, float)), 0.0)
                if d >= 2.0 and (best is None or d > best[0]):
                    pat = _xy(pad, "at") or (0.0, 0.0)
                    sz = find(pad, "size")
                    best = (d, pat, sz[1] if sz is not None else d, pad[2] == "thru_hole")
            if best:
                px, py = _rot(best[1][0], best[1][1], frot)
                hx, hy = tf(fx + px, fy + py)
                holes.append(Hole(ref, hx, hy, best[0], best[2], best[3]))
                continue

        # The courtyard (else fab, else pads) as the part's box.
        pts = []
        for layer_set in (("F.CrtYd", "B.CrtYd"), ("F.Fab", "B.Fab")):
            for g in fp[1:]:
                h = head(g)
                if h not in ("fp_line", "fp_rect", "fp_poly", "fp_circle", "fp_arc"):
                    continue
                if value(g, "layer") not in layer_set:
                    continue
                if h == "fp_arc":
                    ends = _arc_ends(g)
                    if (full := _full_circle(*ends)):
                        x, y, r = full
                        pts += [(x - r, y - r), (x + r, y + r)]
                    else:
                        pts += [q for q in ends if q]
                elif h in ("fp_line", "fp_rect"):
                    for k in ("start", "end"):
                        if (q := _xy(g, k)):
                            pts.append(q)
                    if h == "fp_rect":
                        (x0, y0), (x1, y1) = _xy(g, "start"), _xy(g, "end")
                        pts += [(x0, y1), (x1, y0)]
                elif h == "fp_poly":
                    pts += [(q[1], q[2]) for q in find_all(find(g, "pts"), "xy")]
                elif h == "fp_circle":
                    c, e = _xy(g, "center"), _xy(g, "end")
                    r = math.hypot(e[0] - c[0], e[1] - c[1])
                    pts += [(c[0] - r, c[1] - r), (c[0] + r, c[1] + r)]
            if pts:
                break
        if not pts:
            for pad in find_all(fp, "pad"):
                pa, sz = _xy(pad, "at"), find(pad, "size")
                if pa and sz is not None:
                    pts += [(pa[0] - sz[1] / 2, pa[1] - sz[2] / 2), (pa[0] + sz[1] / 2, pa[1] + sz[2] / 2)]
        if not pts:
            continue
        # A rect's corners can rotate off its box: take every corner of the local box.
        lx = [p[0] for p in pts]
        ly = [p[1] for p in pts]
        corners = [(a, b) for a in (min(lx), max(lx)) for b in (min(ly), max(ly))]
        board_pts = [tf(fx + rx, fy + ry) for rx, ry in (_rot(a, b, frot) for a, b in corners)]
        bx = [p[0] for p in board_pts]
        by = [p[1] for p in board_pts]
        bbox = [round(min(bx), 3), round(min(by), 3), round(max(bx), 3), round(max(by), 3)]

        mz = _model_z(fp, pcb_dir)
        model_name = None
        ov = heights.get(ref) or heights.get(lib) or heights.get(name)
        if ov:
            z0, z1 = 0.0, float(ov.get("above", 0.0))
            under = float(ov.get("below", 0.0))
            how = "override"
            model_name = mz[2] if mz else None
        elif mz:
            z0, z1, model_name = mz
            under = max(0.0, -z0 - thickness)
            z0, z1 = max(z0, 0.0), max(z1, 0.0)
            how = "model"
        else:
            h, how = _table_height(name)
            z0, z1 = 0.0, h
            under = THT_LEAD if tht else 0.0
            if how == "guess":
                warnings.append(f"{ref} ({name}): no model or known height; guessed {_GUESS} mm")
        if side == "top":
            z = [round(thickness + z0, 3), round(thickness + z1, 3)]
        else:
            z = [round(-z1, 3), round(-z0, 3)]
        if under > 3 * THT_LEAD and how != "override":  # a model whose origin isn't the board face: don't trust its leads
            under = THT_LEAD
        part = Part(ref, val, lib, side, *tf(fx, fy), frot, bbox, z, how, tht, model_name, round(under, 3))
        parts.append(part)

        is_conn = is_connector(ref, lib)
        if is_conn:
            gaps = edge_gaps(part, size)
            edge = min(gaps, key=gaps.get)
            if mates_from_above(name):
                if side == "top":
                    top_access.append(ref)
                if gaps[edge] <= edge_tol:
                    warnings.append(f"{ref} ({name}) at the {edge} edge mates from above: not a port "
                                    f"(a lid slot if a cable goes in; board.add_port({ref!r}) to make it one)")
            elif gaps[edge] <= edge_tol:
                board.add_port(ref, edge)
        if not is_conn and (_TOP_REF.match(ref) or _TOP_FP.search(name)) and not ref.upper().startswith(("R", "C", "L")):
            top_access.append(ref)

    for p, edge, mm in past_edge(board):
        warnings.append(f"{p.ref} ({p.footprint.split(':', 1)[-1]}) stands {mm} mm past the {edge} edge and isn't a port: "
                        f"board.add_port({p.ref!r}) if something plugs in there")
    return board
