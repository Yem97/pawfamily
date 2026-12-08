"""Cross-consistent synthetic FX minute data.

This exists so the whole pipeline can be validated end-to-end *before*
real history is attached. It is calibrated to reproduce the stylised
facts that matter for the strategies in this repo:

  * near-zero return autocorrelation but strong volatility clustering
  * fat tails (kurtosis well above 3)
  * the FX intraday volatility double-hump (London open, NY overlap)
  * weekend closure and a Sunday-open gap
  * a shared USD factor, so DXY genuinely leads/agrees with the majors

Results produced on this data measure whether the ENGINE works.
They are NOT a performance claim about real markets.
"""
from __future__ import annotations
import numpy as np
import pandas as pd
from scipy.signal import lfilter

# DXY basket weights (ICE). SEK/CHF folded into a residual factor.
DXY_W = {"EUR": 0.576, "JPY": 0.136, "GBP": 0.119, "CAD": 0.091, "OTH": 0.078}

# Relative intraday activity by UTC hour (Asia quiet -> London open spike ->
# London/NY overlap peak -> NY afternoon fade -> rollover lull).
HOUR_VOL = np.array([
    0.55, 0.50, 0.62, 0.70, 0.62, 0.58, 0.75, 1.15,   # 00-07
    1.45, 1.40, 1.25, 1.10, 1.30, 1.70, 1.65, 1.35,   # 08-15
    1.05, 0.70, 0.55, 0.50, 0.48, 0.50, 0.52, 0.55,   # 16-23
])

# Annualised vol of each currency's own factor, roughly matching realised
# majors vol once differenced (EURUSD ~7%, GBPUSD ~9%, USDJPY ~9%, USDCAD ~7%).
FACTOR_VOL = {"USD": 0.055, "EUR": 0.045, "GBP": 0.062, "JPY": 0.060,
              "CAD": 0.042, "OTH": 0.050}

START_PX = {"EURUSD": 1.1050, "GBPUSD": 1.2750, "USDJPY": 132.40,
            "USDCAD": 1.3420, "DXY": 101.80}


def fx_minute_index(start: str, end: str) -> pd.DatetimeIndex:
    """Minute grid with the FX week: Sun 21:00 UTC -> Fri 21:00 UTC."""
    idx = pd.date_range(start, end, freq="1min", tz="UTC", inclusive="left")
    dow, hour = idx.dayofweek.to_numpy(), idx.hour.to_numpy()
    open_ = ~(
        (dow == 5)                                 # Saturday
        | ((dow == 6) & (hour < 21))               # Sunday before the open
        | ((dow == 4) & (hour >= 21))              # Friday after the close
    )
    return idx[open_]


def _ar1(n: int, phi: float, sigma: float, rng) -> np.ndarray:
    """Fast AR(1) via an IIR filter (C-level recursion)."""
    eps = rng.standard_normal(n) * sigma
    return lfilter([1.0], [1.0, -phi], eps)


def _factor_returns(n: int, ann_vol: float, hour_mult: np.ndarray, rng) -> np.ndarray:
    """Per-minute log returns: regime drift + clustered, fat-tailed vol."""
    mins_per_year = 252 * 24 * 60
    base = ann_vol / np.sqrt(mins_per_year)

    # Stochastic log-vol: AR(1) with a ~3-day half-life.
    half_life_min = 3 * 24 * 60
    phi = 0.5 ** (1.0 / half_life_min)
    logvol = _ar1(n, phi, 0.45 * np.sqrt(1 - phi**2), rng)
    vol = base * hour_mult * np.exp(logvol - 0.5 * np.var(logvol))

    # Slow trend/range regime: OU drift with a ~12-day half-life, so the
    # series genuinely alternates between trending and mean-reverting legs.
    # Kept small: a persistent per-minute drift aggregates coherently and
    # will manufacture momentum that real FX does not have. 0.02 puts H1
    # return autocorrelation in the +-0.05 band observed on the majors.
    phi_d = 0.5 ** (1.0 / (12 * 24 * 60))
    drift = _ar1(n, phi_d, 0.02 * base * np.sqrt(1 - phi_d**2), rng)

    # Student-t(5) innovations -> excess kurtosis without exploding variance.
    nu = 5.0
    t = rng.standard_t(nu, n) * np.sqrt((nu - 2) / nu)

    # Scheduled-news jumps. Concentrated in the 12:00-15:00 UTC data window,
    # these produce the displacement / stop-run behaviour the order-block and
    # liquidity-sweep logic is built to detect, and fatten the tails at H1+.
    news = (hour_mult > 1.25).astype(float)
    lam = 2.5e-5 * (1.0 + 6.0 * news)
    hit = rng.random(n) < lam
    jump = np.zeros(n)
    k = hit.sum()
    jump[hit] = rng.standard_normal(k) * base * 55.0 * rng.choice([1.0, 1.6], k)
    return drift + vol * t + jump


def generate(start="2014-01-01", end="2025-01-01", seed=20240101
             ) -> dict[str, pd.DataFrame]:
    """Return {symbol: M1 OHLCV DataFrame} for the four majors plus DXY."""
    rng = np.random.default_rng(seed)
    idx = fx_minute_index(start, end)
    n = len(idx)
    hour_mult = HOUR_VOL[idx.hour.to_numpy()]

    # Currency log-level factors. A pair is the difference of two factors,
    # which is what makes the cross-correlations internally consistent.
    f = {c: np.cumsum(_factor_returns(n, v, hour_mult, rng))
         for c, v in FACTOR_VOL.items()}

    legs = {"EURUSD": ("EUR", "USD"), "GBPUSD": ("GBP", "USD"),
            "USDJPY": ("USD", "JPY"), "USDCAD": ("USD", "CAD")}
    series = {s: START_PX[s] * np.exp(f[b] - f[q]) for s, (b, q) in legs.items()}

    dxy_log = sum(w * (f["USD"] - f[c]) for c, w in DXY_W.items())
    series["DXY"] = START_PX["DXY"] * np.exp(dxy_log)

    out = {}
    for sym, close in series.items():
        out[sym] = _to_ohlc(close, idx, rng)
    return out


def _to_ohlc(close: np.ndarray, idx: pd.DatetimeIndex, rng) -> pd.DataFrame:
    """Build minute bars from a close path.

    Intrabar extremes come from a Brownian-bridge extension: a bar's wick
    scales with that minute's own realised move, so quiet minutes get
    tight bars and volatile minutes get long wicks.
    """
    n = len(close)
    open_ = np.empty(n)
    open_[0] = close[0]
    open_[1:] = close[:-1]

    # Sunday-open and post-news gaps.
    gap = np.zeros(n)
    mins = idx.tz_convert("UTC").tz_localize(None).to_numpy(
        dtype="datetime64[m]").astype(np.int64)
    newweek = np.r_[True, np.diff(mins) > 1]
    gap[newweek] = rng.normal(0, 0.0012, newweek.sum())
    open_ = open_ * (1 + gap)

    body = np.abs(close - open_)
    scale = np.maximum(body, 1e-9) * (0.55 + 0.9 * np.abs(rng.standard_normal(n)))
    up = rng.random(n) * scale
    dn = rng.random(n) * scale
    high = np.maximum(open_, close) + up
    low = np.minimum(open_, close) - dn

    vol = (20 + 180 * (body / np.maximum(np.median(body), 1e-12))
           ).clip(1, 5000).astype("float64")
    return pd.DataFrame({"open": open_, "high": high, "low": low,
                         "close": close, "volume": vol}, index=idx)
