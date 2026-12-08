"""Primitive indicators. Every function is causal: output[i] uses only
input[0..i]. Verified by tests/test_causality.py.
"""
from __future__ import annotations
import numpy as np
import pandas as pd


def ema(x: pd.Series, n: int) -> pd.Series:
    return x.ewm(span=n, adjust=False, min_periods=n).mean()


def rma(x: pd.Series, n: int) -> pd.Series:
    """Wilder's smoothing (alpha = 1/n), as used by ATR/RSI/ADX."""
    return x.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    pc = df.close.shift(1)
    return pd.concat([df.high - df.low, (df.high - pc).abs(),
                      (df.low - pc).abs()], axis=1).max(axis=1)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    return rma(true_range(df), n)


def rsi(x: pd.Series, n: int = 14) -> pd.Series:
    d = x.diff()
    rs = rma(d.clip(lower=0), n) / rma((-d).clip(lower=0), n).replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def adx(df: pd.DataFrame, n: int = 14) -> pd.DataFrame:
    up, dn = df.high.diff(), -df.low.diff()
    plus = np.where((up > dn) & (up > 0), up, 0.0)
    minus = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = rma(true_range(df), n)
    pdi = 100 * rma(pd.Series(plus, index=df.index), n) / tr
    mdi = 100 * rma(pd.Series(minus, index=df.index), n) / tr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return pd.DataFrame({"plus_di": pdi, "minus_di": mdi, "adx": rma(dx, n)})


def session_vwap(df: pd.DataFrame, anchor: pd.Series) -> pd.Series:
    """VWAP reset whenever `anchor` flips True. Falls back to typical-price
    equal weighting when volume is absent."""
    tp = (df.high + df.low + df.close) / 3.0
    v = df.volume.fillna(1.0).replace(0, 1.0)
    grp = anchor.cumsum()
    return (tp * v).groupby(grp).cumsum() / v.groupby(grp).cumsum()


def fractal_pivots(df: pd.DataFrame, k: int = 2):
    """Williams fractals.

    Returns (is_high, is_low) booleans stamped at the bar where the pivot
    is CONFIRMED, i.e. k bars after the pivot itself. The pivot's own
    index/price is recoverable with `.shift(-k)` on the price series, but
    never use the unshifted form in a signal - that is look-ahead.
    """
    h, l = df.high, df.low
    hi = pd.Series(True, index=df.index)
    lo = pd.Series(True, index=df.index)
    for j in range(1, k + 1):
        hi &= (h > h.shift(j)) & (h > h.shift(-j))
        lo &= (l < l.shift(j)) & (l < l.shift(-j))
    return hi.shift(k).fillna(False), lo.shift(k).fillna(False)


def swing_series(df: pd.DataFrame, k: int = 2):
    """Confirmed swing highs/lows as step series.

    swing_high[i] = price of the most recent swing high KNOWN at bar i.
    sh_idx[i]     = integer bar position of that swing's own bar.
    """
    hi_conf, lo_conf = fractal_pivots(df, k)
    n = len(df)
    pos = np.arange(n)
    h, l = df.high.to_numpy(), df.low.to_numpy()

    sh = np.where(hi_conf.to_numpy(), np.r_[np.full(k, np.nan), h[:-k]] if k else h,
                  np.nan)
    sl = np.where(lo_conf.to_numpy(), np.r_[np.full(k, np.nan), l[:-k]] if k else l,
                  np.nan)
    shi = np.where(hi_conf.to_numpy(), pos - k, np.nan)
    sli = np.where(lo_conf.to_numpy(), pos - k, np.nan)

    f = lambda a: pd.Series(a, index=df.index).ffill()
    return f(sh), f(sl), f(shi), f(sli)


def displacement(df: pd.DataFrame, atr_s: pd.Series, mult: float = 1.6
                 ) -> pd.Series:
    """A bar whose body alone exceeds `mult` x ATR and closes in its top/bottom
    third: an energetic, one-sided move. +1 up, -1 down, 0 none."""
    body = df.close - df.open
    rng = (df.high - df.low).replace(0, np.nan)
    strong = body.abs() > mult * atr_s
    pos_close = (df.close - df.low) / rng
    up = strong & (body > 0) & (pos_close > 0.66)
    dn = strong & (body < 0) & (pos_close < 0.34)
    return pd.Series(np.select([up, dn], [1, -1], 0), index=df.index)
