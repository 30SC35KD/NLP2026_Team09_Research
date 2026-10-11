"""Metrics helpers: clustered bootstrap CIs, Wilson intervals, rate summaries.

Confidence intervals are computed with a *cluster* bootstrap keyed on the
original theorem (``group_id``), because one correct proof can be mutated into
several samples; treating those as independent would understate the variance.
"""
from __future__ import annotations

import math
import random
from collections import defaultdict
from typing import Callable, Iterable, Sequence


def clusters_from_groups(rows: Sequence[dict], key: str = "group_id") -> list[list[int]]:
    buckets: dict[str, list[int]] = defaultdict(list)
    for i, r in enumerate(rows):
        buckets[str(r.get(key))].append(i)
    return list(buckets.values())


def clustered_bootstrap_ci(
    rows: Sequence[dict],
    predicate: Callable[[dict], bool],
    *,
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int = 20261009,
    group_key: str = "group_id",
) -> dict:
    """Percentile bootstrap CI of a rate, resampling whole theorem groups.

    The predicate is evaluated **once per row**; each bootstrap replicate then
    only sums pre-computed 0/1 values, which keeps the cost at
    O(n_boot * n) integer operations instead of O(n_boot * n) Python calls.
    """
    n = len(rows)
    if n == 0:
        return {"n": 0, "point": None, "lo": None, "hi": None, "n_clusters": 0}
    flags = [1 if predicate(r) else 0 for r in rows]
    point = sum(flags) / n

    buckets: dict[str, list[int]] = defaultdict(list)
    for i, r in enumerate(rows):
        buckets[str(r.get(group_key))].append(i)
    # flatten clusters into (starts, flat_indices, flat_flags) arrays
    starts = []
    flat_idx: list[int] = []
    flat_flag: list[int] = []
    for idxs in buckets.values():
        starts.append(len(flat_idx))
        for i in idxs:
            flat_idx.append(i)
            flat_flag.append(flags[i])
    starts.append(len(flat_idx))
    m = len(starts) - 1
    if m == 0:
        return {"n": n, "point": point, "lo": None, "hi": None, "n_clusters": 0}

    rng = random.Random(seed)
    stats: list[float] = []
    for _ in range(n_boot):
        num = 0
        den = 0
        for _ in range(m):
            c = rng.randrange(m)
            for j in range(starts[c], starts[c + 1]):
                num += flat_flag[j]
                den += 1
        if den:
            stats.append(num / den)
    stats.sort()
    if not stats:
        return {"n": n, "point": point, "lo": None, "hi": None, "n_clusters": m}
    lo = stats[int((alpha / 2) * len(stats))]
    hi = stats[min(len(stats) - 1, int((1 - alpha / 2) * len(stats)))]
    return {
        "n": n,
        "point": point,
        "lo": lo,
        "hi": hi,
        "n_clusters": m,
        "n_boot": n_boot,
    }


def wilson_ci(k: int, n: int, z: float = 1.959963985) -> tuple[float | None, float | None]:
    if n == 0:
        return None, None
    p = k / n
    d = 1 + z * z / n
    center = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, center - half), min(1.0, center + half)


def rate_block(
    rows: Sequence[dict],
    predicate: Callable[[dict], bool],
    *,
    n_boot: int = 2000,
    seed: int = 20261009,
) -> dict:
    n = len(rows)
    k = sum(1 for r in rows if predicate(r))
    wlo, whi = wilson_ci(k, n)
    ci = clustered_bootstrap_ci(rows, predicate, n_boot=n_boot, seed=seed)
    return {
        "n": n,
        "k": k,
        "rate": (k / n) if n else None,
        "wilson_lo": wlo,
        "wilson_hi": whi,
        "boot_lo": ci["lo"],
        "boot_hi": ci["hi"],
        "n_clusters": ci["n_clusters"],
    }


def percentile(values: Sequence[float], q: float) -> float | None:
    if not values:
        return None
    vs = sorted(values)
    if len(vs) == 1:
        return float(vs[0])
    pos = q * (len(vs) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(vs[lo])
    return float(vs[lo] + (vs[hi] - vs[lo]) * (pos - lo))


def describe_numeric(values: Sequence[float]) -> dict:
    if not values:
        return {"n": 0}
    vs = [float(v) for v in values]
    return {
        "n": len(vs),
        "mean": sum(vs) / len(vs),
        "p50": percentile(vs, 0.50),
        "p90": percentile(vs, 0.90),
        "p95": percentile(vs, 0.95),
        "max": max(vs),
        "min": min(vs),
    }


def group_counts(rows: Sequence[dict], key: str) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for r in rows:
        out[str(r.get(key))] += 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def histogram(values: Iterable[int], cap: int = 11) -> dict[str, int]:
    h: dict[str, int] = defaultdict(int)
    for v in values:
        if v is None:
            h["None"] += 1
        elif v >= cap:
            h[f">={cap}"] += 1
        else:
            h[str(v)] += 1
    return dict(sorted(h.items(), key=lambda kv: (kv[0] == "None", _num(kv[0]))))


def _num(s: str) -> float:
    try:
        return float(s)
    except ValueError:
        return 1e9
