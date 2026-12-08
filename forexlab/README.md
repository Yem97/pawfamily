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

### Position size does not compound (by default)

Sizing risks a constant fraction of the **starting** equity, not of the
running balance. Compounding makes every statistic depend on the order
the trades happened to arrive in, and — found the hard way here — it can
drive size to zero after a bad run and silently truncate the test: an
early version reported EURUSD M1 over "1.73 years" of a 2-year window
and nobody would have noticed why. R-multiples are identical either way.

Ruin is now detected and reported rather than hidden: `equity_ruined`
and `ruin_date` appear in `summary.csv`. Set `RiskConfig.compound=True`
to model a live account's growth instead.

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

### What the synthetic run actually showed

20 cells, 4 pairs x 5 timeframes, **94,386 trades**, every cell past the
500-trade floor. The shape of the result is the interesting part:

| timeframe | expectancy, best to worst pair |
|---|---|
| H4 | +0.27 / +0.24 / +0.18 / +0.17 R — all four positive, SQN 6.5–8.6 |
| H1 | +0.40 / +0.15 / +0.06 / +0.06 R |
| M15 | +0.28 / +0.09 / −0.01 / −0.09 R |
| M5 | +0.27 / +0.02 / −0.07 / −0.14 R |
| M1 | +0.27 / −0.02 / −0.10 / −0.19 R |

Expectancy decays monotonically with timeframe, and six cells
(EURUSD M15/M5/M1, GBPUSD M5/M1, USDJPY M1) **ruined the account**. That
is the cost structure asserting itself: the edge per trade shrinks as
the holding period shrinks, while the spread stays the same size. The
pairs that survive fast timeframes are the ones with few enough signals
that each still clears the cost floor.

Treat the positive H4 numbers as a property of the generator's regime
drift, not a forecast. The decay pattern, though, is a real feature of
trading costs and will reappear on real data.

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

## Putting it on a chart

### TradingView (where Pine runs)

`out/pine/signal_projector.pine` is the one you want. It draws the trade
**at the bar the setup confirms**, projected forward — a BUY/SELL label
carrying score, entry, stop and target, a red box from entry down to the
stop and a green box from entry up to the target. You decide from the
box. Once price reaches one level or the other the box settles itself:
solid green if the target came first, faded red if the stop did.

1. Open your chart on tradingview.com, e.g. `FX:EURUSD`, 4H.
2. **Pine Editor** at the bottom → **Open** → **New blank indicator**.
3. Select all, paste the file, **Save**, **Add to chart**.
4. Add `TVC:DXY` as a second symbol if the dollar filter says "no feed".
5. Right-click the chart → **Add alert** → condition `fxlab Signal
   Projector` → `fxlab any setup` → **Once per bar close**. Never "once
   per bar": that fires intrabar on a candle that can still change.

Set **Round-trip cost (pips)** to your own broker's spread plus
commission plus slippage. It is the single input that most changes what
the indicator will and will not take, because it sets the floor under
the stop.

A decision panel sits top-right: structure, dollar regime, killzone,
best side, score against your threshold, reward:risk, and a plain
SETUP / WAIT verdict.

### heatcharting.com, gocharting.com and other platforms

**Pine Script only runs on TradingView.** Those sites are different
products with their own scripting, so there is no way to load a `.pine`
file into them — the language is not portable, and neither is the
drawing API the script uses.

Three honest options:

* Run the indicator on TradingView and trade wherever you like.
* Export the setups and draw them on any chart that imports
  annotations: `out/<SYM>_<TF>_trades.csv` has signal time, entry, stop
  and target for every trade.
* If your platform exposes a custom-indicator API, the logic in
  `fxlab/engine.py` is the specification; porting it is a few hundred
  lines. Tell me which API and I will write it.

### Seeing it before you commit

Every HTML chart has a **signal view** button. It redraws each trade as
a box projected forward from the bar the setup fired, with the outcome
line hidden — exactly what the Pine script shows live, on history you
can scroll. Flip to **outcome view** to see where each one actually
ended.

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
