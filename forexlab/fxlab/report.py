"""Performance analytics.

Deliberately includes the metrics that expose a bad system, not just the
flattering ones: expectancy in R, profit factor, max drawdown in R and
in %, the longest losing run, MAE/MFE distributions (which say whether
stops and targets are placed sensibly), per-session and per-setup
breakdowns, and a cost-sensitivity sweep.
"""
from __future__ import annotations
import numpy as np
import pandas as pd


def summarize(led: pd.DataFrame, equity0: float = 100_000.0) -> dict:
    if led is None or led.empty:
        return {"trades": 0}
    r = led.r_multiple.to_numpy()
    pnl = led.pnl_usd.to_numpy()
    wins, losses = r[r > 0], r[r <= 0]
    eq = equity0 + np.cumsum(pnl)
    peak = np.maximum.accumulate(np.r_[equity0, eq])
    dd = (np.r_[equity0, eq] - peak) / peak
    cum_r = np.cumsum(r)
    r_peak = np.maximum.accumulate(np.r_[0, cum_r])
    r_dd = np.r_[0, cum_r] - r_peak

    gp, gl = wins.sum(), -losses.sum()
    streak = _longest_run(r <= 0)
    years = max((led.ts_out.max() - led.ts_in.min()).days / 365.25, 1e-9)

    return {
        "trades": int(len(led)),
        "win_rate_pct": round(100 * len(wins) / len(r), 2),
        "expectancy_R": round(float(r.mean()), 4),
        "expectancy_pips": round(float(led.pips.mean()), 2),
        "total_R": round(float(r.sum()), 2),
        "profit_factor": round(float(gp / gl), 3) if gl > 0 else np.inf,
        "avg_win_R": round(float(wins.mean()), 3) if len(wins) else 0.0,
        "avg_loss_R": round(float(losses.mean()), 3) if len(losses) else 0.0,
        "payoff_ratio": round(float(wins.mean() / -losses.mean()), 3)
                        if len(wins) and len(losses) and losses.mean() else 0.0,
        "net_pnl_usd": round(float(pnl.sum()), 2),
        "return_pct": round(100 * pnl.sum() / equity0, 2),
        "cagr_pct": round(100 * ((eq[-1] / equity0) ** (1 / years) - 1), 2),
        "max_dd_pct": round(100 * float(dd.min()), 2),
        "max_dd_R": round(float(r_dd.min()), 2),
        "sharpe_per_trade": round(float(r.mean() / r.std()), 3) if r.std() else 0.0,
        "sqn": round(float(np.sqrt(len(r)) * r.mean() / r.std()), 2) if r.std() else 0.0,
        "longest_loss_streak": int(streak),
        "avg_bars_held": round(float(led.bars_held.mean()), 1),
        "cost_pips_per_trade": round(float(
            led.cost_pips.mean() + led.spread_pips.mean()), 2),
        "expectancy_R_before_costs": round(float(
            ((led.pips + led.cost_pips + led.spread_pips - led.swap_pips)
             / _stop_pips(led)).mean()), 4),
        "mae_median_pips": round(float(led.mae_pips.median()), 1),
        "mfe_median_pips": round(float(led.mfe_pips.median()), 1),
        "years": round(years, 2),
        "trades_per_year": round(len(led) / years, 1),
    }


def _stop_pips(led: pd.DataFrame) -> pd.Series:
    """Stop distance in pips, recovered from pips / R.

    A scratch exit can leave r_multiple at exactly 0, which would divide
    by zero, so those rows fall back to the median stop rather than
    poisoning the mean with an infinity.
    """
    s = (led.pips / led.r_multiple.replace(0, np.nan)).abs()
    return s.fillna(s.median())


def _longest_run(mask: np.ndarray) -> int:
    best = cur = 0
    for v in mask:
        cur = cur + 1 if v else 0
        best = max(best, cur)
    return best


def by(led: pd.DataFrame, col: str) -> pd.DataFrame:
    if led.empty:
        return pd.DataFrame()
    g = led.groupby(col)
    out = pd.DataFrame({
        "trades": g.size(),
        "win%": (g.r_multiple.apply(lambda s: 100 * (s > 0).mean())).round(1),
        "exp_R": g.r_multiple.mean().round(3),
        "total_R": g.r_multiple.sum().round(1),
        "avg_bars": g.bars_held.mean().round(1),
    }).sort_values("total_R", ascending=False)
    return out


def cost_sensitivity(led: pd.DataFrame, extra_pips=(0.0, 0.5, 1.0, 2.0)
                     ) -> pd.DataFrame:
    """How much slack does the edge have? If one extra pip of cost kills it,
    it was never tradable."""
    stop = (led.pips / led.r_multiple.replace(0, np.nan)).abs()
    rows = []
    for x in extra_pips:
        r = (led.pips - x) / stop
        rows.append({"extra_cost_pips": x,
                     "expectancy_R": round(float(r.mean()), 4),
                     "total_R": round(float(r.sum()), 1),
                     "win_rate_pct": round(100 * float((r > 0).mean()), 1)})
    return pd.DataFrame(rows)


def monte_carlo(led: pd.DataFrame, n: int = 5000, seed: int = 7) -> dict:
    """Bootstrap the trade sequence: is the result distinguishable from luck?"""
    if led.empty:
        return {}
    r = led.r_multiple.to_numpy()
    rng = np.random.default_rng(seed)
    draws = rng.choice(r, size=(n, len(r)), replace=True)
    totals = draws.sum(axis=1)
    cum = np.cumsum(draws, axis=1)
    dds = (cum - np.maximum.accumulate(cum, axis=1)).min(axis=1)
    return {
        "mc_total_R_p05": round(float(np.percentile(totals, 5)), 1),
        "mc_total_R_p50": round(float(np.percentile(totals, 50)), 1),
        "mc_total_R_p95": round(float(np.percentile(totals, 95)), 1),
        "mc_prob_profitable": round(float((totals > 0).mean()), 3),
        "mc_max_dd_R_p95": round(float(np.percentile(dds, 5)), 1),
    }


def text_report(name: str, led: pd.DataFrame, equity0=100_000.0) -> str:
    s = summarize(led, equity0)
    if not s.get("trades"):
        return f"== {name} ==\n  no trades\n"
    L = [f"== {name} =="]
    order = ["trades", "trades_per_year", "years", "win_rate_pct",
             "expectancy_R", "expectancy_pips", "total_R", "profit_factor",
             "payoff_ratio", "avg_win_R", "avg_loss_R", "sqn",
             "sharpe_per_trade", "max_dd_R", "max_dd_pct", "return_pct",
             "cagr_pct", "longest_loss_streak", "cost_pips_per_trade",
             "mae_median_pips", "mfe_median_pips", "avg_bars_held"]
    for k in order:
        L.append(f"  {k:24s} {s[k]}")
    for k, v in monte_carlo(led).items():
        L.append(f"  {k:24s} {v}")
    L.append("\n  -- by setup --\n" + by(led, "setup").to_string())
    L.append("\n  -- by session --\n" + by(led, "session").to_string())
    L.append("\n  -- by exit --\n" + by(led, "exit_reason").to_string())
    L.append("\n  -- cost sensitivity --\n"
             + cost_sensitivity(led).to_string(index=False))
    return "\n".join(L) + "\n"
