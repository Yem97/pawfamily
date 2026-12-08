"""Smart-money / ICT constructs: order blocks, fair-value gaps, breakers.

Definitions used here (chosen to be falsifiable, not decorative):

Order block
    The last opposing-close candle before a displacement leg that breaks
    a confirmed structure level. Bullish OB = last down-close bar before
    an up-displacement that closes above a confirmed swing high. The zone
    is [low, open] of that bar - the body, not the wick, because the wick
    is where the stops were, not where the position was built.

Fair-value gap (imbalance)
    Three-bar pattern with a true void: bar1.high < bar3.low (bullish).
    Stamped on bar3, which is the first bar at which it is knowable.

Breaker
    An order block that failed - price closed decisively through it. It
    flips polarity and is then traded in the opposite direction.

Every zone carries a `created` bar and is only returned to callers on
bars strictly after creation, so a zone can never be used by the bar
that made it. Zones expire after `max_age` bars and are killed once
fully mitigated.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import numpy as np
import pandas as pd

from .structure import StructureResult


@dataclass
class Zone:
    kind: str          # 'ob' | 'fvg' | 'breaker'
    side: int          # +1 bullish (demand), -1 bearish (supply)
    lo: float
    hi: float
    created: int
    strength: float = 1.0
    touched: bool = False
    dead: bool = False

    @property
    def mid(self) -> float:
        return 0.5 * (self.lo + self.hi)


@dataclass
class ZoneMap:
    """Per-bar view of the nearest live zones. All arrays are causal."""
    in_demand: pd.Series
    in_supply: pd.Series
    demand_lo: pd.Series
    demand_hi: pd.Series
    supply_lo: pd.Series
    supply_hi: pd.Series
    demand_kind: pd.Series
    supply_kind: pd.Series
    demand_age: pd.Series
    supply_age: pd.Series
    zones: list = field(default_factory=list)

    def frame(self) -> pd.DataFrame:
        return pd.DataFrame({k: getattr(self, k)
                             for k in self.__dataclass_fields__ if k != "zones"})


def build(df: pd.DataFrame, st: StructureResult, atr_s: pd.Series,
          disp: pd.Series, max_age: int = 240, max_zones: int = 400,
          fvg_min_atr: float = 0.08, allow_breakers: bool = True) -> ZoneMap:
    n = len(df)
    o = df.open.to_numpy(); h = df.high.to_numpy()
    l = df.low.to_numpy();  c = df.close.to_numpy()
    a = atr_s.to_numpy()
    dsp = disp.to_numpy()
    bos = st.bos.to_numpy(); choch = st.choch.to_numpy()

    live: list[Zone] = []
    all_zones: list[Zone] = []

    in_d = np.zeros(n, bool); in_s = np.zeros(n, bool)
    d_lo = np.full(n, np.nan); d_hi = np.full(n, np.nan)
    s_lo = np.full(n, np.nan); s_hi = np.full(n, np.nan)
    d_kind = np.empty(n, object); s_kind = np.empty(n, object)
    d_age = np.full(n, np.nan); s_age = np.full(n, np.nan)

    for i in range(n):
        # ---------- 0. prune first, so the scan below is over live zones
        # only. Without this the per-bar scan is O(all zones ever) and M1
        # backtests become quadratic.
        if live:
            live = [z for z in live
                    if not z.dead and (i - z.created) <= max_age]

        # ---------- A. report the state BEFORE this bar can modify it ------
        # (zones created on bar i are invisible to bar i)
        px = c[i]
        best_d = best_s = None
        for z in live:
            if z.dead or i - z.created > max_age or z.created >= i:
                continue
            if z.side > 0 and z.hi <= px and (best_d is None or z.hi > best_d.hi):
                best_d = z
            elif z.side < 0 and z.lo >= px and (best_s is None or z.lo < best_s.lo):
                best_s = z
        if best_d is not None:
            d_lo[i], d_hi[i] = best_d.lo, best_d.hi
            d_kind[i] = best_d.kind; d_age[i] = i - best_d.created
            in_d[i] = l[i] <= best_d.hi
        if best_s is not None:
            s_lo[i], s_hi[i] = best_s.lo, best_s.hi
            s_kind[i] = best_s.kind; s_age[i] = i - best_s.created
            in_s[i] = h[i] >= best_s.lo

        # ---------- B. mitigation / invalidation ---------------------------
        for z in live:
            if z.dead:
                continue
            if z.side > 0:
                if l[i] <= z.hi:
                    z.touched = True
                if c[i] < z.lo - 0.15 * a[i]:          # closed through demand
                    z.dead = True
                    if allow_breakers and z.kind == "ob":
                        nz = Zone("breaker", -1, z.lo, z.hi, i, z.strength * 0.8)
                        live.append(nz); all_zones.append(nz)
            else:
                if h[i] >= z.lo:
                    z.touched = True
                if c[i] > z.hi + 0.15 * a[i]:
                    z.dead = True
                    if allow_breakers and z.kind == "ob":
                        nz = Zone("breaker", +1, z.lo, z.hi, i, z.strength * 0.8)
                        live.append(nz); all_zones.append(nz)

        # ---------- C. new fair-value gaps (3-bar void, stamped on bar 3) ---
        if i >= 2:
            if h[i - 2] < l[i] and (l[i] - h[i - 2]) > fvg_min_atr * a[i]:
                z = Zone("fvg", +1, h[i - 2], l[i], i,
                         strength=min(2.0, (l[i] - h[i - 2]) / max(a[i], 1e-12)))
                live.append(z); all_zones.append(z)
            if l[i - 2] > h[i] and (l[i - 2] - h[i]) > fvg_min_atr * a[i]:
                z = Zone("fvg", -1, h[i], l[i - 2], i,
                         strength=min(2.0, (l[i - 2] - h[i]) / max(a[i], 1e-12)))
                live.append(z); all_zones.append(z)

        # ---------- D. new order blocks, anchored to a structural break -----
        broke = bos[i] + choch[i]
        if broke > 0 or (dsp[i] > 0 and broke >= 0 and bos[i] > 0):
            j = _last_opposing(c, o, i, want_down=True)
            if j is not None:
                lo, hi = l[j], max(o[j], c[j])
                if hi > lo:
                    s = 1.0 + (0.6 if choch[i] > 0 else 0.0) + (0.4 if dsp[i] > 0 else 0.0)
                    z = Zone("ob", +1, lo, hi, i, strength=s)
                    live.append(z); all_zones.append(z)
        if broke < 0 or (dsp[i] < 0 and broke <= 0 and bos[i] < 0):
            j = _last_opposing(c, o, i, want_down=False)
            if j is not None:
                lo, hi = min(o[j], c[j]), h[j]
                if hi > lo:
                    s = 1.0 + (0.6 if choch[i] < 0 else 0.0) + (0.4 if dsp[i] < 0 else 0.0)
                    z = Zone("ob", -1, lo, hi, i, strength=s)
                    live.append(z); all_zones.append(z)

        # ---------- E. hard cap (keeps the newest zones) --------------------
        if len(live) > max_zones:
            live = live[-max_zones:]

    S = lambda arr: pd.Series(arr, index=df.index)
    return ZoneMap(S(in_d), S(in_s), S(d_lo), S(d_hi), S(s_lo), S(s_hi),
                   S(d_kind), S(s_kind), S(d_age), S(s_age), all_zones)


def _last_opposing(c, o, i, want_down: bool, lookback: int = 12):
    """Index of the last bar before i whose close opposes the break."""
    start = max(0, i - lookback)
    for j in range(i - 1, start - 1, -1):
        if want_down and c[j] < o[j]:
            return j
        if not want_down and c[j] > o[j]:
            return j
    return None
