# fxlab — a confluence structure engine for FX majors

Built for **EURUSD, GBPUSD, USDJPY, USDCAD**, with **DXY** as the filter rather
than a sixth thing to trade.

Two deliverables:

1. **A live indicator** (`out/pine/indicator.pine`) you load on your chart. It
   marks market structure, order blocks, fair-value gaps, liquidity sweeps and
   killzones, scores the confluence, and prints an entry with its stop and
   target.
2. **A research engine** that backtests the same logic bar by bar and draws
   every trade on a chart as a long/short position box — entry to exit, risk
   leg and reward leg — plus a ledger row for each one.

---

## Read this before you read any number

**No indicator is "completely accurate."** Anything that claims to be is either
curve-fitted, peeking at future bars, or ignoring costs. What *can* be built is
an engine whose results are honest, and that is what this is. Six things are
enforced in code and proved by tests:

| Guarantee | Enforced by | Test |
|---|---|---|
| No signal uses a bar that had not closed | confirmation-stamped swings; `data.align_to` shifts higher-timeframe series forward one full period | `test_causality_truncation` (11 modules), `test_align_to_has_no_lookahead` |
| No fill at the price that caused the decision | signals execute on the *next* bar | `test_signals_never_act_on_their_own_bar` |
| Stop-vs-target order inside a bar is resolved, not assumed | the backtester walks the actual M1 bars inside the signal bar | `test_m1_resolver_actually_fires` |
| Costs are charged | session-dependent half-spread each side, slippage, round-turn commission, nightly swap | `test_costs_are_monotonic` |
| Gaps cost more than 1R | a bar opening through the stop fills at the open | `test_gap_through_stop_fills_at_the_open` |
| The result is not look-ahead in disguise | the whole pipeline is run on an unpredictable series and must **not** be profitable | `test_iid_control_cannot_be_profitable` |

That last one is the important one. On a series with independent increments
there is nothing to find, so a positive expectancy there would be proof of a
bug. The suite fails the build if it appears.

```bash
python3 -m pytest tests/ -q      # 26 tests
```

### The intrabar assumption, quantified

When a bar's range contains both the stop and the target, which came first is
unknowable from that bar. Most backtests silently assume the target. On the
same signals, same costs, same data:

| assumption | expectancy |
|---|---|
| `optimistic` — target first | **+0.072 R** |
| `m1` — resolved from minute data | **−0.106 R** |
| `pessimistic` — stop first | **−0.160 R** |

A swing of **0.18 R per trade** from one unexamined assumption. Over 500 trades
that is 90 R of pure fiction. `--intrabar m1` is the default here.

---

## What the engine actually trades

Six setups. Each is a named framework, implemented to a falsifiable definition
rather than a vibe.

| Setup | Origin | Definition used |
|---|---|---|
| `OB_RECLAIM` | ICT | Price returns to the last opposing-close **body** before the displacement leg that broke a confirmed structure level. Body, not wick — the wick is where the stops were, not where the position was built. |
| `SWEEP_REVERSAL` | ICT liquidity / Wyckoff spring | A wick takes out a confirmed swing or an equal-high/low pool and the bar **closes back inside**. A close beyond is a break; a wick through is a raid, and they are opposite signals. |
| `WYCKOFF_LPS` | Wyckoff Phase C/D | Spring or upthrust inside a congestion band, or the last point of support after a sign of strength. Volume Spread Analysis supplies no-supply / no-demand / stopping-volume context. |
| `BROOKS_H2` / `L2` | Al Brooks | Second numbered pullback leg with the always-in direction. The leg counter resets when the trend posts a fresh extreme, so it cannot ratchet and sit pinned. |
| `DOW_PULLBACK` | Dow / Elder | Confirmed higher-high-higher-low structure, ADX > 20, pullback into the EMA50 band, resumption bar. |
| `JUDAS_BREAK` | Session logic | London killzone takes out one side of the Asian range and reverses. |

### Confluence scoring

Additive, weighted, and written into every trade's `meta` so any row in the
ledger can be explained afterwards:

```
htf_trend 2.0 · prem_disc 1.5 · usd_gate 1.5 · htf2_trend 1.0 · killzone 1.0
zone 1.0 · displacement 1.0 · wyckoff 1.0 · brooks 1.0 · sweep 1.0 · rr 1.0
no_divergence 0.5
```

**Hard vetoes** cannot be outvoted by a high score: rollover hour, a doji signal
bar, counter-trend entry into a tight channel, missing ATR.

### The dollar gate

These four pairs share one leg. Trading them as four independent systems
quadruples dollar exposure. Direction must agree with the dollar regime, which
is read from DXY *and* cross-checked against a synthetic USD index built from
the majors themselves (so a stale or holiday DXY feed cannot wave a trade
through):

| USD regime | EURUSD · GBPUSD | USDJPY · USDCAD |
|---|---|---|
| weakening | long only | short only |
| strengthening | short only | long only |
| unclear (inside the deadband) | no gate credit | no gate credit |

### Killzones are DST-correct

Defined in exchange local time through `zoneinfo`, not fixed UTC. The London
killzone is 07:00–10:00 **London** — which is 07:00 UTC in winter and 06:00 UTC
in summer. Pinning it to UTC, as most published indicators do, silently moves
it by an hour twice a year.

### Stops have a cost floor

A stop smaller than a few round trips cannot pay, whatever the signal quality.
EURUSD round trip here is ~1.9 pips; the floor is 8× that. This is why the
honest answer on M1 is *"entry on M1, risk on H1 structure"* rather than a
3-pip scalp — and it is why low-timeframe results elsewhere are often
arithmetically impossible.

---

## Running it

```bash
pip install numpy pandas scipy pytest
```

```bash
python3 run_backtest.py --source synthetic --out out
```

```bash
python3 run_backtest.py --source csv --csv-dir /path/to/m1 --out out
```

With `--source csv`, drop one **M1** file per symbol in that directory named
`EURUSD.csv`, `GBPUSD.csv`, `USDJPY.csv`, `USDCAD.csv` and, if you have it,
`DXY.csv`. Column names are auto-detected — any of `date`/`time`/`timestamp`
plus OHLC, with or without volume. Parquet works too.

M1 is required even for H4 testing, because that is what resolves the intrabar
sequence.

Useful flags:

```bash
--pairs EURUSD,GBPUSD      # subset
--tfs H4,H1                # subset
--min-score 6              # tighter confluence
--risk-pct 0.25            # risk per trade
--intrabar pessimistic     # stress test
--no-walkforward           # faster
```

### Output

```
out/index.html              league table, links to every chart
out/<SYM>_<TF>.html         the trade map - every trade as a position box
out/<SYM>_<TF>_trades.csv   the ledger, one row per trade
out/pine/indicator.pine     the live indicator
out/pine/<SYM>_<TF>_N.pine  overlays that redraw these exact trades
out/report.txt              metrics, walk-forward, per-setup breakdown
out/summary.csv             one row per symbol/timeframe
```

The HTML charts are self-contained — no CDN, no server. Open one and every
trade is drawn: **green box** entry→target, **red box** entry→stop, spanning
the bars it was open, with the realised path from entry fill to exit fill.
Wheel zooms, drag pans, clicking a trade centres it, `←`/`→` steps through
them, hover gives entry, exit, stop, target, R, MAE, MFE and session.

### The ledger

One row per trade, 30 columns — signal time, fill time, exit time, both prices,
stop, both targets, lots, risk in USD, pips, R, USD P&L, exit reason, bars
held, MAE, MFE, spread paid, commission, swap, session, equity after, and the
full score breakdown as JSON.

---

## Reading the results honestly

`report.txt` deliberately prints the numbers that expose a bad system:

- **expectancy in R** — the only number that matters; win rate without it is
  decoration
- **walk-forward, out of sample** — the threshold is chosen on data strictly
  before each fold and then left alone. Only the OOS block is evidence.
- **Monte Carlo** — resample the trade order 5,000 times. If
  `mc_prob_profitable` is not comfortably above 0.9, the result is luck.
- **cost sensitivity** — add 0.5, 1 and 2 pips. If one pip kills it, it was
  never tradable at your broker.
- **MAE / MFE medians** — MAE far below the stop means the stop is too wide;
  MFE far above the target means you are leaving the move on the table.
- **max drawdown in R and the longest losing run** — what you actually have to
  sit through.

### On the synthetic data

Running with `--source synthetic` generates a cross-consistent series
calibrated to FX stylised facts: vol clustering, fat tails, the intraday
double-hump, weekend gaps, news jumps, and a shared USD factor so DXY genuinely
agrees with the majors. It exists to prove the **engine** works end to end and
to supply the no-edge control.

**It is not a market.** Any expectancy it prints is a property of the generator,
not a forecast. Point `--source csv` at real M1 history before you believe a
single number.

---

## Known limits

- One position per symbol at a time. Portfolio-level netting across the four
  pairs is modelled in `RiskConfig` but not yet enforced across symbols.
- Swap is charged per calendar day held, not per 17:00 NY rollover crossing,
  and triple-swap Wednesday is not modelled.
- Spreads are session medians. Real spreads spike around releases; the cost
  sensitivity sweep is there to show how much that matters.
- No news calendar. `JUDAS_BREAK` and the killzones approximate session
  behaviour, not scheduled releases.
- Pine caps a script at 500 boxes, so trade overlays are emitted in chunks of
  450 and the HTML chart is the better viewer for a full ledger.
