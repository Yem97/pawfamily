"""Cross-market context: DXY / USD-strength gating and divergence.

Why this matters for these five symbols specifically: EURUSD, GBPUSD,
USDJPY and USDCAD share one leg - the dollar. Treating them as four
independent strategies silently quadruples dollar exposure. Two things
are computed here:

1. A USD bias (+1 strengthening / -1 weakening / 0 unclear) from DXY's
   own structure plus a synthetic USD index built from the majors.
   A trade is only taken when the pair's direction agrees with it.
2. Correlation-aware exposure, so four correlated longs are not sized
   as if they were four independent bets.
"""
from __future__ import annotations
import numpy as np
import pandas as pd

from .data import align_to
from .instruments import USD_SIDE
from .indicators import ema, atr as _atr
from . import structure as St

USD_LEGS = {"EURUSD": -1, "GBPUSD": -1, "USDJPY": +1, "USDCAD": +1}


def usd_index(frames: dict[str, pd.DataFrame]) -> pd.Series:
    """Equal-weight USD index from whichever majors are present.

    Built in log-return space so the legs are additive, then cumulated.
    Available even when no DXY feed exists.
    """
    legs = []
    for sym, sign in USD_LEGS.items():
        if sym in frames:
            legs.append(sign * np.log(frames[sym]["close"]).diff())
    if not legs:
        raise ValueError("need at least one USD major to build a USD index")
    r = pd.concat(legs, axis=1).mean(axis=1)
    return 100.0 * np.exp(r.fillna(0).cumsum())


def usd_bias(dxy: pd.DataFrame | None, usd_idx: pd.Series,
             roc_len: int = 24, ema_fast: int = 12, ema_slow: int = 48,
             min_roc_bp: float = 8.0) -> pd.DataFrame:
    """Dollar regime, from DXY when available and the synthetic index always.

    `min_roc_bp` is a deadband in basis points: inside it the dollar is
    treated as directionless and no USD-aligned gate is applied, instead
    of forcing a coin-flip call.
    """
    src = dxy["close"] if dxy is not None else usd_idx
    roc = 1e4 * (np.log(src) - np.log(src.shift(roc_len)))
    ef, es = ema(src, ema_fast), ema(src, ema_slow)
    trend = np.sign(ef - es).fillna(0)

    bias = np.where(roc > min_roc_bp, 1, np.where(roc < -min_roc_bp, -1, 0))
    # Require momentum and the EMA stack to agree, else call it unclear.
    bias = np.where(bias == trend.to_numpy(), bias, 0).astype(np.int8)

    # Confirmation from the synthetic index (catches a stale/holiday DXY feed).
    roc2 = 1e4 * (np.log(usd_idx) - np.log(usd_idx.shift(roc_len)))
    agree = np.sign(roc2).fillna(0).to_numpy() == bias

    out = pd.DataFrame({"usd_bias": bias, "usd_roc_bp": roc,
                        "usd_idx_roc_bp": roc2, "confirmed": agree},
                       index=src.index)
    out["usd_bias_confirmed"] = np.where(agree, bias, 0).astype(np.int8)
    return out


def gate(symbol: str, side: int, usd_bias_value: int,
         strict: bool = False) -> bool:
    """Does `side` on `symbol` agree with the dollar?

    EURUSD/GBPUSD: USD is the QUOTE, so a long needs a weak dollar.
    USDJPY/USDCAD: USD is the BASE, so a long needs a strong dollar.
    `strict=False` lets an unclear dollar (0) pass; strict=True demands
    explicit agreement.
    """
    if symbol not in USD_SIDE:
        return True
    needed = -side if USD_SIDE[symbol] == "quote" else side
    if usd_bias_value == 0:
        return not strict
    return usd_bias_value == needed


def divergence(pair: pd.DataFrame, dxy: pd.DataFrame, lookback: int = 20
               ) -> pd.Series:
    """+1 bullish divergence, -1 bearish, 0 none.

    Bearish: the pair posts a new `lookback` high while the inverse-correlated
    dollar fails to post the matching new low - the move is not being
    confirmed by the dollar and tends to fail.
    """
    p_hi = pair.close.rolling(lookback).max()
    p_lo = pair.close.rolling(lookback).min()
    d_hi = dxy.close.rolling(lookback).max()
    d_lo = dxy.close.rolling(lookback).min()
    new_p_hi = pair.close >= p_hi.shift(1)
    new_p_lo = pair.close <= p_lo.shift(1)
    new_d_lo = dxy.close <= d_lo.shift(1)
    new_d_hi = dxy.close >= d_hi.shift(1)
    bear = new_p_hi & ~new_d_lo
    bull = new_p_lo & ~new_d_hi
    return pd.Series(np.select([bull, bear], [1, -1], 0), index=pair.index)


def exposure_matrix(frames: dict[str, pd.DataFrame], window: int = 500
                    ) -> pd.DataFrame:
    """Trailing correlation of returns between tradable symbols."""
    rets = {k: np.log(v.close).diff() for k, v in frames.items()
            if k in USD_LEGS}
    return pd.DataFrame(rets).rolling(window).corr()
