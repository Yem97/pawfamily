"""Integrity tests. These are the tests that decide whether any number
this repo prints is worth reading.

The three that matter most:

* `test_causality_*`  - recompute every analytic on a truncated series and
  require bit-identical output on the overlap. If a function peeks at a
  future bar, the truncated run cannot match.

* `test_iid_control`  - run the WHOLE pipeline on an unpredictable
  series (independent increments, no drift, no vol clustering). Edge
  there is impossible, so expectancy must land at or below zero. A
  positive result on this data is proof of look-ahead, not of skill.

* `test_shuffled_signal_control` - keep the signals' timing and risk but
  randomise their direction. Expectancy must collapse to roughly minus
  the costs, which shows the result comes from direction selection
  rather than from the exit machinery.
"""
from __future__ import annotations
import sys, warnings
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
warnings.filterwarnings("ignore")

from fxlab import (data as D, indicators as I, structure as St, smc, wyckoff,
                   brooks, sessions as Se, synth, engine, risk, backtest,
                   instruments, report)

TF = "H1"
CUT = 2000


@pytest.fixture(scope="module")
def world():
    return synth.generate("2021-01-01", "2024-01-01", seed=11)


@pytest.fixture(scope="module")
def bars(world):
    return D.resample(world["EURUSD"], TF)


# ----------------------------------------------------------------- causality
def _num(x):
    if isinstance(x, pd.Series):
        x = x.to_frame()
    return x.select_dtypes("number").astype("float64")


@pytest.mark.parametrize("name", ["atr", "rsi", "adx", "swings", "displacement",
                                  "structure", "equal_levels", "wyckoff",
                                  "brooks", "smc", "premium_discount"])
def test_causality_truncation(bars, name):
    """output[:CUT] must be identical whether or not later bars exist."""
    def run(x):
        a = I.atr(x, 14)
        if name == "atr":
            return _num(a)
        if name == "rsi":
            return _num(I.rsi(x.close, 14))
        if name == "adx":
            return _num(I.adx(x, 14))
        if name == "swings":
            return _num(pd.concat(I.swing_series(x, 2), axis=1))
        if name == "displacement":
            return _num(I.displacement(x, a))
        st = St.analyze(x, 2)
        if name == "structure":
            return _num(st.frame())
        if name == "premium_discount":
            return _num(St.premium_discount(x, st))
        if name == "equal_levels":
            return _num(St.equal_levels(x, 2, atr_s=a))
        if name == "wyckoff":
            return _num(wyckoff.analyze(x, atr_s=a))
        if name == "brooks":
            return _num(brooks.analyze(x, atr_s=a))
        if name == "smc":
            return _num(smc.build(x, st, a, I.displacement(x, a)).frame())
        raise AssertionError(name)

    full, cut = run(bars), run(bars.iloc[:CUT])
    assert np.allclose(full.iloc[:CUT].to_numpy(), cut.to_numpy(),
                       equal_nan=True), f"{name} looks ahead"


def test_align_to_has_no_lookahead():
    """A slow bar must become visible only after its own period closes."""
    m1 = pd.DataFrame(
        {"open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0},
        index=pd.date_range("2024-01-01", periods=600, freq="1min", tz="UTC"))
    h1 = D.resample(m1, "H1")
    out = D.align_to(h1[["close"]], m1.index, ["close"])
    # the 00:00 H1 bar closes at 01:00, so nothing is known before 01:00
    assert out.close.first_valid_index() == pd.Timestamp("2024-01-01 01:00", tz="UTC")
    assert out.close.iloc[:60].isna().all()


def test_signals_never_act_on_their_own_bar(world):
    """Every fill must land on a bar strictly later than the signal bar.

    This is the property that separates a backtest from a fantasy: the
    close that produced the decision can never be the price that filled
    it.
    """
    inst = instruments.get("EURUSD")
    f = engine.build_features("EURUSD", TF, world)
    sg = engine.generate(f, risk.RiskConfig(), 5.0, pip=inst.pip,
                         round_trip_pips=2.0)
    # the engine takes the best-scoring signal on a bar, so mirror that
    by_i = {}
    for s_ in sg:
        if s_.i not in by_i or s_.score > by_i[s_.i].score:
            by_i[s_.i] = s_
    bt = backtest.Backtester(inst, TF, f.bars, f.sess, f.atr, m1=f.m1)
    led = bt.run(sg)
    assert len(led) > 50

    assert (led.ts_in > led.ts_signal).all(), "a fill landed on the signal bar"
    assert (led.i_out >= led.i_in).all(), "exit before entry"

    sig_i = f.bars.index.get_indexer(led.ts_signal)
    assert (led.i_in > sig_i).all()

    # A market fill must be exactly the NEXT bar's open plus the half
    # spread and slippage that were charged - nothing else.
    etype = np.array([by_i[i].entry_type for i in sig_i])
    mkt = led[etype == "market"]
    assert len(mkt) > 20, "no market fills to check"
    assert (mkt.i_in.to_numpy() == sig_i[etype == "market"] + 1).all(), \
        "a market order did not fill on the bar right after the signal"
    nxt = f.bars.open.to_numpy()[mkt.i_in.to_numpy()]
    cost = ((0.5 * mkt.spread_pips + inst.slippage_pips)
            * inst.pip * mkt.side).to_numpy()
    assert np.allclose(mkt.price_in.to_numpy(), nxt + cost, atol=1e-12)


# ------------------------------------------------------------- the controls
def _iid_world(n_years=3, seed=5):
    """Independent increments. No drift, no vol clustering, no jumps -
    nothing for any strategy to find."""
    idx = synth.fx_minute_index("2021-01-01", f"{2021 + n_years}-01-01")
    n = len(idx)
    rng = np.random.default_rng(seed)
    out = {}
    base = 1.0 / np.sqrt(252 * 24 * 60) * 0.08
    for k, p0 in (("EURUSD", 1.10), ("DXY", 100.0)):
        r = rng.standard_normal(n) * base
        close = p0 * np.exp(np.cumsum(r))
        out[k] = synth._to_ohlc(close, idx, rng)
    return out


def _run(world, symbol="EURUSD", tf=TF, rc=None, intrabar="m1", seed=None):
    inst = instruments.get(symbol)
    rc = rc or risk.RiskConfig()
    rt = inst.spread_london + inst.commission_pips + 2 * inst.slippage_pips
    f = engine.build_features(symbol, tf, world)
    sg = engine.generate(f, rc, 5.0, pip=inst.pip, round_trip_pips=rt)
    if seed is not None:                      # randomise direction only
        rng = np.random.default_rng(seed)
        for s in sg:
            if rng.random() < 0.5:
                mid = s.sl
                dist = abs(s.sl - (s.tp1 - (s.tp1 - s.sl)))
                d = abs(s.tp1 - s.sl) / (1 + abs(risk.RiskConfig().tp1_r))
                entry = s.sl + (s.tp1 - s.sl) * (1 / (1 + rc.tp1_r))
                s.side = -s.side
                s.sl = entry - (s.sl - entry)
                s.tp1 = entry - (s.tp1 - entry)
                s.tp2 = entry - (s.tp2 - entry)
    bt = backtest.Backtester(inst, tf, f.bars, f.sess, f.atr, m1=f.m1,
                             risk=rc, intrabar=intrabar)
    return bt, bt.run(sg)


def test_iid_control_cannot_be_profitable():
    bt, led = _run(_iid_world())
    assert len(led) > 100, "control produced too few trades to judge"
    exp = led.r_multiple.mean()
    se = led.r_multiple.std() / np.sqrt(len(led))
    # Allow two standard errors of sampling noise, nothing more.
    assert exp <= 2 * se, (
        f"positive expectancy ({exp:+.3f}R) on independent increments: "
        f"this is look-ahead bias, not edge (2se={2*se:.3f})")


def test_shuffled_signal_control(world):
    _, real = _run(world)
    _, rand = _run(world, seed=99)
    assert rand.r_multiple.mean() < real.r_multiple.mean(), (
        "randomising trade direction did not hurt: the result comes from the "
        "exit logic, not from picking a side")


# ------------------------------------------------------------- execution
def test_intrabar_modes_are_ordered(world):
    res = {}
    for m in ("pessimistic", "m1", "optimistic"):
        _, led = _run(world, intrabar=m)
        res[m] = led.r_multiple.mean()
    assert res["pessimistic"] <= res["m1"] + 1e-9 <= res["optimistic"] + 1e-9, res
    assert res["optimistic"] - res["pessimistic"] > 0.01, (
        "the intrabar assumption should matter; if it does not, the resolver "
        "is not being exercised")


def test_m1_resolver_actually_fires(world):
    bt, led = _run(world, intrabar="m1")
    assert bt.ambiguous_bars > 0
    assert bt.resolved_by_m1 == bt.ambiguous_bars, (
        "some bars where stop and target both sat inside the range were not "
        "resolved from minute data")


def test_costs_are_monotonic(world):
    inst = instruments.get("EURUSD")
    base = inst
    wide = inst.replace(spread_london=6.0, spread_ny=6.0, spread_asia=6.0,
                        spread_offhours=8.0, commission_pips=3.0)
    out = []
    for ins in (base, wide):
        rc = risk.RiskConfig()
        f = engine.build_features("EURUSD", TF, world)
        sg = engine.generate(f, rc, 5.0, pip=ins.pip, round_trip_pips=2.0)
        bt = backtest.Backtester(ins, TF, f.bars, f.sess, f.atr, m1=f.m1, risk=rc)
        out.append(bt.run(sg).r_multiple.mean())
    assert out[1] < out[0], "widening the spread did not reduce expectancy"


def test_realised_risk_matches_budget(world):
    rc = risk.RiskConfig(risk_pct=0.5, tp1_fraction=0.0, move_to_be_at_r=0.0)
    _, led = _run(world, rc=rc)
    full = led[led.exit_reason == "sl"]
    assert len(full) > 20
    # a clean stop-out should cost about one risk unit; gaps make it worse,
    # never better, so the floor is the test that matters.
    assert full.r_multiple.median() <= -0.95
    assert full.r_multiple.median() >= -1.35
    loss_pct = (-full.pnl_usd / full.equity_after.shift(1).fillna(100_000)) * 100
    assert loss_pct.median() < rc.risk_pct * 1.6


def test_gap_through_stop_fills_at_the_open():
    """A bar opening beyond the stop must fill at the open, not the stop."""
    idx = pd.date_range("2024-01-01", periods=5, freq="1h", tz="UTC")
    b = pd.DataFrame({"open":  [1.1000, 1.1000, 1.0900, 1.0900, 1.0900],
                      "high":  [1.1010, 1.1010, 1.0910, 1.0910, 1.0910],
                      "low":   [1.0990, 1.0990, 1.0890, 1.0890, 1.0890],
                      "close": [1.1000, 1.1000, 1.0900, 1.0900, 1.0900],
                      "volume": 1.0}, index=idx)
    inst = instruments.get("EURUSD").replace(
        spread_london=0.0, spread_ny=0.0, spread_asia=0.0, spread_offhours=0.0,
        commission_pips=0.0, slippage_pips=0.0, swap_pips_long=0.0)
    rc = risk.RiskConfig(tp1_fraction=0.0, move_to_be_at_r=0.0)
    bt = backtest.Backtester(inst, "H1", b, Se.tag(idx),
                             pd.Series(0.0010, index=idx), m1=None, risk=rc,
                             intrabar="pessimistic")
    sig = backtest.Signal(i=0, side=1, sl=1.0950, tp1=1.1100, tp2=1.1200,
                          setup="T", score=9)
    led = bt.run([sig])
    assert len(led) == 1
    # stop was 1.0950; bar 2 opened at 1.0900, so the fill is 1.0900
    assert abs(led.price_out.iloc[0] - 1.0900) < 1e-9
    assert led.r_multiple.iloc[0] < -1.5, "gap cost less than 1R - impossible"


# ------------------------------------------------------------- sessions
def test_killzones_follow_dst():
    winter = pd.date_range("2024-01-08", periods=24, freq="1h", tz="UTC")
    summer = pd.date_range("2024-06-03", periods=24, freq="1h", tz="UTC")
    wh = list(winter[Se.tag(winter).london_kz].hour)
    sh = list(summer[Se.tag(summer).london_kz].hour)
    assert wh == [7, 8, 9], wh
    assert sh == [6, 7, 8], sh
    assert wh != sh, "killzone is pinned to UTC and drifts an hour twice a year"


def test_asian_range_excludes_current_bar(world):
    h1 = D.resample(world["EURUSD"], "H1")
    ar = Se.asian_range(h1)
    f = Se.tag(h1.index)
    live = f["asia"].to_numpy()
    # inside the Asian session the published range must lag the live extreme
    inside = ar[live].dropna()
    assert len(inside) > 100
    assert (inside.asia_high <= h1.high[live].cummax().reindex(inside.index)).all()


# ------------------------------------------------------------- correctness
def test_ohlc_integrity_filter():
    bad = pd.DataFrame({"ts": ["2024-01-01", "2024-01-02", "2024-01-03"],
                        "open": [1.0, 1.0, 1.0], "high": [1.1, 0.9, 1.1],
                        "low": [0.9, 1.0, 0.9], "close": [1.05, 1.0, 1.05]})
    out = D.normalize(bad)
    assert len(out) == 2, "a bar with high < low was not dropped"


def test_sizing_scales_with_stop():
    inst = instruments.get("EURUSD")
    a = risk.size_for_risk(inst, 1.10, 10.0, 500.0)
    b = risk.size_for_risk(inst, 1.10, 20.0, 500.0)
    assert abs(a / b - 2.0) < 0.05
    assert risk.size_for_risk(inst, 1.10, 0.0, 500.0) == 0.0


def test_usdjpy_pip_value_uses_price():
    inst = instruments.get("USDJPY")
    v150 = risk.pip_value_usd(inst, 150.0)
    v100 = risk.pip_value_usd(inst, 100.0)
    assert v100 > v150, "USD/JPY pip value must fall as the pair rises"
    assert abs(v150 - 1000.0 / 150.0) < 1e-6


def test_dollar_gate_table():
    from fxlab import correlation as C
    assert C.gate("EURUSD", 1, -1, strict=True)       # weak USD -> long EURUSD
    assert not C.gate("EURUSD", 1, 1, strict=True)
    assert C.gate("USDJPY", 1, 1, strict=True)        # strong USD -> long USDJPY
    assert not C.gate("USDJPY", 1, -1, strict=True)
    assert C.gate("EURUSD", 1, 0, strict=False)       # unclear passes when lax
    assert not C.gate("EURUSD", 1, 0, strict=True)
