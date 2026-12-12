"""Indicadores en Python puro (sin numpy)."""
from typing import List, Sequence


def clip(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def median(xs: Sequence[float]) -> float:
    s = sorted(xs)
    n = len(s)
    if n == 0:
        return 0.0
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def true_ranges(highs, lows, closes) -> List[float]:
    out = [highs[0] - lows[0]]
    for i in range(1, len(closes)):
        out.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    return out


def rolling_mean(xs: Sequence[float], n: int) -> List[float]:
    """Media móvil; el elemento i usa xs[i-n+1..i] (None-safe: empieza en n-1)."""
    out: List[float] = []
    s = 0.0
    for i, x in enumerate(xs):
        s += x
        if i >= n:
            s -= xs[i - n]
        if i >= n - 1:
            out.append(s / n)
    return out


def pct_rank(series: Sequence[float], value: float) -> float:
    """Percentil (0-100) de `value` dentro de `series`."""
    if not series:
        return 50.0
    below = sum(1 for x in series if x <= value)
    return 100.0 * below / len(series)


def ema_series(xs: Sequence[float], n: int) -> List[float]:
    if not xs:
        return []
    k = 2.0 / (n + 1)
    out = [xs[0]]
    for x in xs[1:]:
        out.append(x * k + out[-1] * (1 - k))
    return out
