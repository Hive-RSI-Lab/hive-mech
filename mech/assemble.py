"""Can the board get into the box? Every other check looks at the case as it
stands when it is shut; this one looks for a way there.

The board with the parts on its own file is one stiff body. Parts the case's
script added (Board.add_box: a second board, a display, a heatsink) go in on
their own, so the way into the base leaves them out and names them; the lid
comes down when they are in, so for it they count.
The body starts seated in the base (or
under the lid) and has to come free: straight out, or slid and tilted out over
one of its four edges, the way a hand puts a board with a connector in the wall
into a case. The search covers every slide and tilt on a grid (pitch, about
half a millimetre), one tilting direction at a time (corner first isn't tried), and follows free poses from
the seated one to one outside. A way in is the same way back.

It leans towards passing: the board is taken one grid step small all round, so
a fit closer than that is not judged here (board_gap and parts_clear do that),
and nothing bends. What it calls blocked is blocked by about a millimetre or
more of plastic.
"""
from __future__ import annotations

import math

import numpy as np

from .kicad import ADDED

TILT, STEP = 32.0, 2.0      # degrees: the steepest way tried, and between tries
SLIDE = 14.0                # mm sideways, each way
ROWS = 8                    # sections of the part searched at a time: memory, not the answer
CHUNK = 100_000             # and points of the body turned at a time


def _triangles(part, turn, flip):
    """The part's mesh, a face at a time: as one list it takes 100 MB on a big case."""
    part.mesh(0.05, 0.3)      # as mech.printable does: whichever comes first, one mesh
    for face in part.faces():
        pts, tris = face.tessellate(0.05, 0.3)
        p = np.array([(q.Y, q.X, q.Z) if turn else (q.X, q.Y, q.Z) for q in pts], float).reshape(-1, 3)
        if flip:
            p[:, 2] *= -1
        yield from (p[list(t)] for t in tris)


def _columns(part, us, vs, zs, turn, flip):
    """Which grid cells of (v, u, z) are plastic: the part's mesh crossed by a
    line up through every (u, v). turn swaps x and y; flip stands it on its head."""
    pu, pv, pz = us[1] - us[0], vs[1] - vs[0], zs[1] - zs[0]
    odd = np.zeros((len(vs), len(us), len(zs) + 1), bool)
    for a, b, c in _triangles(part, turn, flip):
        d = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
        if abs(d) < 1e-12:
            continue
        lo, hi = np.minimum(np.minimum(a, b), c), np.maximum(np.maximum(a, b), c)
        i0, i1 = max(0, math.ceil((lo[0] - us[0]) / pu)), min(len(us) - 1, math.floor((hi[0] - us[0]) / pu))
        j0, j1 = max(0, math.ceil((lo[1] - vs[0]) / pv)), min(len(vs) - 1, math.floor((hi[1] - vs[0]) / pv))
        if i1 < i0 or j1 < j0:
            continue
        u, v = np.meshgrid(us[i0:i1 + 1], vs[j0:j1 + 1])
        s = ((u - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (v - a[1])) / d
        r = ((b[0] - a[0]) * (v - a[1]) - (u - a[0]) * (b[1] - a[1])) / d
        inside = (s >= 0) & (r >= 0) & (s + r <= 1)
        if not inside.any():
            continue
        z = a[2] + s * (b[2] - a[2]) + r * (c[2] - a[2])
        k = np.clip(np.ceil((z - zs[0]) / pz), 0, len(zs)).astype(int)
        jj, ii = np.nonzero(inside)
        odd[jj + j0, ii + i0, k[jj, ii]] ^= True      # one triangle meets a line once
    return np.logical_xor.accumulate(odd, axis=2)[:, :, :-1]


def _filled(lo, hi, pitch):
    """Points through the box lo..hi, taken one pitch small on every side."""
    axes = []
    for a, b in zip(lo, hi):
        a, b = a + pitch, b - pitch
        axes.append(np.array([(a + b) / 2]) if b <= a else np.linspace(a, b, max(2, math.ceil((b - a) / (0.7 * pitch)) + 1)))
    return np.stack(np.meshgrid(*axes, indexing="ij"), -1).reshape(-1, 3)


def _inside(poly, pts):
    x, y = pts[:, 0], pts[:, 1]
    odd = np.zeros(len(pts), bool)
    for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
        if y0 != y1:
            odd ^= ((y0 > y) != (y1 > y)) & (x < (x1 - x0) * (y - y0) / (y1 - y0) + x0)
    return odd


def _body(board, parts, pitch):
    """[(name, points)]: the board's slab and each of these parts."""
    poly = [tuple(p) for p in board.outline]
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    slab = _filled((min(xs), min(ys), 0.0), (max(xs), max(ys), board.thickness), pitch)
    keep = np.ones(len(slab), bool)
    for dx in (-pitch, 0, pitch):
        for dy in (-pitch, 0, pitch):
            at = slab + (dx, dy, 0)
            keep &= _inside(poly, at)
            for c in board.cutouts:
                keep &= ~_inside([tuple(p) for p in c], at)
    for h in board.holes:
        keep &= np.hypot(slab[:, 0] - h.x, slab[:, 1] - h.y) > h.drill / 2 + pitch
    out = [("the board", slab[keep])]
    for p in parts:
        if p.z[1] > p.z[0]:
            out.append((p.ref, _filled((p.bbox[0], p.bbox[1], p.z[0]), (p.bbox[2], p.bbox[3], p.z[1]), pitch)))
    return [(n, q) for n, q in out if len(q)]


class _Search:
    """One tilting direction: poses are (slide u, lift z, tilt), v is the hinge."""

    def __init__(self, body, part, turn, flip, pitch):
        self.pitch = pitch
        pts = np.concatenate([q for _, q in body])
        self.names = [n for n, _ in body]
        self.which = np.concatenate([np.full(len(q), i, np.int32) for i, (_, q) in enumerate(body)])
        if turn:
            pts = pts[:, [1, 0, 2]]
        bb = part.bounding_box()
        lo, hi = [bb.min.X, bb.min.Y, bb.min.Z], [bb.max.X, bb.max.Y, bb.max.Z]
        if turn:
            lo[0], lo[1], hi[0], hi[1] = lo[1], lo[0], hi[1], hi[0]
        if flip:
            pts[:, 2] *= -1
            lo[2], hi[2] = -hi[2], -lo[2]
        self.pts, self.top = pts, hi[2]
        self.mid = (pts.min(0) + pts.max(0)) / 2
        half = (pts[:, 0].max() - pts[:, 0].min()) / 2
        self.up = max(self.top - pts[:, 2].min(), 0) + 2 * pitch
        rise = self.up + 0.3 * half
        self.drop = 3.0
        # The part's cells, off the round numbers its faces lie on
        axis = lambda a, b: np.arange(a + 0.0137 + pitch / 2, b + pitch, pitch)
        self.us, self.vs, self.zs = axis(lo[0], hi[0]), axis(lo[1], hi[1]), axis(lo[2], hi[2])
        self.solid = _columns(part, self.us, self.vs, self.zs, turn, flip)
        self.nu, self.nz = round(SLIDE / pitch), math.ceil(rise / pitch)
        self.down = round(self.drop / pitch)
        self.pad = (self.nu + 1, self.nz + self.down + 1)
        reach = np.hypot(half + SLIDE, self.top - lo[2] + 1)
        self.shape = tuple(_fast(n) for n in (len(self.us) + 2 * math.ceil(reach / pitch) + 2 * self.pad[0],
                                              len(self.zs) + 2 * math.ceil(reach * 0.6 / pitch) + 2 * self.pad[1]))
        self.different = None

    def cells(self, tilt):
        a, low = math.radians(tilt), math.inf
        out = np.empty((3, len(self.pts)), np.int32)
        for n in range(0, len(self.pts), CHUNK):      # a big board is a million points
            pts = self.pts[n:n + CHUNK]
            d = pts - self.mid
            u = self.mid[0] + d[:, 0] * math.cos(a) - d[:, 2] * math.sin(a)
            z = self.mid[2] + d[:, 0] * math.sin(a) + d[:, 2] * math.cos(a)
            for row, at, zero in zip(out, (pts[:, 1], u, z), (self.vs[0], self.us[0], self.zs[0])):
                row[n:n + CHUNK] = np.round((at - zero) / self.pitch)
            low = min(low, z.min())
        return *out, low

    def free(self, tilt):
        """free[slide, lift] at this tilt, and which of them are clear of the part."""
        from scipy import fft
        spec = lambda cells: fft.rfft2(cells, self.shape, axes=(1, 2), workers=2)
        if self.different is None:
            # A box has the same section at most v: each different one is searched
            # once, with the body's rows that meet it counted together.
            packed = np.packbits(self.solid.reshape(len(self.vs), -1), axis=1)
            _, self.different, row = np.unique(packed, axis=0, return_index=True, return_inverse=True)
            self.row = row.reshape(-1)
        j, i, k, low = self.cells(tilt)
        ok = (j >= 0) & (j < len(self.vs))
        # The moved body's cells, one each however many points lie in it
        at = np.unique(np.ravel_multi_index((j[ok], i[ok] % self.shape[0], k[ok] % self.shape[1]), (len(self.vs), *self.shape)))
        j, i, k = np.unravel_index(at, (len(self.vs), *self.shape))
        row = self.row[j]
        # Cells it and the part share, for every shift at once
        total = np.zeros((self.shape[0], self.shape[1] // 2 + 1), np.complex64)
        for n in range(0, len(self.different), ROWS):
            here = row // ROWS == n // ROWS
            if here.any():
                far = spec(self.solid[self.different[n:n + ROWS]].astype(np.float32))
                body = np.zeros((len(far), *self.shape), np.float32)
                np.add.at(body, (row[here] % ROWS, i[here], k[here]), 1)
                total += (spec(body) * np.conj(far)).sum(0)
        hit = fft.irfft2(np.conj(total), self.shape)
        du, dz = np.arange(-self.nu, self.nu + 1), np.arange(-self.down, self.nz + 1)
        free = hit[np.ix_(du % self.shape[0], dz % self.shape[1])] < 0.5
        return free, np.broadcast_to(low + dz * self.pitch > self.top, free.shape)

    def blockers(self):
        """What the part stops when the body goes straight out, by name."""
        j, i, k, _ = self.cells(0.0)
        ok = (j >= 0) & (j < len(self.vs)) & (i >= 0) & (i < len(self.us))
        # a point is stopped by any plastic at or above it
        k = np.clip(k, 0, len(self.zs) - 1)
        over = np.flip(np.maximum.accumulate(np.flip(self.solid, 2), 2), 2)
        hit = np.zeros(len(j), bool)
        hit[ok] = over[j[ok], i[ok], k[ok]] & (self.pts[ok, 2] < self.top)
        return sorted({self.names[w] for w in self.which[hit]})


def _slides_out(s):
    """Whether the body leaves through an open end: straight along the board."""
    j, i, k, _ = s.cells(0.0)
    ok = (j >= 0) & (j < len(s.vs)) & (i >= 0) & (i < len(s.us)) & (k >= 0) & (k < len(s.zs))
    at = (j[ok], i[ok], k[ok])
    for axis in (0, 1):
        for way in (s.solid, np.flip(s.solid, axis)):
            past = np.maximum.accumulate(way, axis)
            if way is not s.solid:
                past = np.flip(past, axis)
            if not past[at].any():
                return True
    return False


def _fast(n):
    from scipy.fft import next_fast_len
    return next_fast_len(int(n), real=True)


def _tips_out(body, part, turn, flip, pitch):
    """The least tilt (degrees) that gets the body out over one pair of edges,
    None when no tilt does. Leans further only while nothing has come free."""
    from scipy import ndimage
    s = _Search(body, part, turn, flip, pitch)
    n = round(TILT / STEP)
    free, out = {}, {}
    for lean in range(n + 1):
        for k in {lean, -lean}:
            free[k], out[k] = s.free(k * STEP)
        if lean % 2 or not lean:
            continue
        ks = range(-lean, lean + 1)
        lab, _ = ndimage.label(np.stack([free[k] for k in ks]), np.ones((3, 3, 3)))
        home = lab[lean, s.nu, s.down]
        if home and ((lab == home) & np.stack([out[k] for k in ks])).any():
            return lean * STEP
    return None


def way_in(board, part, flip: bool = False, pitch: float | None = None) -> dict:
    """How the board gets into part from above (flip: from below, a lid that
    comes down over it). {"way": ...} is one of

    - "straight": straight down
    - "slid": along the board, through an open end
    - "tilted": one edge first; "edges" says which pair, "tilt_deg" how far
    - "corner": parts stand in walls on two sides that meet. Each side alone
      tilts in; both at once needs a corner first, which isn't worked out here
    - None: no way in was found
    - "clash": it doesn't fit even where it sits, so there is nothing to search

    "blocked" lists what the plastic stops when the board goes straight."""
    x0, y0 = (min(p[i] for p in board.outline) for i in (0, 1))
    x1, y1 = (max(p[i] for p in board.outline) for i in (0, 1))
    pitch = pitch or max(0.5, round(max(x1 - x0, y1 - y0) / 200, 2))
    body = _body(board, [p for p in board.parts if flip or not p.footprint.startswith(ADDED)], pitch)
    s = _Search(body, part, False, flip, pitch)
    free, _ = s.free(0.0)
    if not free[s.nu, s.down]:
        return {"way": "clash"}
    if free[s.nu, s.down:s.down + math.ceil(s.up / pitch)].all():
        return {"way": "straight"}
    stops = s.blockers()
    if _slides_out(s):
        return {"way": "slid", "blocked": stops}
    # A part in the W or E wall only comes out by sliding W-E, one in N or S by N-S
    box = {p.ref: p.bbox for p in board.parts}
    past = {"WE": {r for r in stops if r in box and (box[r][0] < x0 or box[r][2] > x1)},
            "NS": {r for r in stops if r in box and (box[r][1] < y0 or box[r][3] > y1)}}
    both = past["WE"] and past["NS"]
    tilts = {}
    for edges, other in (("WE", "NS"), ("NS", "WE")):
        if past[other] and not both:
            continue
        rest = [(n, q) for n, q in body if not (both and n in past[other])]
        tilts[edges] = _tips_out(rest, part, edges == "NS", flip, pitch)
        if both and tilts[edges] is None:
            break
    if both and None not in tilts.values():
        return {"way": "corner", "blocked": stops}
    good = {e: t for e, t in tilts.items() if t is not None}
    if good and not both:
        e = min(good, key=good.get)
        return {"way": "tilted", "tilt_deg": good[e], "edges": e, "blocked": stops}
    return {"way": None, "blocked": stops}
