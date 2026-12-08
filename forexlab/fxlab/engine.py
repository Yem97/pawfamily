"""Feature assembly + the confluence signal engine.

Six setups, each traceable to a named framework rather than invented:

  OB_RECLAIM        ICT: price returns to the order block / FVG that caused
                    the break of structure, in discount, in a killzone
  SWEEP_REVERSAL    ICT liquidity raid + Wyckoff spring: resting liquidity
                    above/below an equal level is taken, then rejected
  WYCKOFF_LPS       Wyckoff Phase D: the retest after a sign of strength
  BROOKS_H2         Al Brooks: second-leg pullback entry with the trend
  DOW_PULLBACK      Dow/Elder: higher-high-higher-low trend, pullback into
                    the EMA band, resumption bar
  JUDAS_BREAK       Session logic: London sweeps the Asian range one way,
                    then runs the other

Scoring is additive and every component is written into the trade's meta,
so any trade in the ledger can be explained after the fact. Hard vetoes
cannot be outvoted by score.
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np
import pandas as pd

from . import (data as D, indicators as I, structure as St, smc, wyckoff,
               brooks, sessions as Se, correlation as C)
from .backtest import Signal, LONG, SHORT
from .instruments import Instrument
from .risk import RiskConfig

# Higher-timeframe context for each trading timeframe.
HTF = {"M1": ("M15", "H1"), "M5": ("M15", "H4"), "M15": ("H1", "H4"),
       "H1": ("H4", "D1"), "H4": ("D1", "D1")}

WEIGHTS = {
    "htf_trend": 2.0, "htf2_trend": 1.0, "usd_gate": 1.5, "killzone": 1.0,
    "prem_disc": 1.5, "zone": 1.0, "displacement": 1.0, "wyckoff": 1.0,
    "brooks": 1.0, "no_divergence": 0.5, "rr": 1.0, "sweep": 1.0,
}


@dataclass
class Features:
    symbol: str
    tf: str
    bars: pd.DataFrame
    m1: pd.DataFrame
    atr: pd.Series
    sess: pd.DataFrame
    st: St.StructureResult
    zones: smc.ZoneMap
    wy: pd.DataFrame
    br: pd.DataFrame
    pdisc: pd.Series
    eq: pd.DataFrame
    disp: pd.Series
    htf_trend: pd.Series
    htf2_trend: pd.Series
    usd_bias: pd.Series
    diverg: pd.Series
    asia: pd.DataFrame
    ema50: pd.Series
    adx: pd.Series
    htf_sw_hi: pd.Series
    htf_sw_lo: pd.Series


def usd_context(m1_all: dict[str, pd.DataFrame]) -> dict:
    """Dollar context, computed once per data window.

    build_features needs the H4 view of every symbol to build the USD
    index. Recomputing that for each symbol and timeframe resamples the
    same millions of minute bars twenty times over, so the runner builds
    it once and passes it in.
    """
    h4 = {k: D.resample(v, "H4") for k, v in m1_all.items()}
    ui = C.usd_index(h4)
    ub = C.usd_bias(h4.get("DXY"), ui)
    return {"h4": h4, "bias": ub}


def build_features(symbol: str, tf: str, m1_all: dict[str, pd.DataFrame],
                   max_age: int = 240, usd_ctx: dict | None = None
                   ) -> Features:
    m1 = m1_all[symbol]
    bars = D.resample(m1, tf)
    a = I.atr(bars, 14)
    sess = Se.tag(bars.index)
    st = St.analyze(bars, k=2)
    disp = I.displacement(bars, a)
    zm = smc.build(bars, st, a, disp, max_age=max_age)
    wy = wyckoff.analyze(bars, atr_s=a)
    br = brooks.analyze(bars, atr_s=a)
    pdisc = St.premium_discount(bars, st)
    eq = St.equal_levels(bars, 2, atr_s=a)

    # ---- higher-timeframe bias, shifted so a bar never sees an HTF bar
    # that has not yet closed (D.align_to enforces this).
    h1n, h2n = HTF[tf]
    def ctx_of(tfx: str):
        bx = D.resample(m1, tfx)
        sx = St.analyze(bx, k=2)
        proj = D.align_to(pd.DataFrame({"t": sx.trend, "hi": sx.swing_high,
                                        "lo": sx.swing_low}),
                          bars.index, ["t", "hi", "lo"])
        return proj["t"], proj["hi"], proj["lo"]
    htf_trend, htf_hi, htf_lo = ctx_of(h1n)
    htf2_trend, _, _ = ctx_of(h2n)
    htf_trend = htf_trend.fillna(0); htf2_trend = htf2_trend.fillna(0)

    # ---- dollar context, computed on H4 and projected down
    ctx = usd_ctx if usd_ctx is not None else usd_context(m1_all)
    h4, ub = ctx["h4"], ctx["bias"]
    usd = D.align_to(ub[["usd_bias_confirmed"]], bars.index)["usd_bias_confirmed"]
    if "DXY" in h4:
        dv = C.divergence(h4[symbol], h4["DXY"])
        diverg = D.align_to(dv.to_frame("d"), bars.index, ["d"])["d"].fillna(0)
    else:
        diverg = pd.Series(0.0, index=bars.index)

    asia = Se.asian_range(D.resample(m1, "H1"))
    asia = D.align_to(asia, bars.index)

    return Features(symbol, tf, bars, m1, a, sess, st, zm, wy, br, pdisc, eq,
                    disp, htf_trend, htf2_trend, usd.fillna(0), diverg, asia,
                    I.ema(bars.close, 50), I.adx(bars, 14)["adx"],
                    htf_hi, htf_lo)


# ---------------------------------------------------------------------------
# Array view. The signal loop runs once per bar - on M1 that is ~380k
# iterations with ~40 scalar reads each. Pandas .iat costs about a
# microsecond a call, which turns a 20-second job into half an hour, so
# every series the loop touches is pulled into a plain ndarray first.
# ---------------------------------------------------------------------------
_COLS = {
    "o": ("bars", "open"), "h": ("bars", "high"), "l": ("bars", "low"),
    "c": ("bars", "close"),
    "atr": ("atr", None), "pdisc": ("pdisc", None), "disp": ("disp", None),
    "htf": ("htf_trend", None), "htf2": ("htf2_trend", None),
    "usd": ("usd_bias", None), "div": ("diverg", None),
    "ema50": ("ema50", None), "adx": ("adx", None),
    "trend": ("st", "trend"), "sweep": ("st", "sweep"),
    "bos": ("st", "bos"), "choch": ("st", "choch"),
    "sw_hi": ("st", "swing_high"), "sw_lo": ("st", "swing_low"),
    "leg_hi": ("st", "leg_high"), "leg_lo": ("st", "leg_low"),
    "in_dem": ("zones", "in_demand"), "in_sup": ("zones", "in_supply"),
    "dem_lo": ("zones", "demand_lo"), "dem_hi": ("zones", "demand_hi"),
    "sup_lo": ("zones", "supply_lo"), "sup_hi": ("zones", "supply_hi"),
    "band_hi": ("wy", "band_hi"), "band_lo": ("wy", "band_lo"),
    "spring": ("wy", "spring"), "upthrust": ("wy", "upthrust"),
    "lps": ("wy", "lps"), "lpsy": ("wy", "lpsy"), "wy_bias": ("wy", "bias"),
    "ai": ("br", "always_in"), "hcnt": ("br", "h_count"),
    "lcnt": ("br", "l_count"), "doji": ("br", "doji"),
    "tight": ("br", "tight_channel"),
    "tbu": ("br", "trend_bar_up"), "tbd": ("br", "trend_bar_dn"),
    "mm_up": ("br", "mm_up"), "mm_dn": ("br", "mm_dn"),
    "eqh": ("eq", "eqh"), "eql": ("eq", "eql"),
    "eqh_lvl": ("eq", "eqh_level"), "eql_lvl": ("eq", "eql_level"),
    "asia_hi": ("asia", "asia_high"), "asia_lo": ("asia", "asia_low"),
    "htf_hi": ("htf_sw_hi", None), "htf_lo": ("htf_sw_lo", None),
    "kz": ("sess", "in_killzone"), "lon_kz": ("sess", "london_kz"),
    "rollover": ("sess", "rollover"),
    "dem_kind": ("zones", "demand_kind"), "sup_kind": ("zones", "supply_kind"),
}


def _arrays(f: Features) -> dict:
    A = {}
    for key, (attr, col) in _COLS.items():
        obj = getattr(f, attr)
        src = obj if col is None else (
            obj[col] if not isinstance(obj, (St.StructureResult, smc.ZoneMap))
            else getattr(obj, col))
        A[key] = np.asarray(src)
    return A


_TGT_LONG = ("sw_hi", "eqh_lvl", "band_hi", "leg_hi", "asia_hi", "mm_up",
             "htf_hi")
_TGT_SHORT = ("sw_lo", "eql_lvl", "band_lo", "leg_lo", "asia_lo", "mm_dn",
              "htf_lo")


def _pick_target(A: dict, i: int, side: int, entry: float, dist: float,
                 min_rr: float) -> tuple[float, str]:
    """The NEAREST resting-liquidity level that still pays `min_rr`.

    Longs target where buy-side stops rest - the last confirmed swing
    high, an equal-high pool, the range ceiling, the leg high, the Asian
    high, the higher-timeframe swing. Taking the closest level outright
    is wrong once the stop has a cost floor under it: on fast timeframes
    the nearest pool sits inside the stop distance and every setup gets
    rejected. A trader skips those and aims at the first pool that is
    worth the risk. If none is, the trade falls back to a measured
    target, and the ledger records which of the two it was.
    """
    need = min_rr * dist
    keys = _TGT_LONG if side == LONG else _TGT_SHORT
    best, bd = np.nan, np.inf
    for k in keys:
        s = A[k][i]
        if s != s:
            continue
        d = (s - entry) * side
        if d >= need and d < bd:
            best, bd = s, d
    if best == best:
        return best, "liquidity"
    return entry + side * max(min_rr, 2.0) * dist, "measured"


def _score(A: dict, symbol: str, i: int, side: int, rr: float, extra: dict):
    comp = {}
    ht = A["htf"][i]
    comp["htf_trend"] = 1.0 if ht == side else (-1.0 if ht == -side else 0.0)
    h2 = A["htf2"][i]
    comp["htf2_trend"] = 1.0 if h2 == side else (-0.5 if h2 == -side else 0.0)
    ub = int(A["usd"][i])
    comp["usd_gate"] = 1.0 if C.gate(symbol, side, ub, strict=True) else (
        0.0 if ub == 0 else -1.0)
    comp["killzone"] = 1.0 if A["kz"][i] else 0.0
    pd_ = A["pdisc"][i]
    if pd_ == pd_:
        comp["prem_disc"] = 1.0 if ((side == LONG and pd_ < 0.45)
                                    or (side == SHORT and pd_ > 0.55)) else -0.5
    else:
        comp["prem_disc"] = 0.0
    wb = A["wy_bias"][i]
    comp["wyckoff"] = 1.0 if wb == side else (-0.5 if wb == -side else 0.0)
    ai = A["ai"][i]
    comp["brooks"] = 1.0 if ai == side else (-0.5 if ai == -side else 0.0)
    comp["displacement"] = 1.0 if A["disp"][i] == side else 0.0
    comp["no_divergence"] = 1.0 if A["div"][i] != -side else 0.0
    comp["rr"] = 1.0 if rr >= 2.0 else (0.5 if rr >= 1.6 else 0.0)
    comp.update(extra)
    return sum(WEIGHTS.get(k, 1.0) * v for k, v in comp.items()), comp


def _veto(A: dict, i: int, side: int) -> str | None:
    if A["rollover"][i]:
        return "rollover"
    if A["doji"][i]:
        return "doji_signal_bar"
    if A["tight"][i] and A["ai"][i] == -side:
        return "counter_tight_channel"
    a = A["atr"][i]
    if not (a == a) or a <= 0:
        return "no_atr"
    return None


def _make(A: dict, symbol: str, pip: float, i: int, side: int, setup: str,
          stop_ref: float, rc: RiskConfig, entry_type="market",
          entry_px=np.nan, extra: dict | None = None,
          min_stop_px: float = 0.0) -> Signal | None:
    if _veto(A, i, side):
        return None
    a = A["atr"][i]
    entry = A["c"][i] if not (entry_px == entry_px) else entry_px

    # Stop: the structural level plus a buffer, then floored and capped by
    # ATR. The floor stops it being parked inside the instrument's noise;
    # the cap stops one wide bar producing an untradable stop.
    sl = stop_ref - rc.stop_buffer_atr * a * side
    dist = abs(entry - sl)
    lo = rc.min_stop_atr * a
    hi = rc.max_stop_atr * a
    if min_stop_px > lo:        # cost floor wins over the ATR floor
        lo = min_stop_px
    if hi < lo:
        hi = lo
    dist = lo if dist < lo else (hi if dist > hi else dist)
    sl = entry - dist * side

    target, tkind = _pick_target(A, i, side, entry, dist, rc.min_rr)
    rr = abs(target - entry) / dist
    if rr < rc.min_rr:
        return None

    score, comp = _score(A, symbol, i, side, rr, extra or {})
    return Signal(i=i, side=side, entry_type=entry_type, entry_px=entry_px,
                  sl=sl, tp1=entry + side * rc.tp1_r * dist, tp2=target,
                  setup=setup, score=score,
                  meta={"rr": round(rr, 2), "atr_pips": round(a / pip, 1),
                        "target": tkind,
                        **{f"c_{k}": round(v, 2) for k, v in comp.items()}})


def generate(f: Features, rc: RiskConfig, min_score: float = 5.0,
             pip: float = 1e-4, round_trip_pips: float = 0.0) -> list[Signal]:
    A = _arrays(f)
    n = len(f.bars)
    sym = f.symbol
    o, h, l, c = A["o"], A["h"], A["l"], A["c"]
    out: list[Signal] = []
    min_stop_px = rc.min_stop_cost_mult * round_trip_pips * pip

    def mk(*a, **kw):
        kw.setdefault("min_stop_px", min_stop_px)
        return _make(*a, **kw)

    for i in range(3, n - 1):
        sigs: list[Signal] = []

        # ---- 1. order block / FVG reclaim ---------------------------------
        if A["in_dem"][i] and A["dem_lo"][i] == A["dem_lo"][i] \
                and c[i] > A["dem_lo"][i] and A["trend"][i] >= 0:
            s = mk(A, sym, pip, i, LONG, "OB_RECLAIM", A["dem_lo"][i], rc,
                   extra={"zone": 1.0 if A["dem_kind"][i] == "ob" else 0.6})
            if s: sigs.append(s)
        if A["in_sup"][i] and A["sup_hi"][i] == A["sup_hi"][i] \
                and c[i] < A["sup_hi"][i] and A["trend"][i] <= 0:
            s = mk(A, sym, pip, i, SHORT, "OB_RECLAIM", A["sup_hi"][i], rc,
                   extra={"zone": 1.0 if A["sup_kind"][i] == "ob" else 0.6})
            if s: sigs.append(s)

        # ---- 2. liquidity sweep reversal ----------------------------------
        if A["sweep"][i] == -1 or A["eql"][i]:
            s = mk(A, sym, pip, i, LONG, "SWEEP_REVERSAL", l[i], rc,
                   extra={"sweep": 1.0})
            if s: sigs.append(s)
        if A["sweep"][i] == 1 or A["eqh"][i]:
            s = mk(A, sym, pip, i, SHORT, "SWEEP_REVERSAL", h[i], rc,
                   extra={"sweep": 1.0})
            if s: sigs.append(s)

        # ---- 3. Wyckoff spring / last point of support ---------------------
        if A["spring"][i] or A["lps"][i]:
            ref = A["band_lo"][i]
            s = mk(A, sym, pip, i, LONG, "WYCKOFF_LPS",
                   min(ref, l[i]) if ref == ref else l[i], rc,
                   extra={"sweep": 0.5})
            if s: sigs.append(s)
        if A["upthrust"][i] or A["lpsy"][i]:
            ref = A["band_hi"][i]
            s = mk(A, sym, pip, i, SHORT, "WYCKOFF_LPS",
                   max(ref, h[i]) if ref == ref else h[i], rc,
                   extra={"sweep": 0.5})
            if s: sigs.append(s)

        # ---- 4. Brooks H2 / L2, entered on a stop beyond the signal bar ----
        if A["hcnt"][i] == 2 and A["ai"][i] == LONG:
            s = mk(A, sym, pip, i, LONG, "BROOKS_H2", l[i], rc,
                   entry_type="stop", entry_px=h[i] + 0.05 * A["atr"][i])
            if s: sigs.append(s)
        if A["lcnt"][i] == 2 and A["ai"][i] == SHORT:
            s = mk(A, sym, pip, i, SHORT, "BROOKS_L2", h[i], rc,
                   entry_type="stop", entry_px=l[i] - 0.05 * A["atr"][i])
            if s: sigs.append(s)

        # ---- 5. Dow trend pullback into the EMA band -----------------------
        e = A["ema50"][i]
        if e == e and A["adx"][i] > 20 and abs(c[i] - e) < 0.6 * A["atr"][i]:
            if A["trend"][i] == LONG and A["tbu"][i]:
                s = mk(A, sym, pip, i, LONG, "DOW_PULLBACK",
                       min(l[i], l[i - 1]), rc)
                if s: sigs.append(s)
            if A["trend"][i] == SHORT and A["tbd"][i]:
                s = mk(A, sym, pip, i, SHORT, "DOW_PULLBACK",
                       max(h[i], h[i - 1]), rc)
                if s: sigs.append(s)

        # ---- 6. Judas swing: London reverses the Asian-range break ---------
        if A["lon_kz"][i]:
            ah, al = A["asia_hi"][i], A["asia_lo"][i]
            if ah == ah and al == al:
                if l[i] < al and c[i] > al and A["disp"][i] >= 0:
                    s = mk(A, sym, pip, i, LONG, "JUDAS_BREAK", l[i], rc,
                           extra={"sweep": 1.0})
                    if s: sigs.append(s)
                if h[i] > ah and c[i] < ah and A["disp"][i] <= 0:
                    s = mk(A, sym, pip, i, SHORT, "JUDAS_BREAK", h[i], rc,
                           extra={"sweep": 1.0})
                    if s: sigs.append(s)

        for s in sigs:
            if s.score >= min_score:
                out.append(s)
    return out
