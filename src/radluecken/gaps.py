"""Find the places where today's network breaks a route people really rode.

For every ridden path: can a bicycle router get from A to B on the current map without
going much further than the riders did? Where it cannot, the stretch is narrowed down,
and a second search that may break the rules shows which element of the map is in the way.

    1. candidates   the nearest usable ways around points every 60 m along a path
    2. test         route between points 60 to 200 m apart, detour over 25 % + 150 m fails
    3. narrow down  the shortest failing piece
    4. parallel     the same with 60 m reach and 150 m more on both ends: if that works,
                    there is a usable way on the other side of the road - not a gap
    5. cause        cheapest way along the ridden line when closed ways and small jumps
                    are allowed; every rule it breaks is a cause
    6. merge        pieces with a common cause are one finding
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from functools import cached_property

import numpy as np
import shapely

from radluecken import routing, rules
from radluecken.network import Network, graph
from radluecken.rides import Rides, paths

CONNECTION = 11  # two ways that do not meet
BARRIER = 12  # a node bicycles cannot pass
MISSING_WAY = 13  # nothing on the map where people rode
NAME = {**rules.REASON, CONNECTION: "connection", BARRIER: "barrier", MISSING_WAY: "missing_way"}


@dataclass(frozen=True)
class Settings:
    step_m: float = 60.0  # m between test points
    reach: float = 25.0  # m from a point to a usable way
    reach_parallel: float = 60.0
    margin_parallel: float = 150.0
    detour_m: float = 150.0
    detour_share: float = 0.25
    min_path_rides: int = 25  # rides per direction somewhere on the path
    jump_m: float = 15.0  # longest missing connection that is offered as a cause
    search_m: float = 6000.0  # how far the real detour is followed


STRICT = np.zeros(14, np.float32)
STRICT[rules.OPEN] = 1
# Factors for the search that may break rules: the lower, the more likely the true way.
LOOSE = np.zeros(14, np.float32)
for _g, _f in {
    rules.OPEN: 1,
    rules.FOOTWAY: 1.4,
    rules.STEPS: 2.5,
    rules.DISMOUNT: 1.4,
    rules.FORBIDDEN: 1.8,
    rules.USE_SIDEPATH: 1.5,
    rules.ACCESS: 1.6,
    rules.ONEWAY: 1.5,
    rules.CONSTRUCTION: 1.8,
    rules.MOTORWAY: 3,
    rules.NO_WAY: 2,
    CONNECTION: 1,
}.items():
    LOOSE[_g] = _f


# Pushing where that is allowed, at about a third of the speed.
PUSHING = np.zeros(14, np.float32)
PUSHING[rules.OPEN] = 1
for _g in rules.PUSHABLE:
    PUSHING[_g] = 2.5


@dataclass
class Cause:
    reason: int
    way: int = -1  # index of the way (or of the way reached, for a connection)
    node: int = -1  # index of the node (connection, barrier)
    metres: float = 0.0
    x: float = 0.0
    y: float = 0.0
    line: tuple = ()  # both ends of a missing connection


@dataclass
class Piece:
    """One failing piece in one direction."""

    rides: int
    sure: int
    length: float
    detour: float  # length of the route on the current network, inf beyond the search
    pushing: float  # the same when pushing counts, in riding metres
    x0: float
    y0: float
    x1: float
    y1: float
    line: np.ndarray
    causes: list = field(default_factory=list)
    segment: int = -1  # ridden segment with the most rides, a stable name for the piece
    total: int = 0  # rides both ways
    beside: dict = field(default_factory=dict)  # way index -> metres along the ridden line
    wide: tuple = ()  # (x0, y0, x1, y1, length) of the piece with 150 m more on both ends


class Search:
    def __init__(self, net: Network, rides: Rides, area=None, e: Settings = Settings()):
        self.net, self.rides, self.e = net, rides, e
        self.g = graph(net)
        self.sfwd, self.sbwd = net.fwd[net.sw], net.bwd[net.sw]
        self.lines = net.lines
        self.usable = np.flatnonzero((self.sfwd == rules.OPEN) | (self.sbwd == rules.OPEN))
        self.tree_open = shapely.STRtree(self.lines[self.usable])
        self.tree = net.tree
        self.args = (
            self.g.offs,
            self.g.target,
            self.g.length,
            self.g.reason,
            net.blocked,
            net.sa,
            net.sb,
            self.sfwd,
            self.sbwd,
            net.sl,
        )
        self.path_offs, self.path_segs, self.sure = paths(rides)
        if area is None:
            self.in_area = np.ones(len(rides.x), bool)
        else:
            shapely.prepare(area)
            self.in_area = shapely.contains_xy(area, rides.x, rides.y)

    # --- places -----------------------------------------------------------

    def places(self, node, reach):
        """Candidates per ride node: nearest point on every usable way within reach, as CSR."""
        n, f = self.net, self.rides
        px, py = f.x[node], f.y[node]
        i, j = self.tree_open.query(shapely.points(px, py), predicate="dwithin", distance=reach)
        s = self.usable[j]
        ax, ay = n.x[n.sa[s]], n.y[n.sa[s]]
        dx, dy = n.x[n.sb[s]] - ax, n.y[n.sb[s]] - ay
        t = np.clip(((px[i] - ax) * dx + (py[i] - ay) * dy) / np.maximum(dx * dx + dy * dy, 1e-9), 0, 1)
        d = np.hypot(ax + t * dx - px[i], ay + t * dy - py[i])
        o = np.lexsort((d, n.sw[s], i))
        i, s, t, d = i[o], s[o], t[o], d[o]
        first = np.ones(len(i), bool)
        first[1:] = (i[1:] != i[:-1]) | (n.sw[s][1:] != n.sw[s][:-1])
        i, s, t, d = i[first], s[first], t[first], d[first]
        offs = np.concatenate([[0], np.cumsum(np.bincount(i, minlength=len(node)))]).astype(np.int64)
        return offs, s.astype(np.int32), t.astype(np.float32), d.astype(np.float32)

    def routed(self, places, src, dst, limit, factor=STRICT):
        return routing.distances(
            *self.args,
            factor,
            *places,
            np.asarray(src, np.int64),
            np.asarray(dst, np.int64),
            np.asarray(limit, np.float32),
        )

    def path(self, c):
        """Nodes, segments and running length of path c."""
        s = self.path_segs[self.path_offs[c] : self.path_offs[c + 1]]
        k = np.append(self.rides.src[s], self.rides.dst[s[-1]])
        return k, s, np.concatenate([[0], np.cumsum(self.rides.length[s])])

    # --- 1 and 2: test ----------------------------------------------------

    def failed(self):
        """Failing stretches as {path: [(first node, last node), ...]}, positions on the path."""
        f, e = self.rides, self.e
        pk, pn, pl, pe = [], [], [], []
        for c in range(len(self.path_offs) - 1):
            seg = self.path_segs[self.path_offs[c] : self.path_offs[c + 1]]
            if f.count[seg].max() < e.min_path_rides:
                continue
            run, last = 0.0, -1e9
            for q, s in enumerate(seg.tolist()):
                if run - last >= e.step_m:
                    pk.append(c), pn.append(f.src[s]), pl.append(run), pe.append(q)
                    last = run
                run += float(f.length[s])
            if run - last >= 5:
                pk.append(c), pn.append(f.dst[seg[-1]]), pl.append(run), pe.append(len(seg))
        pk, pn, pl, pe = (np.array(a) for a in (pk, pn, pl, pe))
        if len(pk) == 0:
            self.stats = {"points": 0, "pairs": 0, "failed": 0}
            return {}
        o = self.in_area[pn]
        outside = np.cumsum(~o)  # a pair must not reach across points outside the area
        pk, pn, pl, pe, outside = pk[o], pn[o], pl[o], pe[o], outside[o]
        places = self.places(pn, e.reach)
        q = np.flatnonzero(np.diff(places[0]) > 0)
        src = np.concatenate([q[:-s] for s in (1, 2, 3)])
        dst = np.concatenate([q[s:] for s in (1, 2, 3)])
        l = pl[dst] - pl[src]
        m = (pk[src] == pk[dst]) & (l >= e.step_m) & (outside[src] == outside[dst])
        src, dst, l = src[m], dst[m], l[m]
        d = self.routed(places, src, dst, l * (1 + e.detour_share) + e.detour_m)
        self.stats = {"points": len(pn), "pairs": len(src), "failed": int((d >= routing.INFINITE).sum())}
        stretches = defaultdict(list)
        for i in np.flatnonzero(d >= routing.INFINITE):
            stretches[int(pk[src[i]])].append((int(pe[src[i]]), int(pe[dst[i]])))
        out = {}
        for c, parts in stretches.items():
            parts.sort()
            merged = [list(parts[0])]
            for a, z in parts[1:]:
                if a < merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], z)
                else:
                    merged.append([a, z])
            out[c] = [tuple(t) for t in merged]
        return out

    # --- 3: narrow down ---------------------------------------------------

    def narrow_down(self, stretches):
        """The shortest failing piece of every stretch: [(path, from, to, length)]."""
        e = self.e
        spots = [(c, a, z) for c, parts in stretches.items() for a, z in parts]
        num, node = {}, []
        for c, a, z in spots:
            for n in self.path(c)[0][a : z + 1].tolist():
                if n not in num:
                    num[n] = len(node)
                    node.append(n)
        if not node:
            return []
        places = self.places(np.array(node), e.reach)
        has = np.diff(places[0]) > 0
        # All pairs of all stretches in one go; the routing runs in parallel.
        s, v, n, l, ij = [], [], [], [], []
        for i, (c, a, z) in enumerate(spots):
            k, _, run = self.path(c)
            idx = [q for q in range(a, z + 1) if has[num[int(k[q])]]]
            wide = max(450.0, run[z] - run[a])
            pairs = [(x, y) for p, x in enumerate(idx) for y in idx[p + 1 :] if 50 <= run[y] - run[x] <= wide]
            for x, y in pairs[:: len(pairs) // 3000 + 1]:
                (
                    s.append(i),
                    v.append(num[int(k[x])]),
                    n.append(num[int(k[y])]),
                    l.append(run[y] - run[x]),
                    ij.append((x, y)),
                )
        s, l = np.array(s), np.array(l)
        d = self.routed(places, v, n, l * (1 + e.detour_share) + e.detour_m)
        out = {}
        for q in np.flatnonzero(d >= routing.INFINITE):
            if s[q] not in out or l[q] < out[s[q]][3]:
                out[s[q]] = (spots[s[q]][0], *ij[q], float(l[q]))
        return list(out.values())

    # --- 4: a usable way beside it? ---------------------------------------

    def without_parallel(self, pieces):
        if not pieces:
            return []
        e, ends, lengths = self.e, [], []
        for s in pieces:
            a, z, length = self._extended(s)
            ends += [a, z]
            lengths.append(length)
        limit = np.array(lengths) * (1 + e.detour_share) + e.detour_m
        d = self.routed(
            self.places(np.array(ends), e.reach_parallel), np.arange(0, len(ends), 2), np.arange(1, len(ends), 2), limit
        )
        return [s for s, x in zip(pieces, d) if x >= routing.INFINITE]

    def _extended(self, piece):
        """First and last node of the piece with 150 m more on both ends, and its length."""
        c, i, j, _ = piece
        k, _, run = self.path(c)
        a = int(np.searchsorted(run, run[i] - self.e.margin_parallel))
        z = min(int(np.searchsorted(run, run[j] + self.e.margin_parallel)), len(k) - 1)
        return int(k[a]), int(k[z]), float(run[z] - run[a])

    # --- 5: cause ---------------------------------------------------------

    def causes(self, pieces):
        """The pieces as Stueck, with what is in the way."""
        if not pieces:
            return []
        n, f, e = self.net, self.rides, self.e
        lines = []
        for c, i, j, _ in pieces:
            k = self.path(c)[0][i : j + 1]
            lines.append(shapely.linestrings(np.stack([f.x[k], f.y[k]], 1)))
        lines = np.array(lines)
        points = shapely.points(n.x, n.y)
        line_i, near = shapely.STRtree(points).query(lines, predicate="dwithin", distance=60.0)
        away = np.full(len(n.x), np.inf)
        np.minimum.at(away, near, shapely.distance(points[near], lines[line_i]))
        nearby = np.flatnonzero(np.isfinite(away))
        loose = self._loose_graph(nearby, away)

        ends = np.array([self.path(c)[0][q] for c, i, j, _ in pieces for q in (i, j)])
        places = self.places(ends, e.reach)
        src, dst = np.arange(0, len(ends), 2), np.arange(1, len(ends), 2)
        detour = self.routed(places, src, dst, np.full(len(src), e.search_m))
        pushing = self.routed(places, src, dst, np.full(len(src), e.search_m), PUSHING)
        m = len(n.x)
        work = (np.empty(m, np.float32), np.zeros(m, np.int32))
        extra = (np.empty(m, np.float32), np.zeros(m, np.int32))
        hk, hv, prev = np.empty(400_000, np.float32), np.empty(400_000, np.int32), np.empty(m, np.int64)
        out = []
        for r, (c, i, j, l) in enumerate(pieces):
            _, arcs, end = routing._one_path(
                loose["offs"],
                loose["target"],
                loose["cost"],
                loose["reason"],
                np.zeros(m, bool),
                n.sa,
                n.sb,
                self.sfwd,
                self.sbwd,
                n.sl,
                LOOSE,
                *places,
                2 * r,
                2 * r + 1,
                np.float32(6 * l + 400),
                *work,
                r + 1,
                *extra,
                hk,
                hv,
                prev,
            )
            k, seg, _ = self.path(c)
            part = seg[i:j]
            piece = Piece(
                rides=int(f.count[part].min()),
                sure=int(self.sure[part[:-1]].min()) if len(part) > 1 else int(f.count[part].min()),
                length=l,
                detour=float(detour[r]) if detour[r] < routing.INFINITE else float("inf"),
                pushing=float(pushing[r]) if pushing[r] < routing.INFINITE else float("inf"),
                x0=float(f.x[k[i]]),
                y0=float(f.y[k[i]]),
                x1=float(f.x[k[j]]),
                y1=float(f.y[k[j]]),
                line=np.stack([f.x[k[i : j + 1]], f.y[k[i : j + 1]]], 1),
                segment=int(part[np.argmax(f.count[part])]),
            )
            a, z, lw = self._extended((c, i, j, l))
            piece.wide = (float(f.x[a]), float(f.y[a]), float(f.x[z]), float(f.y[z]), lw)
            piece.causes = self._explain(loose, arcs, int(end), places, 2 * r, l) if end != -1 else None
            piece.beside = self._beside(piece.line)
            if not piece.causes:
                mid = shapely.line_interpolate_point(shapely.linestrings(piece.line), 0.5, normalized=True)
                piece.causes = [Cause(MISSING_WAY, metres=l, x=mid.x, y=mid.y)]
            piece.total = self._both_ways(part)
            out.append(piece)
        return out

    @cached_property
    def _segment_of(self):
        return {pair: i for i, pair in enumerate(zip(self.rides.src.tolist(), self.rides.dst.tolist()))}

    def _both_ways(self, segments):
        """Rides both ways on the weakest segment of a piece."""
        f = self.rides
        against = [self._segment_of.get((int(f.dst[s]), int(f.src[s]))) for s in segments]
        return min(int(f.count[s]) + (int(f.count[g]) if g is not None else 0) for s, g in zip(segments, against))

    def _loose_graph(self, nearby, away):
        """All ways near the pieces, dearer the further from the ridden line, plus small jumps
        between ways that do not meet (same layer only, so not between a bridge and what is
        below it)."""
        n, g, e = self.net, self.g, self.e
        i, s = self.tree.query(shapely.points(n.x[nearby], n.y[nearby]), predicate="dwithin", distance=e.jump_m)
        k = nearby[i]
        m = (n.sa[s] != k) & (n.sb[s] != k)
        k, s = k[m], s[m]
        level = np.array([_level(t) for t in n.tags])
        levels = defaultdict(set)
        close = np.zeros(len(n.x), bool)
        close[nearby] = True
        for q in np.flatnonzero(close[n.sa] | close[n.sb]).tolist():
            levels[int(n.sa[q])].add(level[n.sw[q]])
            levels[int(n.sb[q])].add(level[n.sw[q]])
        m = np.array([level[n.sw[b]] in levels[a] for a, b in zip(k.tolist(), s.tolist())], bool)
        k, s = k[m], s[m]
        ax, ay = n.x[n.sa[s]], n.y[n.sa[s]]
        dx, dy = n.x[n.sb[s]] - ax, n.y[n.sb[s]] - ay
        t = np.clip(((n.x[k] - ax) * dx + (n.y[k] - ay) * dy) / np.maximum(dx * dx + dy * dy, 1e-9), 0, 1)
        gap = np.hypot(ax + t * dx - n.x[k], ay + t * dy - n.y[k])
        o = np.lexsort((gap, n.sw[s], k))
        k, s, t, gap = k[o], s[o], t[o], gap[o]
        m = np.ones(len(k), bool)
        m[1:] = (k[1:] != k[:-1]) | (n.sw[s][1:] != n.sw[s][:-1])
        k, s, t, gap = k[m], s[m], t[m], gap[m]

        source = np.repeat(np.arange(len(n.x)), np.diff(g.offs))
        far = np.where(np.isfinite(away), away, 60.0)
        keep = close[source] & close[g.target]
        # A motorway explains the rides only where they were on it, not when it runs beside them.
        keep &= ~np.isin(g.reason, (rules.MOTORWAY, rules.NO_WAY)) | ((far[source] < 15) & (far[g.target] < 15))
        b = np.flatnonzero(keep)
        factor = 1 + (far[source[b]] + far[g.target[b]]) / 20

        # A jump goes from node k to position t on segment s, and on along s to one of its ends
        # (or the other way round). What s allows counts for that rest, too.
        num = np.tile(np.arange(len(k)), 2)
        start, targets = np.tile(k, 2), np.concatenate([n.sa[s], n.sb[s]])
        rest = np.concatenate([t, 1 - t]) * np.tile(n.sl[s], 2)
        there = np.concatenate([self.sbwd[s], self.sfwd[s]])
        back = np.concatenate([self.sfwd[s], self.sbwd[s]])
        dearer = rest * (1 + (far[start] + far[targets]) / 20)
        jumps = []
        for a, z, rest_reason in ((start, targets, there), (targets, start, back)):
            m = LOOSE[rest_reason] > 0
            cost = np.tile(gap * 5 + 40, 2) + dearer * LOOSE[rest_reason]
            jumps.append((a[m], z[m], cost[m], (np.tile(gap, 2) + rest)[m], num[m], rest[m], rest_reason[m]))
        a, z, cost, real, num, rest, rest_reason = (np.concatenate(v) for v in zip(*jumps))
        src = np.concatenate([source[b], a])
        dst = np.concatenate([g.target[b], z])
        cost = np.concatenate([g.length[b] * factor, cost])
        real = np.concatenate([g.length[b], real])
        reason = np.concatenate([g.reason[b], np.full(len(a), CONNECTION, np.uint8)])
        number = np.concatenate([g.segment[b], num])
        rest = np.concatenate([np.zeros(len(b)), rest])
        rest_reason = np.concatenate([np.zeros(len(b), np.uint8), rest_reason])
        o = np.argsort(src, kind="stable")
        return {
            "offs": np.concatenate([[0], np.cumsum(np.bincount(src, minlength=len(n.x)))]).astype(np.int64),
            "target": dst[o].astype(np.int32),
            "cost": cost[o].astype(np.float32),
            "reason": reason[o],
            "number": number[o],
            "real": real[o],
            "rest": rest[o],
            "rest_reason": rest_reason[o],
            "k": k,
            "s": s,
            "t": t,
            "gap": gap,
        }

    def _beside(self, line, away=15.0):
        """Ways that run along most of the ridden line - what the map has at this spot."""
        n = self.net
        l = shapely.linestrings(line)
        s = self.tree.query(l, predicate="dwithin", distance=away)
        buf = l.buffer(away)
        inner = shapely.length(shapely.intersection(self.lines[s], buf))
        sums = defaultdict(float)
        for w, m in zip(n.sw[s].tolist(), inner.tolist()):
            sums[w] += m
        return {w: m for w, m in sums.items() if m >= min(25.0, 0.4 * l.length)}

    def _explain(self, loose, arcs, end, places, r, length):
        """The rules broken on the way through `arcs`; None if that is no short way either."""
        n = self.net
        offs, cs, ct, cd = places
        if end <= -2:  # both ends on one segment: only its direction can be in the way
            s = -2 - end
            src = next(ct[x] for x in range(offs[r], offs[r + 1]) if cs[x] == s)
            dst = next(ct[x] for x in range(offs[r + 1], offs[r + 2]) if cs[x] == s)
            reason = int(self.sfwd[s] if dst >= src else self.sbwd[s])
            if reason == rules.OPEN:
                return None
            return [
                Cause(
                    reason,
                    way=int(n.sw[s]),
                    metres=float(abs(dst - src) * n.sl[s]),
                    x=float(n.x[n.sa[s]] + n.x[n.sb[s]]) / 2,
                    y=float(n.y[n.sa[s]] + n.y[n.sb[s]]) / 2,
                )
            ]
        head = int(routing._source(loose["offs"], arcs[0])) if len(arcs) else int(end)
        out, real = [], 0.0
        for q0, q1, node, at_start in ((offs[r], offs[r + 1], head, True), (offs[r + 1], offs[r + 2], int(end), False)):
            best = None
            for x in range(q0, q1):
                s = int(cs[x])
                options = (
                    ((n.sb[s], self.sfwd[s]), (n.sa[s], self.sbwd[s]))
                    if at_start
                    else ((n.sa[s], self.sfwd[s]), (n.sb[s], self.sbwd[s]))
                )
                for k, reason in options:
                    if k != node or LOOSE[reason] <= 0:
                        continue
                    part = float((ct[x] if k == n.sa[s] else 1 - ct[x]) * n.sl[s])
                    cost = float(cd[x]) + part * float(LOOSE[reason])
                    if best is None or cost < best[0]:
                        best = (cost, int(reason), int(n.sw[s]), part, s)
            if best:
                real += best[3]
                if best[1] != rules.OPEN and best[3] > 0.5:
                    s = best[4]
                    out.append(
                        Cause(
                            best[1],
                            way=best[2],
                            metres=best[3],
                            x=float(n.x[n.sa[s]] + n.x[n.sb[s]]) / 2,
                            y=float(n.y[n.sa[s]] + n.y[n.sb[s]]) / 2,
                        )
                    )
        for a in arcs.tolist():
            reason, num = int(loose["reason"][a]), int(loose["number"][a])
            real += float(loose["real"][a])
            if reason == CONNECTION:
                k, s, t = int(loose["k"][num]), int(loose["s"][num]), float(loose["t"][num])
                zx, zy = n.x[n.sa[s]] * (1 - t) + n.x[n.sb[s]] * t, n.y[n.sa[s]] * (1 - t) + n.y[n.sb[s]] * t
                out.append(
                    Cause(
                        CONNECTION,
                        way=int(n.sw[s]),
                        node=k,
                        metres=float(loose["gap"][num]),
                        x=float(n.x[k] + zx) / 2,
                        y=float(n.y[k] + zy) / 2,
                        line=((float(n.x[k]), float(n.y[k])), (float(zx), float(zy))),
                    )
                )
                rest, rest_reason = float(loose["rest"][a]), int(loose["rest_reason"][a])
                if rest_reason != rules.OPEN and rest > 0.5:
                    x, y = float(n.x[n.sa[s]] + n.x[n.sb[s]]) / 2, float(n.y[n.sa[s]] + n.y[n.sb[s]]) / 2
                    out.append(Cause(rest_reason, way=int(n.sw[s]), metres=rest, x=x, y=y))
            elif reason != rules.OPEN:
                out.append(
                    Cause(
                        reason,
                        way=int(n.sw[num]),
                        metres=float(loose["real"][a]),
                        x=float(n.x[n.sa[num]] + n.x[n.sb[num]]) / 2,
                        y=float(n.y[n.sa[num]] + n.y[n.sb[num]]) / 2,
                    )
                )
        for k in [int(routing._source(loose["offs"], a)) for a in arcs.tolist()] + [int(end)]:
            if n.blocked[k]:
                out.append(Cause(BARRIER, node=k, x=float(n.x[k]), y=float(n.y[k])))
        if real > length * 1.4 + 80:
            return None
        return _merge_causes(out)


def _level(t):
    try:
        layer = float((t.get("layer") or "0").split(";")[0])
    except ValueError:
        layer = 0.0
    return layer * 10 + 3 * (t.get("bridge") not in (None, "no")) - 3 * (t.get("tunnel") not in (None, "no"))


def _merge_causes(causes):
    """One entry per element: metres added up, position at its longest part."""
    per = {}
    for u in causes:
        k = (u.reason, u.way, u.node)
        if k not in per:
            per[k] = Cause(u.reason, u.way, u.node, 0.0, u.x, u.y, u.line)
            per[k]._longest = -1.0
        alt = per[k]
        alt.metres += u.metres
        if u.metres > alt._longest:
            alt._longest, alt.x, alt.y, alt.line = u.metres, u.x, u.y, u.line
    return list(per.values())


# --- 6: merge ---------------------------------------------------------------


def group_pieces(pieces, net: Network):
    """Pieces that share a cause belong to one finding: [[Piece, ...], ...]."""
    parent = list(range(len(pieces)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    seen = {}
    for i, s in enumerate(pieces):
        for u in s.causes:
            keys = []
            if u.way >= 0:
                # A long way can break two routes far apart; those stay two findings.
                keys.append((u.reason, "way", u.way, round(u.x / 150), round(u.y / 150)))
            if u.node >= 0:
                keys.append((u.reason, "node", u.node))
            for k in keys:
                parent[root(i)] = root(seen.setdefault(k, i))
    # Both directions of a hole in the map share no element, only the place.
    for reason, reach in ((MISSING_WAY, 40.0), (CONNECTION, 15.0)):
        spots = [(i, u.x, u.y) for i, s in enumerate(pieces) for u in s.causes if u.reason == reason]
        if spots:
            points = shapely.points([spot[1:] for spot in spots])
            for a, b in shapely.STRtree(points).query(points, predicate="dwithin", distance=reach).T.tolist():
                parent[root(spots[a][0])] = root(spots[b][0])
    groups = defaultdict(list)
    for i, s in enumerate(pieces):
        groups[root(i)].append(s)
    return list(groups.values())


def find(net: Network, rides: Rides, area=None, e: Settings = Settings()):
    """All findings of an area: groups of pieces, and some numbers about the run."""
    search = Search(net, rides, area, e)
    pieces = search.narrow_down(search.failed())
    remaining = search.without_parallel(pieces)
    groups = group_pieces(search.causes(remaining), net)
    return groups, {**search.stats, "pieces": len(pieces), "without_parallel": len(remaining), "findings": len(groups)}
