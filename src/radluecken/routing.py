"""Shortest paths on the network, compiled with numba.

A place is not a node but a handful of candidates: the nearest point on every usable way
within reach. That makes the test tolerant of what changed on the map since the rides -
a road redrawn as two carriageways, a cycleway now mapped beside it.
"""

from __future__ import annotations

import numba as nb
import numpy as np

INFINITE = np.float32(1e9)


@nb.njit(cache=True)
def _push(hk, hv, n, k, v):
    i = n
    while i > 0:
        p = (i - 1) >> 1
        if hk[p] <= k:
            break
        hk[i] = hk[p]
        hv[i] = hv[p]
        i = p
    hk[i] = k
    hv[i] = v
    return n + 1


@nb.njit(cache=True)
def _pop(hk, hv, n):
    k0, v0 = hk[0], hv[0]
    n -= 1
    k, v = hk[n], hv[n]
    i = 0
    while True:
        c = 2 * i + 1
        if c >= n:
            break
        if c + 1 < n and hk[c + 1] < hk[c]:
            c += 1
        if hk[c] >= k:
            break
        hk[i] = hk[c]
        hv[i] = hv[c]
        i = c
    hk[i] = k
    hv[i] = v
    return k0, v0, n


@nb.njit(cache=True)
def _search(
    offs,
    target,
    length,
    reason,
    blocked,
    sa,
    sb,
    sfwd,
    sbwd,
    sl,
    factor,
    cand_seg,
    cand_pos,
    cand_dist,
    qa,
    qe,
    za,
    ze,
    limit,
    dist,
    mark,
    turn,
    extra,
    extra_mark,
    hk,
    hv,
    prev,
):
    """Cheapest way from one place to another, INFINITE beyond `limit`.

    Candidates of the start are qa:qe, those of the destination za:ze in (ks, kt, kd):
    segment, position on it (0..1) and distance to it. `factor` turns a reason into a cost
    factor; 0 means closed. Returns (cost, last node), or -2 - segment in place of the node
    when both places lie on one segment and nothing beats going straight along it.
    """
    best = INFINITE
    end = -1
    n = 0
    for j in range(za, ze):
        s = cand_seg[j]
        if factor[sfwd[s]] > 0:
            c = cand_dist[j] + cand_pos[j] * sl[s] * factor[sfwd[s]]
            u = sa[s]
            if extra_mark[u] != turn or c < extra[u]:
                extra[u] = c
                extra_mark[u] = turn
        if factor[sbwd[s]] > 0:
            c = cand_dist[j] + (1 - cand_pos[j]) * sl[s] * factor[sbwd[s]]
            u = sb[s]
            if extra_mark[u] != turn or c < extra[u]:
                extra[u] = c
                extra_mark[u] = turn
        for i in range(qa, qe):  # both on the same segment
            if cand_seg[i] == s:
                f = factor[sfwd[s]] if cand_pos[j] >= cand_pos[i] else factor[sbwd[s]]
                c = cand_dist[i] + cand_dist[j] + abs(cand_pos[j] - cand_pos[i]) * sl[s] * f
                if f > 0 and c < best:
                    best = c
                    end = -2 - s
    for i in range(qa, qe):
        s = cand_seg[i]
        if factor[sfwd[s]] > 0:
            c = cand_dist[i] + (1 - cand_pos[i]) * sl[s] * factor[sfwd[s]]
            u = sb[s]
            if mark[u] != turn or c < dist[u]:
                mark[u] = turn
                dist[u] = c
                prev[u] = -1
                n = _push(hk, hv, n, c, u)
        if factor[sbwd[s]] > 0:
            c = cand_dist[i] + cand_pos[i] * sl[s] * factor[sbwd[s]]
            u = sa[s]
            if mark[u] != turn or c < dist[u]:
                mark[u] = turn
                dist[u] = c
                prev[u] = -1
                n = _push(hk, hv, n, c, u)
    room = len(hk) - 64
    while n > 0:
        d, u, n = _pop(hk, hv, n)
        if d > limit or d >= best:
            break
        if d > dist[u]:
            continue
        if extra_mark[u] == turn and d + extra[u] < best:
            best = d + extra[u]
            end = u
        if blocked[u] and factor[0] == 1 and factor[4] == 0:
            continue
        for a in range(offs[u], offs[u + 1]):
            f = factor[reason[a]]
            if f <= 0:
                continue
            w = target[a]
            c = d + length[a] * f
            if (mark[w] != turn or c < dist[w]) and c <= limit:
                mark[w] = turn
                dist[w] = c
                prev[w] = a
                if n < room:
                    n = _push(hk, hv, n, c, w)
    if best > limit:
        return INFINITE, -1
    return best, end


@nb.njit(parallel=True, cache=True)
def distances(
    offs,
    target,
    length,
    reason,
    blocked,
    sa,
    sb,
    sfwd,
    sbwd,
    sl,
    factor,
    cand_offs,
    cand_seg,
    cand_pos,
    cand_dist,
    src,
    dst,
    limit,
    chunks=8,
):
    """Distance for every pair of places (von[i], nach[i]), INFINITE beyond grenze[i]."""
    m = len(src)
    out = np.full(m, INFINITE, np.float32)
    n = len(offs) - 1
    for t in nb.prange(chunks):
        dist = np.empty(n, np.float32)
        mark = np.zeros(n, np.int32)
        extra = np.empty(n, np.float32)
        extra_mark = np.zeros(n, np.int32)
        prev = np.empty(n, np.int64)
        hk = np.empty(400_000, np.float32)
        hv = np.empty(400_000, np.int32)
        for i in range(t * m // chunks, (t + 1) * m // chunks):
            out[i] = _search(
                offs,
                target,
                length,
                reason,
                blocked,
                sa,
                sb,
                sfwd,
                sbwd,
                sl,
                factor,
                cand_seg,
                cand_pos,
                cand_dist,
                cand_offs[src[i]],
                cand_offs[src[i] + 1],
                cand_offs[dst[i]],
                cand_offs[dst[i] + 1],
                limit[i],
                dist,
                mark,
                i + 1,
                extra,
                extra_mark,
                hk,
                hv,
                prev,
            )[0]
    return out


@nb.njit(cache=True)
def one_path(
    offs,
    target,
    length,
    reason,
    blocked,
    sa,
    sb,
    sfwd,
    sbwd,
    sl,
    factor,
    cand_offs,
    cand_seg,
    cand_pos,
    cand_dist,
    src,
    dst,
    limit,
):
    """The cheapest way itself: (cost, arcs from start to destination)."""
    n = len(offs) - 1
    dist = np.empty(n, np.float32)
    mark = np.zeros(n, np.int32)
    extra = np.empty(n, np.float32)
    extra_mark = np.zeros(n, np.int32)
    prev = np.empty(n, np.int64)
    hk = np.empty(400_000, np.float32)
    hv = np.empty(400_000, np.int32)
    return _one_path(
        offs,
        target,
        length,
        reason,
        blocked,
        sa,
        sb,
        sfwd,
        sbwd,
        sl,
        factor,
        cand_offs,
        cand_seg,
        cand_pos,
        cand_dist,
        src,
        dst,
        limit,
        dist,
        mark,
        1,
        extra,
        extra_mark,
        hk,
        hv,
        prev,
    )


@nb.njit(cache=True)
def _one_path(
    offs,
    target,
    length,
    reason,
    blocked,
    sa,
    sb,
    sfwd,
    sbwd,
    sl,
    factor,
    cand_offs,
    cand_seg,
    cand_pos,
    cand_dist,
    src,
    dst,
    limit,
    dist,
    mark,
    turn,
    extra,
    extra_mark,
    hk,
    hv,
    prev,
):
    best, end = _search(
        offs,
        target,
        length,
        reason,
        blocked,
        sa,
        sb,
        sfwd,
        sbwd,
        sl,
        factor,
        cand_seg,
        cand_pos,
        cand_dist,
        cand_offs[src],
        cand_offs[src + 1],
        cand_offs[dst],
        cand_offs[dst + 1],
        limit,
        dist,
        mark,
        turn,
        extra,
        extra_mark,
        hk,
        hv,
        prev,
    )
    arcs = [np.int64(-1) for _ in range(0)]
    if end < 0:
        return best, np.empty(0, np.int64), np.int64(end)
    u = end
    while prev[u] >= 0:
        a = prev[u]
        arcs.append(a)
        u = _source(offs, a)
    return best, np.array(arcs[::-1], dtype=np.int64), np.int64(end)


@nb.njit(cache=True)
def _source(offs, a):
    """The node an arc starts at."""
    lo, hi = 0, len(offs) - 1
    while hi - lo > 1:
        m = (lo + hi) >> 1
        if offs[m] <= a:
            lo = m
        else:
            hi = m
    return lo
