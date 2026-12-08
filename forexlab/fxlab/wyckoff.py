"""Wyckoff schematics + Volume Spread Analysis.

Implemented events (all causal, all stamped on the confirming bar):

  range_active   price has been contained in a horizontal band for >= `min_bars`
  spring         wick below the band low, close back inside  (bullish Phase C)
  upthrust/UTAD  wick above the band high, close back inside (bearish Phase C)
  sos / sow      wide-spread, high-volume close OUT of the band (Phase D)
  lps / lpsy     the retest after SOS/SOW that holds (the actual entry)
  no_supply      narrow down-bar on below-average volume inside a range
  no_demand      narrow up-bar on below-average volume inside a range
  stopping_vol   climactic volume with the close rejected off the extreme

Wyckoff is about *effort versus result*: large volume producing a small
price result means the move is being absorbed. That ratio is the
`effort_result` column.
"""
from __future__ import annotations
import numpy as np
import pandas as pd

from .indicators import atr as _atr


def analyze(df: pd.DataFrame, lookback: int = 20, min_bars: int = 12,
            width_atr: float = 4.0, atr_s: pd.Series | None = None
            ) -> pd.DataFrame:
    a = (atr_s if atr_s is not None else _atr(df, 14))
    n = len(df)
    h, l, c, o = (df[x].to_numpy() for x in ("high", "low", "close", "open"))
    v = (df.volume.ffill().bfill().fillna(1.0).to_numpy()
         if df.volume.notna().any() else np.ones(n))
    av = a.to_numpy()

    # Rolling band over the PRIOR `lookback` bars (shifted: excludes self).
    band_hi = pd.Series(h).rolling(lookback).max().shift(1).to_numpy()
    band_lo = pd.Series(l).rolling(lookback).min().shift(1).to_numpy()
    width = band_hi - band_lo
    vol_ma = pd.Series(v).rolling(lookback).mean().shift(1).to_numpy()
    spread = h - l
    spread_ma = pd.Series(spread).rolling(lookback).mean().shift(1).to_numpy()

    # A band is a *range* only if it is narrow relative to volatility and the
    # price has not been trending through it.
    with np.errstate(invalid="ignore"):
        rng_active = (width < width_atr * av) & np.isfinite(width)
        pos_in_band = (c - band_lo) / np.where(width > 0, width, np.nan)

    wick_dn = (l < band_lo) & (c > band_lo)
    wick_up = (h > band_hi) & (c < band_hi)
    hi_vol = v > 1.5 * vol_ma
    lo_vol = v < 0.7 * vol_ma
    wide = spread > 1.5 * spread_ma
    narrow = spread < 0.7 * spread_ma
    up_bar, dn_bar = c > o, c < o

    spring = rng_active & wick_dn & up_bar
    upthrust = rng_active & wick_up & dn_bar
    sos = rng_active & wide & hi_vol & (c > band_hi)
    sow = rng_active & wide & hi_vol & (c < band_lo)
    no_supply = rng_active & narrow & lo_vol & dn_bar
    no_demand = rng_active & narrow & lo_vol & up_bar

    close_pos = np.where(spread > 0, (c - l) / np.where(spread > 0, spread, 1), 0.5)
    stopping = hi_vol & wide & (close_pos > 0.65) & dn_bar
    buying_climax = hi_vol & wide & (close_pos < 0.35) & up_bar

    # effort vs result: volume per unit of ATR-normalised progress.
    progress = np.abs(c - o) / np.where(av > 0, av, np.nan)
    effort_result = (v / np.where(vol_ma > 0, vol_ma, np.nan)) / \
        np.where(progress > 0.05, progress, 0.05)

    out = pd.DataFrame({
        "band_hi": band_hi, "band_lo": band_lo, "range_active": rng_active,
        "pos_in_band": pos_in_band,
        "spring": spring, "upthrust": upthrust, "sos": sos, "sow": sow,
        "no_supply": no_supply, "no_demand": no_demand,
        "stopping_vol": stopping, "buying_climax": buying_climax,
        "effort_result": effort_result,
    }, index=df.index)

    # LPS / LPSY: the first pullback after SOS/SOW that holds the broken edge.
    out["lps"] = _retest(out["sos"].to_numpy(), band_hi, l, c, bullish=True)
    out["lpsy"] = _retest(out["sow"].to_numpy(), band_lo, h, c, bullish=False)

    # Composite Wyckoff bias: +1 accumulation (long), -1 distribution (short).
    bias = np.zeros(n, np.int8)
    bias[(spring | out["lps"].to_numpy() | no_supply | stopping).astype(bool)] = 1
    bias[(upthrust | out["lpsy"].to_numpy() | no_demand | buying_climax
          ).astype(bool)] = -1
    out["bias"] = bias
    return out


def _retest(trigger: np.ndarray, edge: np.ndarray, probe: np.ndarray,
            c: np.ndarray, bullish: bool, window: int = 20) -> np.ndarray:
    """First bar within `window` after a trigger that retests `edge` and holds."""
    n = len(trigger)
    out = np.zeros(n, bool)
    armed_until = -1
    armed_edge = np.nan
    for i in range(n):
        if armed_until >= i and np.isfinite(armed_edge):
            if bullish and probe[i] <= armed_edge and c[i] > armed_edge:
                out[i] = True; armed_until = -1
            elif not bullish and probe[i] >= armed_edge and c[i] < armed_edge:
                out[i] = True; armed_until = -1
        if trigger[i]:
            armed_until = i + window
            armed_edge = edge[i]
    return out
