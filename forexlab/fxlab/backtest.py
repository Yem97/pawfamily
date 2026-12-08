"""Event-driven backtester with true intrabar path resolution.

The design choices that make the numbers trustworthy:

1. **Signals act on the NEXT bar.** A signal computed from bar i's close
   is filled at bar i+1's open (or later, for pending orders). Nothing
   is ever filled at the price that produced the decision.

2. **Intrabar sequencing is resolved, not assumed.** When a bar's range
   spans both the stop and the target, which came first is unknowable
   from that bar alone. Most backtests quietly pick the target. Here
   `intrabar="m1"` walks the actual minute bars inside that bar and
   finds the true order; `"pessimistic"` assumes the stop. The gap
   between the two is reported, so the size of the assumption is visible.

3. **Costs are charged, not ignored.** Half-spread on each side (session
   dependent), slippage per side, round-turn commission, and overnight
   swap per calendar day held.

4. **Gaps are honoured.** If a bar opens beyond the stop, the fill is the
   open, not the stop. Weekend gaps therefore cost more than 1R, exactly
   as they do live.
"""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
import numpy as np
import pandas as pd

from .instruments import Instrument
from .risk import RiskConfig, size_for_risk, pip_value_usd

LONG, SHORT = 1, -1


@dataclass
class Signal:
    i: int                  # bar index the decision was made on
    side: int
    entry_type: str = "market"     # market | limit | stop
    entry_px: float = np.nan       # for limit/stop
    sl: float = np.nan
    tp1: float = np.nan
    tp2: float = np.nan
    valid_bars: int = 3            # pending-order lifetime
    setup: str = ""
    score: float = 0.0
    meta: dict = field(default_factory=dict)


@dataclass
class Trade:
    symbol: str; timeframe: str; setup: str; side: int; score: float
    ts_signal: pd.Timestamp; ts_in: pd.Timestamp; ts_out: pd.Timestamp
    i_in: int; i_out: int
    price_in: float; price_out: float
    sl: float; tp1: float; tp2: float
    lots: float; risk_usd: float
    pips: float; r_multiple: float; pnl_usd: float
    exit_reason: str; bars_held: int
    mae_pips: float; mfe_pips: float
    spread_pips: float; cost_pips: float; swap_pips: float
    session: str; equity_after: float
    meta: dict = field(default_factory=dict)


class Backtester:
    def __init__(self, inst: Instrument, timeframe: str, bars: pd.DataFrame,
                 sessions: pd.DataFrame, atr: pd.Series,
                 m1: pd.DataFrame | None = None,
                 risk: RiskConfig | None = None,
                 equity0: float = 100_000.0,
                 intrabar: str = "m1"):
        self.inst = inst; self.tf = timeframe
        self.b = bars; self.sess = sessions; self.atr = atr
        self.risk = risk or RiskConfig()
        self.equity = self.equity0 = equity0
        self.intrabar = intrabar
        self.m1 = m1
        # Minute index for O(1) slicing during path resolution.
        self._m1_pos = (pd.Series(np.arange(len(m1)), index=m1.index)
                        if m1 is not None else None)
        self.trades: list[Trade] = []
        self.equity_curve: list[tuple[pd.Timestamp, float]] = []
        self.ambiguous_bars = 0
        self.resolved_by_m1 = 0
        self.ruined = False
        self.ruin_ts: pd.Timestamp | None = None

        # Hot-path arrays. The bar loop runs millions of times on M1, and
        # pandas scalar access (.iat, Timestamp.normalize) costs
        # microseconds a call, so everything the loop touches is pulled
        # into plain ndarrays once.
        self._o = bars.open.to_numpy(); self._h = bars.high.to_numpy()
        self._l = bars.low.to_numpy();  self._c = bars.close.to_numpy()
        self._atr = atr.to_numpy()
        self._sess_name = sessions["session"].to_numpy()
        self._rollover = sessions["rollover"].to_numpy()
        self._idx = bars.index
        self._day = (bars.index.tz_convert("UTC").tz_localize(None)
                     .to_numpy(dtype="datetime64[D]").astype("int64"))
        self._spread_cache = {s: self.inst.spread(s) * self.inst.pip
                              for s in set(self._sess_name.tolist())}

    # ------------------------------------------------------------------ util
    def _px(self):
        return self._o, self._h, self._l, self._c

    def _spread_px(self, i: int) -> float:
        return self._spread_cache[self._sess_name[i]]

    def _to_pips(self, dp: float) -> float:
        return dp / self.inst.pip

    # ------------------------------------------------------- intrabar engine
    def _first_touch(self, i: int, side: int, sl: float, tp: float
                     ) -> tuple[str, float] | None:
        """Which of stop/target was hit inside bar i, and at what price.

        Returns None if neither was touched.
        """
        o, h, l, c = self._px()
        hit_sl = (l[i] <= sl) if side == LONG else (h[i] >= sl)
        hit_tp = (h[i] >= tp) if side == LONG else (l[i] <= tp)

        if not hit_sl and not hit_tp:
            return None
        if hit_sl and not hit_tp:
            # Gap through the stop: filled at the open, not the stop.
            px = min(o[i], sl) if side == LONG else max(o[i], sl)
            return "sl", px
        if hit_tp and not hit_sl:
            px = max(o[i], tp) if side == LONG else min(o[i], tp)
            return "tp", px

        # Both inside one bar - genuinely ambiguous at this resolution.
        self.ambiguous_bars += 1
        if self.intrabar == "m1" and self.m1 is not None:
            r = self._resolve_m1(i, side, sl, tp)
            if r is not None:
                self.resolved_by_m1 += 1
                return r
        if self.intrabar == "optimistic":
            return "tp", tp
        return "sl", sl            # pessimistic default

    def _resolve_m1(self, i: int, side: int, sl: float, tp: float):
        """Walk the minute bars inside bar i and return the first level hit."""
        t0 = self.b.index[i]
        t1 = self.b.index[i + 1] if i + 1 < len(self.b) else \
            t0 + (self.b.index[1] - self.b.index[0])
        try:
            lo = self._m1_pos.searchsorted(t0) if False else \
                self.m1.index.searchsorted(t0, "left")
            hi = self.m1.index.searchsorted(t1, "left")
        except Exception:
            return None
        if hi <= lo:
            return None
        mh = self.m1.high.to_numpy()[lo:hi]
        ml = self.m1.low.to_numpy()[lo:hi]
        if side == LONG:
            a = np.flatnonzero(ml <= sl); b = np.flatnonzero(mh >= tp)
        else:
            a = np.flatnonzero(mh >= sl); b = np.flatnonzero(ml <= tp)
        fa = a[0] if a.size else np.inf
        fb = b[0] if b.size else np.inf
        if fa == np.inf and fb == np.inf:
            return None
        return ("sl", sl) if fa <= fb else ("tp", tp)

    # ------------------------------------------------------------------- run
    def run(self, signals: list[Signal]) -> pd.DataFrame:
        o, h, l, c = self._px()
        n = len(self.b)
        idx = self._idx
        day_arr = self._day
        roll = self._rollover
        by_bar: dict[int, list[Signal]] = {}
        for s in signals:
            by_bar.setdefault(s.i, []).append(s)

        open_pos = None          # this engine is one-position-per-symbol
        pending: list[tuple[Signal, int]] = []
        day_pnl = 0.0
        cur_day = day_arr[0] if n else 0
        R = self.risk
        ruin_level = self.equity0 * (1.0 - R.ruin_pct / 100.0)

        for i in range(n):
            if day_arr[i] != cur_day:
                cur_day, day_pnl = day_arr[i], 0.0

            # ---------- 1. manage an open position on THIS bar -------------
            if open_pos is not None:
                open_pos = self._manage(open_pos, i)
                if open_pos is None:
                    t = self.trades[-1]
                    day_pnl += t.pnl_usd
                    self.equity_curve.append((t.ts_out, self.equity))
                    if not self.ruined and self.equity <= ruin_level:
                        # Flag it rather than letting position size decay
                        # to zero and quietly end the test early.
                        self.ruined = True
                        self.ruin_ts = t.ts_out

            # ---------- 2. try to fill pending orders ----------------------
            if open_pos is None and pending:
                still = []
                for sg, expires in pending:
                    if i > expires:
                        continue
                    fill = self._try_fill(sg, i)
                    if fill is not None and open_pos is None:
                        open_pos = fill
                    elif open_pos is None:
                        still.append((sg, expires))
                pending = still

            # ---------- 3. accept new signals from this bar's close --------
            sigs = by_bar.get(i)
            if sigs:
                blocked = (
                    open_pos is not None
                    or (R.block_rollover and roll[i])
                    or day_pnl <= -R.daily_loss_stop_pct / 100 * self.equity0
                )
                if not blocked:
                    best = max(sigs, key=lambda s: s.score)
                    if best.entry_type == "market":
                        if i + 1 < n:
                            got = self._open(best, i + 1, o[i + 1])
                            if got:
                                open_pos = got
                    else:
                        pending.append((best, i + best.valid_bars))

        if open_pos is not None:
            self._close(open_pos, len(self.b) - 1, c[-1], "end_of_data")
        return self.ledger()

    # --------------------------------------------------------------- helpers
    def _try_fill(self, sg: Signal, i: int):
        o, h, l, c = self._px()
        px = sg.entry_px
        if sg.entry_type == "limit":
            touched = (l[i] <= px) if sg.side == LONG else (h[i] >= px)
            fill = px
            if sg.side == LONG and o[i] < px:
                fill = o[i]            # gapped past the limit -> better fill
            if sg.side == SHORT and o[i] > px:
                fill = o[i]
        else:                           # stop entry
            touched = (h[i] >= px) if sg.side == LONG else (l[i] <= px)
            fill = px
            if sg.side == LONG and o[i] > px:
                fill = o[i]            # gapped through -> worse fill
            if sg.side == SHORT and o[i] < px:
                fill = o[i]
        if not touched:
            return None
        return self._open(sg, i, fill)

    def _open(self, sg: Signal, i: int, raw_px: float):
        inst, R = self.inst, self.risk
        half = 0.5 * self._spread_px(i)
        slip = inst.slippage_pips * inst.pip
        px = raw_px + (half + slip) * sg.side          # pay the spread + slip

        stop_pips = abs(self._to_pips(px - sg.sl))
        if stop_pips <= 0.5:
            return None
        base = self.equity if R.compound else self.equity0
        risk_usd = R.risk_pct / 100.0 * max(base, 0.0)
        lots = size_for_risk(inst, px, stop_pips, risk_usd)
        if lots <= 0:
            return None
        return dict(sg=sg, i_in=i, px=px, lots=lots, sl=sg.sl,
                    tp1=sg.tp1, tp2=sg.tp2, stop_pips=stop_pips,
                    risk_usd=stop_pips * pip_value_usd(inst, px, lots),
                    mae=0.0, mfe=0.0, part_closed=0.0, part_pips=0.0,
                    be_done=False, entry_spread=self._spread_px(i) / inst.pip)

    def _manage(self, p: dict, i: int):
        o, h, l, c = self._px()
        sg = p["sg"]; side = sg.side
        # running excursions (in pips, signed in favour of the position)
        fav = (h[i] - p["px"]) if side == LONG else (p["px"] - l[i])
        adv = (p["px"] - l[i]) if side == LONG else (h[i] - p["px"])
        p["mfe"] = max(p["mfe"], self._to_pips(fav))
        p["mae"] = max(p["mae"], self._to_pips(adv))

        # partial at TP1
        if (not p["part_closed"]) and self.risk.tp1_fraction > 0 and \
                np.isfinite(p["tp1"]):
            got = self._first_touch(i, side, p["sl"], p["tp1"])
            if got is not None and got[0] == "tp":
                frac = self.risk.tp1_fraction
                p["part_pips"] = self._to_pips((got[1] - p["px"]) * side)
                p["part_closed"] = frac
                if self.risk.move_to_be_at_r > 0 and not p["be_done"]:
                    p["sl"] = p["px"]; p["be_done"] = True
                if frac >= 1.0:
                    return self._close(p, i, got[1], "tp1")
            elif got is not None:
                return self._close(p, i, got[1], "sl")

        # ATR trail
        if self.risk.trail_atr_mult > 0:
            t = self.risk.trail_atr_mult * self._atr[i]
            p["sl"] = max(p["sl"], h[i] - t) if side == LONG \
                else min(p["sl"], l[i] + t)

        final_tp = p["tp2"] if np.isfinite(p["tp2"]) else p["tp1"]
        got = self._first_touch(i, side, p["sl"],
                                final_tp if np.isfinite(final_tp) else
                                (p["px"] + side * 1e9))
        if got is not None:
            if got[0] == "tp":
                reason = "tp2"
            elif p["be_done"] and abs(p["sl"] - p["px"]) < 1e-9:
                # Stopped on a stop that had already been moved to entry:
                # this is a scratch, not a loss, and labelling it "sl"
                # corrupts the win-rate and the stop-placement diagnostics.
                reason = "be"
            else:
                reason = "sl"
            return self._close(p, i, got[1], reason)

        if self.risk.time_stop_bars and (i - p["i_in"]) >= self.risk.time_stop_bars:
            return self._close(p, i, c[i], "time")
        return p

    def _close(self, p: dict, i: int, raw_px: float, reason: str):
        inst = self.inst; sg = p["sg"]; side = sg.side
        half = 0.5 * self._spread_px(i)
        slip = inst.slippage_pips * inst.pip
        px = raw_px - (half + slip) * side

        rem = 1.0 - p["part_closed"]
        pips_rem = self._to_pips((px - p["px"]) * side)
        gross = p["part_closed"] * p["part_pips"] + rem * pips_rem

        days = int(max(0, self._day[i] - self._day[p["i_in"]]))
        swap = days * (inst.swap_pips_long if side == LONG else inst.swap_pips_short)
        cost = inst.commission_pips
        net = gross + swap - cost

        pv = pip_value_usd(inst, p["px"], p["lots"])
        pnl = net * pv
        self.equity += pnl
        stop_pips = p["stop_pips"]
        self.trades.append(Trade(
            symbol=inst.symbol, timeframe=self.tf, setup=sg.setup, side=side,
            score=sg.score,
            ts_signal=self._idx[sg.i], ts_in=self._idx[p["i_in"]],
            ts_out=self._idx[i], i_in=p["i_in"], i_out=i,
            price_in=p["px"], price_out=px, sl=sg.sl, tp1=sg.tp1, tp2=sg.tp2,
            lots=p["lots"], risk_usd=p["risk_usd"],
            pips=net, r_multiple=net / stop_pips if stop_pips else 0.0,
            pnl_usd=pnl, exit_reason=reason, bars_held=i - p["i_in"],
            mae_pips=p["mae"], mfe_pips=p["mfe"],
            spread_pips=p["entry_spread"], cost_pips=cost, swap_pips=swap,
            session=str(self._sess_name[p["i_in"]]),
            equity_after=self.equity, meta=dict(sg.meta)))
        return None

    def ledger(self) -> pd.DataFrame:
        if not self.trades:
            return pd.DataFrame()
        df = pd.DataFrame([asdict(t) for t in self.trades])
        return df
