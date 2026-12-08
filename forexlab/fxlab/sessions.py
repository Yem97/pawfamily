"""DST-aware FX session / killzone tagging.

Sessions are defined in *exchange local time* and converted through
zoneinfo, so London's 07:00 killzone stays 07:00 in London across both
BST and GMT. Defining killzones in fixed UTC (what most published
indicators do) silently shifts them by an hour twice a year.
"""
from __future__ import annotations
import numpy as np
import pandas as pd

LONDON = "Europe/London"
NEWYORK = "America/New_York"
TOKYO = "Asia/Tokyo"
SYDNEY = "Australia/Sydney"

# (name, tz, start_hour, end_hour) - end exclusive, local wall clock
SESSION_WINDOWS = [
    ("asia",   TOKYO,   9, 15),
    ("london", LONDON,  8, 17),
    ("ny",     NEWYORK, 8, 17),
]

# Narrow high-probability windows (ICT "killzones"), local wall clock.
KILLZONES = [
    ("asia_kz",       TOKYO,   9, 11),
    ("london_kz",     LONDON,  7, 10),
    ("ny_am_kz",      NEWYORK, 8, 11),
    ("ny_pm_kz",      NEWYORK, 13, 16),   # London close reversal window
    ("london_close",  LONDON,  15, 17),
]


def _local_hour(idx: pd.DatetimeIndex, tz: str) -> np.ndarray:
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    return idx.tz_convert(tz).hour.to_numpy()


def _local_dow(idx: pd.DatetimeIndex, tz: str) -> np.ndarray:
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    return idx.tz_convert(tz).dayofweek.to_numpy()


def tag(idx: pd.DatetimeIndex) -> pd.DataFrame:
    """Return a frame of boolean session/killzone flags plus a coarse label."""
    out = {}
    for name, tz, h0, h1 in SESSION_WINDOWS:
        h, d = _local_hour(idx, tz), _local_dow(idx, tz)
        out[name] = (h >= h0) & (h < h1) & (d < 5)
    for name, tz, h0, h1 in KILLZONES:
        h, d = _local_hour(idx, tz), _local_dow(idx, tz)
        out[name] = (h >= h0) & (h < h1) & (d < 5)

    df = pd.DataFrame(out, index=idx)

    # Coarse label used for spread lookup.
    label = np.full(len(idx), "offhours", dtype=object)
    label[df["asia"].to_numpy()] = "asia"
    label[df["london"].to_numpy()] = "london"
    label[df["ny"].to_numpy()] = "ny"
    label[(df["london"] & df["ny"]).to_numpy()] = "london_ny"
    df["session"] = label

    # Rollover: 17:00-18:00 New York. Spreads blow out; never hold an entry here.
    nyh = _local_hour(idx, NEWYORK)
    df["rollover"] = nyh == 17
    df["in_killzone"] = df[[k[0] for k in KILLZONES]].any(axis=1)
    return df


def asian_range(h1: pd.DataFrame) -> pd.DataFrame:
    """Per-day Asian-session high/low, forward-filled onto each bar.

    Shifted by one bar so a bar can never see a range that includes itself.
    """
    flags = tag(h1.index)
    day = h1.index.tz_convert(TOKYO).normalize() if h1.index.tz else h1.index.normalize()
    m = flags["asia"].to_numpy()
    hi = pd.Series(np.where(m, h1["high"].to_numpy(), np.nan), index=h1.index)
    lo = pd.Series(np.where(m, h1["low"].to_numpy(), np.nan), index=h1.index)
    g = pd.Series(day, index=h1.index)
    res = pd.DataFrame({
        "asia_high": hi.groupby(g).cummax(),
        "asia_low": lo.groupby(g).cummin(),
    })
    return res.ffill().shift(1)
