#!/usr/bin/env python3
"""fxlab runner: backtest every pair on every timeframe and emit the maps.

    python3 run_backtest.py --source synthetic --out out
    python3 run_backtest.py --source csv --csv-dir /path/to/m1 --out out

With --source csv, the directory must hold one M1 file per symbol named
EURUSD.csv (or .parquet), and DXY.csv if you have it. Columns are
auto-detected; any of date/time/timestamp plus OHLC works.

What it produces in --out:
    index.html              league table, links to every chart
    <SYM>_<TF>.html         the trade map: every trade as a position box
    <SYM>_<TF>_trades.csv   the full ledger, one row per trade
    pine/signal_projector.pine  the live indicator: draws each setup
                            forward from the bar it fires on
    pine/indicator.pine     structure/zone annotation only
    pine/<SYM>_<TF>_N.pine  overlays that redraw these exact trades
    report.txt              full metrics, walk-forward, per-setup breakdown
    summary.csv             one row per symbol/timeframe
"""
from __future__ import annotations
import argparse, json, sys, time, warnings
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
warnings.filterwarnings("ignore")

from fxlab import (data as D, engine, risk, backtest, instruments, report,
                   synth, export_pine, export_chart)

PAIRS = ["EURUSD", "GBPUSD", "USDJPY", "USDCAD"]

# History per timeframe, chosen so each run clears the 500-trade floor
# without resampling 15 years of minutes for a 1-minute strategy.
# Years of history per timeframe. Sized so every pair clears the
# 500-trade floor on its own merits. The slower pairs need more history,
# not looser rules: USDCAD carries the widest spread of the four, so its
# cost-floored stop rejects more low-timeframe setups, and the honest fix
# is a longer window rather than a lower bar.
WINDOWS = {"H4": 15, "H1": 7, "M15": 6, "M5": 7, "M1": 7}
TFS = ["H4", "H1", "M15", "M5", "M1"]
SCORE_GRID = [4.0, 5.0, 6.0, 7.0]
MIN_TRADES = 500


_FULL: dict[str, pd.DataFrame] = {}


def load(source: str, csv_dir: str | None, years: int) -> dict[str, pd.DataFrame]:
    """History for one timeframe's window.

    The full span is loaded once and then SLICED. Regenerating synthetic
    data per window would hand each timeframe a different random world,
    so the cross-timeframe comparison would be comparing four unrelated
    markets rather than four views of one.
    """
    end = pd.Timestamp("2025-01-01", tz="UTC")
    start = end - pd.DateOffset(years=years)
    if not _FULL:
        if source == "synthetic":
            full_start = end - pd.DateOffset(years=max(WINDOWS.values()))
            print(f"  generating {max(WINDOWS.values())}y of M1 once, "
                  "then slicing per timeframe")
            _FULL.update(synth.generate(str(full_start.date()),
                                        str(end.date())))
        else:
            _FULL.update(_load_csv_dir(csv_dir))
    return {k: v.loc[start:end] for k, v in _FULL.items()}


def _load_csv_dir(csv_dir: str | None) -> dict[str, pd.DataFrame]:
    d = Path(csv_dir)
    out = {}
    for sym in PAIRS + ["DXY"]:
        hit = next((p for ext in (".csv", ".parquet", ".pq", ".txt")
                    for p in [d / f"{sym}{ext}"] if p.exists()), None)
        if hit is None:
            if sym == "DXY":
                print(f"  note: no DXY file - using the synthetic USD index instead")
                continue
            raise SystemExit(f"missing M1 file for {sym} in {d}")
        out[sym] = D.load_csv(hit)
        print(f"  loaded {sym}: {len(out[sym]):,} M1 bars "
              f"{out[sym].index[0].date()} -> {out[sym].index[-1].date()}")
    return out


def prepare(sym: str, tf: str, world: dict, rc: risk.RiskConfig):
    """Features + the full unfiltered signal list.

    Signals are generated once at the loosest threshold in the grid; a
    higher threshold is then just a filter on the same list. Rebuilding
    features per threshold would quadruple the run for no new
    information.
    """
    inst = instruments.get(sym)
    rt = inst.spread_london + inst.commission_pips + 2 * inst.slippage_pips
    f = engine.build_features(sym, tf, world, usd_ctx=world["__usd__"])
    sg = engine.generate(f, rc, min(SCORE_GRID), pip=inst.pip,
                         round_trip_pips=rt)
    return inst, f, sg


def execute(inst, tf, f, sg, rc, min_score, intrabar="m1"):
    keep = [s for s in sg if s.score >= min_score]
    bt = backtest.Backtester(inst, tf, f.bars, f.sess, f.atr, m1=f.m1,
                             risk=rc, intrabar=intrabar)
    return bt, bt.run(keep)


def run_one(sym: str, tf: str, world: dict, rc: risk.RiskConfig,
            min_score: float, intrabar: str = "m1"):
    inst, f, sg = prepare(sym, tf, world, rc)
    bt, led = execute(inst, tf, f, sg, rc, min_score, intrabar)
    return f, bt, led


def walk_forward(inst, tf: str, f, sg, rc: risk.RiskConfig,
                 folds: int = 5, intrabar: str = "m1"
                 ) -> tuple[pd.DataFrame, list[dict]]:
    """Anchored walk-forward.

    The only free parameter is the confluence threshold. It is chosen on
    everything before a fold and then applied, untouched, to that fold.
    The concatenated fold results are the only numbers that mean
    anything out of sample.
    """
    cache = {}
    for ms in SCORE_GRID:
        _, cache[ms] = execute(inst, tf, f, sg, rc, ms, intrabar)
    any_led = next((v for v in cache.values() if not v.empty), None)
    if any_led is None:
        return pd.DataFrame(), []

    t0 = min(v.ts_in.min() for v in cache.values() if not v.empty)
    t1 = max(v.ts_out.max() for v in cache.values() if not v.empty)
    edges = pd.date_range(t0, t1, periods=folds + 2)

    oos, picks = [], []
    for k in range(1, folds + 1):
        tr_end, te_end = edges[k], edges[k + 1]
        best, best_exp = None, -np.inf
        for ms, led in cache.items():
            ins = led[(led.ts_in >= t0) & (led.ts_out < tr_end)]
            if len(ins) < 25:
                continue
            e = ins.r_multiple.mean()
            if e > best_exp:
                best, best_exp = ms, e
        if best is None:
            best = 5.0
        te = cache[best]
        te = te[(te.ts_in >= tr_end) & (te.ts_out < te_end)]
        picks.append({"fold": k, "train_to": str(tr_end.date()),
                      "test_to": str(te_end.date()), "chosen_min_score": best,
                      "train_exp_R": round(best_exp, 3),
                      "oos_trades": len(te),
                      "oos_exp_R": round(float(te.r_multiple.mean()), 3)
                      if len(te) else None})
        if len(te):
            oos.append(te)
    return (pd.concat(oos, ignore_index=True) if oos else pd.DataFrame()), picks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["synthetic", "csv"], default="synthetic")
    ap.add_argument("--csv-dir")
    ap.add_argument("--out", default="out")
    ap.add_argument("--pairs", default=",".join(PAIRS))
    ap.add_argument("--tfs", default=",".join(TFS))
    ap.add_argument("--min-score", type=float, default=5.0)
    ap.add_argument("--risk-pct", type=float, default=0.5)
    ap.add_argument("--intrabar", default="m1",
                    choices=["m1", "pessimistic", "optimistic"])
    ap.add_argument("--years", type=int, default=0,
                    help="override the per-timeframe history window, in "
                         "years. Use it to extend one cell that fell short "
                         "of the 500-trade floor without rerunning the rest; "
                         "results merge into the existing out/ directory.")
    ap.add_argument("--no-walkforward", action="store_true")
    a = ap.parse_args()

    pairs = [p.strip().upper() for p in a.pairs.split(",") if p.strip()]
    tfs = [t.strip().upper() for t in a.tfs.split(",") if t.strip()]
    out = Path(a.out)
    (out / "pine").mkdir(parents=True, exist_ok=True)
    cells = out / "cells"            # per symbol/timeframe results
    cells.mkdir(parents=True, exist_ok=True)
    rc = risk.RiskConfig(risk_pct=a.risk_pct)

    rows, chart_rows, report_parts = [], [], []
    banner = ("SOURCE: " + (a.source.upper()) + "\n" + (
        "Synthetic data: a cross-consistent random-walk-plus-regime series "
        "calibrated to FX stylised facts. It validates the ENGINE. It is NOT "
        "a performance claim about real markets - point --source csv at real "
        "M1 history for that."
        if a.source == "synthetic" else
        "Real M1 history supplied by the user."))
    print(banner + "\n")

    for tf in tfs:
        yrs = a.years or WINDOWS.get(tf, 5)
        print(f"=== {tf}  ({yrs}y of history) " + "=" * 30)
        t = time.time()
        world = load(a.source, a.csv_dir, yrs)
        world["__usd__"] = engine.usd_context(
            {k: v for k, v in world.items() if not k.startswith("__")})
        print(f"  data ready in {time.time()-t:.0f}s")

        for sym in pairs:
            t = time.time()
            inst, f, sg = prepare(sym, tf, world, rc)
            bt, led = execute(inst, tf, f, sg, rc, a.min_score, a.intrabar)
            el = time.time() - t
            n = len(led)
            flag = "OK " if n >= MIN_TRADES else "LOW"
            print(f"  {sym} {tf:3s} {el:5.1f}s  trades={n:>5} [{flag}]  "
                  f"exp={led.r_multiple.mean() if n else 0:+.3f}R  "
                  f"ambiguous={bt.ambiguous_bars} resolved={bt.resolved_by_m1}"
                  + ("  RUINED " + str(bt.ruin_ts.date()) if bt.ruined else ""))
            if led.empty:
                continue

            s = report.summarize(led)
            s.update({"symbol": sym, "timeframe": tf,
                      "meets_500_trade_target": n >= MIN_TRADES,
                      "intrabar_mode": a.intrabar,
                      "ambiguous_bars": bt.ambiguous_bars,
                      "resolved_from_m1": bt.resolved_by_m1,
                      "compounding": rc.compound,
                      "equity_ruined": bt.ruined,
                      "ruin_date": str(bt.ruin_ts.date()) if bt.ruin_ts else ""})

            rpt = [report.text_report(f"{sym} {tf}", led)]
            if not a.no_walkforward:
                oos, picks = walk_forward(inst, tf, f, sg, rc,
                                          intrabar=a.intrabar)
                rpt.append("  -- anchored walk-forward (threshold chosen on "
                           "prior data only) --\n"
                           + pd.DataFrame(picks).to_string(index=False) + "\n")
                if not oos.empty:
                    so = report.summarize(oos)
                    s["oos_trades"] = so["trades"]
                    s["oos_expectancy_R"] = so["expectancy_R"]
                    s["oos_total_R"] = so["total_R"]
                    s["oos_win_rate_pct"] = so["win_rate_pct"]
                    rpt.append(report.text_report(
                        f"{sym} {tf} - OUT OF SAMPLE ONLY", oos))
            # Persist each cell on its own. Rebuilding the league table
            # from these means a later run can extend ONE symbol or
            # timeframe - say USDCAD on M5, which needs more history to
            # clear the trade floor - without redoing the other 19.
            (cells / f"{sym}_{tf}.txt").write_text("\n".join(rpt))
            (cells / f"{sym}_{tf}.json").write_text(json.dumps(s, default=str))
            report_parts.append("\n".join(rpt))
            rows.append(s)

            led_out = led.copy()
            led_out["meta"] = led_out["meta"].map(json.dumps)
            led_out.to_csv(out / f"{sym}_{tf}_trades.csv", index=False)

            fn = f"{sym}_{tf}.html"
            export_chart.write(out / fn, sym, tf, f.bars, led, s, note=banner)
            chart_rows.append({"file": fn, "symbol": sym, "tf": tf, **s})

            for i, src in enumerate(export_pine.trades_overlay(led, sym, tf), 1):
                (out / "pine" / f"{sym}_{tf}_{i}.pine").write_text(src)

        world.clear()   # free the slice; _FULL is kept and reused

    (out / "pine" / "indicator.pine").write_text(
        export_pine.indicator_source(a.min_score))
    (out / "pine" / "signal_projector.pine").write_text(
        export_pine.signal_projector_source())

    # Rebuild the league table from EVERY cell on disk, not just the ones
    # this invocation produced, so a targeted rerun merges instead of
    # replacing.
    all_rows, all_txt = [], []
    for jf in sorted(cells.glob("*.json")):
        r = json.loads(jf.read_text())
        r["file"] = f"{r['symbol']}_{r['timeframe']}.html"
        all_rows.append(r)
        tf_txt = jf.with_suffix(".txt")
        if tf_txt.exists():
            all_txt.append(tf_txt.read_text())
    if all_rows:
        order = {t: i for i, t in enumerate(TFS)}
        all_rows.sort(key=lambda r: (order.get(r["timeframe"], 99), r["symbol"]))
        df = pd.DataFrame(all_rows).drop(columns=["file"])
        df.to_csv(out / "summary.csv", index=False)
        (out / "report.txt").write_text(banner + "\n\n" + "\n".join(all_txt))
        export_chart.write_index(out / "index.html", all_rows, note=banner)
        cols = ["symbol", "timeframe", "trades", "win_rate_pct", "expectancy_R",
                "total_R", "profit_factor", "max_dd_R", "sqn", "years"]
        if "oos_expectancy_R" in df:
            cols += ["oos_trades", "oos_expectancy_R"]
        print("\n" + df[cols].to_string(index=False))
        print(f"\nwrote {len(chart_rows)} charts + ledgers to {out.resolve()}")
        low = df[~df.meets_500_trade_target.astype(bool)]
        if len(low):
            print("\nBELOW the 500-trade target (widen the window for these):")
            print(low[["symbol", "timeframe", "trades"]].to_string(index=False))
    else:
        print("no trades produced")


if __name__ == "__main__":
    main()
