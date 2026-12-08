"""Market structure: swings, BOS/CHoCH, trend state, liquidity pools.

This is the Dow-theory / ICT skeleton the rest of the system hangs on.
The state machine is an explicit forward loop because the trend label at
bar i depends on the whole path up to i - there is no honest vectorised
shortcut, and the loop makes the no-look-ahead property obvious.

Conventions
-----------
A swing is only usable once CONFIRMED (k bars have closed beyond it).
A break is only a break on a CLOSE beyond the level, not a wick through
it - a wick through a confirmed high with a close back below is a
liquidity sweep, which is tracked separately and is often the opposite
signal.
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np
import pandas as pd

from .indicators import fractal_pivots

BULL, BEAR, NEUTRAL = 1, -1, 0


@dataclass
class StructureResult:
    trend: pd.Series          # +1 bull / -1 bear / 0 undecided
    bos: pd.Series            # +1 bullish BOS, -1 bearish BOS, 0 none
    choch: pd.Series          # +1 bullish CHoCH, -1 bearish CHoCH
    sweep: pd.Series          # +1 high swept (bearish), -1 low swept (bullish)
    swing_high: pd.Series     # last confirmed swing high price known at i
    swing_low: pd.Series
    swing_high_pos: pd.Series # bar position of that swing
    swing_low_pos: pd.Series
    leg_high: pd.Series       # current impulse leg extremes, for premium/discount
    leg_low: pd.Series

    def frame(self) -> pd.DataFrame:
        return pd.DataFrame({k: getattr(self, k) for k in self.__dataclass_fields__})


def analyze(df: pd.DataFrame, k: int = 2, sweep_atr: pd.Series | None = None
            ) -> StructureResult:
    hi_conf, lo_conf = fractal_pivots(df, k)
    n = len(df)
    o = df.open.to_numpy(); h = df.high.to_numpy()
    l = df.low.to_numpy();  c = df.close.to_numpy()
    hc = hi_conf.to_numpy(); lc = lo_conf.to_numpy()

    trend = np.zeros(n, np.int8)
    bos = np.zeros(n, np.int8)
    choch = np.zeros(n, np.int8)
    sweep = np.zeros(n, np.int8)
    sh_p = np.full(n, np.nan); sl_p = np.full(n, np.nan)
    sh_i = np.full(n, np.nan); sl_i = np.full(n, np.nan)
    lg_h = np.full(n, np.nan); lg_l = np.full(n, np.nan)

    # live state
    t = NEUTRAL
    cur_sh = np.nan; cur_sl = np.nan          # confirmed swing levels
    cur_sh_i = -1;   cur_sl_i = -1
    # the swing that is still "unbroken" and therefore the active target
    leg_hi = np.nan; leg_lo = np.nan

    for i in range(n):
        # ---- 1. register any swing confirmed by THIS bar -------------------
        if hc[i]:
            p = h[i - k]
            if np.isnan(cur_sh) or i - k > cur_sh_i:
                cur_sh, cur_sh_i = p, i - k
        if lc[i]:
            p = l[i - k]
            if np.isnan(cur_sl) or i - k > cur_sl_i:
                cur_sl, cur_sl_i = p, i - k

        # ---- 2. sweep: wick beyond a confirmed level, close back inside ----
        if not np.isnan(cur_sh) and h[i] > cur_sh and c[i] < cur_sh:
            sweep[i] = 1
        if not np.isnan(cur_sl) and l[i] < cur_sl and c[i] > cur_sl:
            sweep[i] = -1 if sweep[i] == 0 else sweep[i]

        # ---- 3. break of structure on a CLOSE ------------------------------
        broke_up = (not np.isnan(cur_sh)) and c[i] > cur_sh
        broke_dn = (not np.isnan(cur_sl)) and c[i] < cur_sl

        if broke_up and broke_dn:
            # Both sides taken in one bar: direction of the close decides,
            # but it is noise - flag neither and leave the trend alone.
            broke_up = broke_dn = False

        if broke_up:
            if t == BEAR:
                choch[i] = 1
            else:
                bos[i] = 1
            t = BULL
            leg_lo = cur_sl           # the low that held becomes the leg base
            leg_hi = h[i]
            cur_sh = np.nan; cur_sh_i = -1    # level consumed
        elif broke_dn:
            if t == BULL:
                choch[i] = -1
            else:
                bos[i] = -1
            t = BEAR
            leg_hi = cur_sh
            leg_lo = l[i]
            cur_sl = np.nan; cur_sl_i = -1

        # ---- 4. extend the live leg ---------------------------------------
        if t == BULL:
            leg_hi = h[i] if np.isnan(leg_hi) else max(leg_hi, h[i])
        elif t == BEAR:
            leg_lo = l[i] if np.isnan(leg_lo) else min(leg_lo, l[i])

        trend[i] = t
        sh_p[i], sl_p[i] = cur_sh, cur_sl
        sh_i[i], sl_i[i] = cur_sh_i, cur_sl_i
        lg_h[i], lg_l[i] = leg_hi, leg_lo

    S = lambda a: pd.Series(a, index=df.index)
    return StructureResult(S(trend), S(bos), S(choch), S(sweep),
                           S(sh_p), S(sl_p), S(sh_i), S(sl_i), S(lg_h), S(lg_l))


def equal_levels(df: pd.DataFrame, k: int = 2, tol_atr: float = 0.15,
                 atr_s: pd.Series | None = None, lookback: int = 40
                 ) -> pd.DataFrame:
    """Equal highs / equal lows - clustered resting liquidity.

    Two confirmed swing highs within `tol_atr` x ATR of each other form a
    double-top liquidity pool. Stamped on the bar that confirms the second.
    """
    from .indicators import atr as _atr
    a = atr_s if atr_s is not None else _atr(df, 14)
    hi_conf, lo_conf = fractal_pivots(df, k)
    n = len(df)
    h, l = df.high.to_numpy(), df.low.to_numpy()
    tol = (tol_atr * a).to_numpy()

    eqh = np.zeros(n, bool); eql = np.zeros(n, bool)
    eqh_lvl = np.full(n, np.nan); eql_lvl = np.full(n, np.nan)
    hs: list[tuple[int, float]] = []
    ls: list[tuple[int, float]] = []
    hcn, lcn = hi_conf.to_numpy(), lo_conf.to_numpy()

    for i in range(n):
        if hcn[i]:
            p = h[i - k]
            for j, pj in reversed(hs):
                if i - j > lookback:
                    break
                if abs(pj - p) <= tol[i]:
                    eqh[i] = True; eqh_lvl[i] = max(p, pj); break
            hs.append((i - k, p))
        if lcn[i]:
            p = l[i - k]
            for j, pj in reversed(ls):
                if i - j > lookback:
                    break
                if abs(pj - p) <= tol[i]:
                    eql[i] = True; eql_lvl[i] = min(p, pj); break
            ls.append((i - k, p))

    return pd.DataFrame({"eqh": eqh, "eql": eql,
                         "eqh_level": eqh_lvl, "eql_level": eql_lvl},
                        index=df.index)


def premium_discount(df: pd.DataFrame, st: StructureResult) -> pd.Series:
    """Position of close inside the live leg: 0 = leg low, 1 = leg high.

    Longs are only taken in discount (<0.5), shorts only in premium.
    """
    rng = (st.leg_high - st.leg_low).replace(0, np.nan)
    return ((df.close - st.leg_low) / rng).clip(-1, 2)
