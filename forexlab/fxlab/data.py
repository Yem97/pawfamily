"""Data I/O and resampling.

Canonical in-memory form: a DataFrame indexed by a tz-aware UTC
DatetimeIndex with float columns open/high/low/close and volume.
Everything downstream assumes bars are *closed* (the bar stamped 10:00
covers 10:00:00-10:00:59 and is only knowable at 10:01).
"""
from __future__ import annotations
from pathlib import Path
import numpy as np
import pandas as pd

TIMEFRAMES = {"M1": "1min", "M5": "5min", "M15": "15min", "M30": "30min",
              "H1": "1h", "H4": "4h", "D1": "1D"}
TF_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}
OHLC = ["open", "high", "low", "close"]

_ALIASES = {
    "date": "ts", "datetime": "ts", "time": "ts", "timestamp": "ts",
    "date_time": "ts", "gmt time": "ts", "local time": "ts",
    "o": "open", "h": "high", "l": "low", "c": "close",
    "bidopen": "open", "bidhigh": "high", "bidlow": "low", "bidclose": "close",
    "vol": "volume", "tickvol": "volume", "tick_volume": "volume", "v": "volume",
}


def normalize(df: pd.DataFrame) -> pd.DataFrame:
    """Coerce an arbitrary OHLC table into canonical form."""
    df = df.rename(columns={c: _ALIASES.get(str(c).strip().lower(),
                                            str(c).strip().lower())
                            for c in df.columns})
    if "ts" in df.columns:
        ts = pd.to_datetime(df["ts"], utc=True, format="mixed")
        df = df.drop(columns=["ts"]).set_index(ts)
    else:
        df.index = pd.to_datetime(df.index, utc=True)
    df.index.name = "ts"

    missing = [c for c in OHLC if c not in df.columns]
    if missing:
        raise ValueError(f"missing OHLC column(s): {missing}; got {list(df.columns)}")
    if "volume" not in df.columns:
        df["volume"] = np.nan

    df = df[OHLC + ["volume"]].astype("float64")
    df = df[~df.index.duplicated(keep="last")].sort_index()

    # Integrity: a bar whose high < low, or whose open/close sit outside the
    # range, is corrupt. Drop rather than silently trade it.
    bad = (df.high < df.low) | (df.open > df.high) | (df.open < df.low) \
        | (df.close > df.high) | (df.close < df.low)
    if bad.any():
        df = df[~bad]
    return df.dropna(subset=OHLC)


def load_csv(path: str | Path) -> pd.DataFrame:
    p = Path(path)
    reader = pd.read_parquet if p.suffix.lower() in (".parquet", ".pq") else pd.read_csv
    return normalize(reader(p))


def resample(m1: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Aggregate to a higher timeframe. H4 is anchored to 00:00 UTC."""
    if tf == "M1":
        return m1
    rule = TIMEFRAMES[tf]
    kw = {} if tf == "D1" else {"origin": "epoch"}
    out = m1.resample(rule, label="left", closed="left", **kw).agg(
        {"open": "first", "high": "max", "low": "min", "close": "last",
         "volume": "sum"})
    return out.dropna(subset=OHLC)


def align_to(src: pd.DataFrame, target_index: pd.DatetimeIndex,
             cols: list[str] | None = None) -> pd.DataFrame:
    """Project a slower series onto a faster index without look-ahead.

    A bar stamped T on the slow frame is only *complete* after its own
    period ends, so it is shifted forward one slow period before the
    as-of merge. This is the single most common source of inflated
    multi-timeframe backtests.
    """
    cols = cols or list(src.columns)
    s = src[cols].copy()
    if len(s.index) > 1:
        period = s.index.to_series().diff().median()
        s.index = s.index + period
    return s.reindex(s.index.union(target_index)).ffill().reindex(target_index)
