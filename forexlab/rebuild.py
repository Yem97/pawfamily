#!/usr/bin/env python3
"""Rebuild summary.csv, report.txt and index.html from cached per-cell
results in out/cells/.

Every backtest writes its own cell. This reassembles the league table
from whatever cells exist, so extending one symbol or timeframe never
means recomputing the other nineteen.

    python3 rebuild.py [--out out]
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fxlab import export_chart

TFS = ["H4", "H1", "M15", "M5", "M1"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out")
    a = ap.parse_args()
    out = Path(a.out)
    cells = out / "cells"
    if not cells.is_dir():
        raise SystemExit(f"no cached cells in {cells}")

    rows, txt = [], []
    for jf in sorted(cells.glob("*.json")):
        r = json.loads(jf.read_text())
        r["tf"] = r.get("tf", r.get("timeframe"))
        r["file"] = f"{r['symbol']}_{r['tf']}.html"
        rows.append(r)
        t = jf.with_suffix(".txt")
        if t.exists():
            txt.append(t.read_text())
    if not rows:
        raise SystemExit("no cells found")

    order = {t: i for i, t in enumerate(TFS)}
    rows.sort(key=lambda r: (order.get(r["tf"], 99), r["symbol"]))

    banner = ""
    rp = out / "report.txt"
    if rp.exists():
        head = rp.read_text().split("\n\n", 1)[0]
        if head.startswith("SOURCE:"):
            banner = head

    df = pd.DataFrame(rows).drop(columns=["file", "tf"])
    df.to_csv(out / "summary.csv", index=False)
    rp.write_text(banner + "\n\n" + "\n".join(txt))
    export_chart.write_index(out / "index.html", rows, note=banner)

    cols = ["symbol", "timeframe", "trades", "meets_500_trade_target",
            "win_rate_pct", "expectancy_R", "total_R", "profit_factor",
            "max_dd_R", "sqn", "oos_trades", "oos_expectancy_R", "years"]
    cols = [c for c in cols if c in df.columns]
    print(df[cols].to_string(index=False))
    short = df[~df.meets_500_trade_target.astype(bool)]
    print(f"\n{len(df)} cells, {int(df.trades.sum()):,} trades total")
    if len(short):
        print("below the 500-trade floor:")
        print(short[["symbol", "timeframe", "trades", "years"]].to_string(index=False))
    else:
        print("every cell clears the 500-trade floor")


if __name__ == "__main__":
    main()
