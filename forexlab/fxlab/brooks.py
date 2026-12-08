"""Al Brooks bar-by-bar price action.

The pieces that actually carry edge in his framework and can be coded
without discretion:

  always_in       the side a trader must be on: set by a strong-close
                  breakout bar, held until the opposite one appears
  trend_bar       body >= 0.62 of range, close in the far third
  doji            body <= 0.25 of range (no conviction - stand aside)
  ii / ioi        inside-inside and inside-outside-inside breakout setups
  H1/H2/H3, L1/L2/L3
                  numbered pullback-leg entries. H2 in a bull trend and L2
                  in a bear trend are his highest-frequency good setups;
                  H1/L1 in a tight channel are usually traps
  tight_channel   consecutive bars overlapping heavily with a one-way tilt
                  (do NOT counter-trend trade these)
  measured_move   projection of leg 1 from the end of the pullback
"""
from __future__ import annotations
import numpy as np
import pandas as pd

from .indicators import ema, atr as _atr


def analyze(df: pd.DataFrame, atr_s: pd.Series | None = None,
            ema_len: int = 20) -> pd.DataFrame:
    a = (atr_s if atr_s is not None else _atr(df, 14))
    o, h, l, c = (df[x].to_numpy() for x in ("open", "high", "low", "close"))
    n = len(df)
    rng = np.where((h - l) > 0, h - l, np.nan)
    body = c - o
    body_frac = np.abs(body) / rng
    close_pos = (c - l) / rng

    trend_up = (body_frac >= 0.62) & (close_pos >= 0.66) & (body > 0)
    trend_dn = (body_frac >= 0.62) & (close_pos <= 0.34) & (body < 0)
    doji = body_frac <= 0.25

    ph, pl = np.r_[np.nan, h[:-1]], np.r_[np.nan, l[:-1]]
    inside = (h <= ph) & (l >= pl)
    outside = (h > ph) & (l < pl)
    ii = inside & np.r_[False, inside[:-1]]
    ioi = inside & np.r_[False, outside[:-1]] & np.r_[False, False, inside[:-2]]

    e = ema(df.close, ema_len).to_numpy()

    # ---- always-in: flips only on a strong-close bar that also breaks the
    # prior bar's extreme in the same direction. Sticky by design.
    ai = np.zeros(n, np.int8)
    state = 0
    for i in range(n):
        if trend_up[i] and h[i] > ph[i] and c[i] > e[i]:
            state = 1
        elif trend_dn[i] and l[i] < pl[i] and c[i] < e[i]:
            state = -1
        ai[i] = state

    # ---- numbered pullback legs -----------------------------------------
    # A pullback "episode" opens when a bar makes a lower high after the
    # trend has posted a fresh extreme, and closes when that extreme is
    # exceeded. The leg count lives inside one episode - without this the
    # counter ratchets up and sits pinned at its cap for the whole trend.
    hcount = np.zeros(n, np.int8)
    lcount = np.zeros(n, np.int8)
    hn = ln = 0
    leg_open_h = leg_open_l = False
    ep_h = ep_l = False               # episode active?
    hh = -np.inf; ll = np.inf
    prev_ai = 0
    for i in range(1, n):
        if ai[i] != prev_ai:          # trend flip -> full reset
            hn = ln = 0
            leg_open_h = leg_open_l = ep_h = ep_l = False
            hh, ll = h[i], l[i]
            prev_ai = ai[i]

        if ai[i] > 0:                                   # bull: count H legs
            if h[i] > hh:
                hh = h[i]
                if ep_h:                                # trend resumed
                    ep_h = False; hn = 0; leg_open_h = False
            elif h[i] < ph[i]:
                ep_h = True; leg_open_h = True
            if ep_h and leg_open_h and h[i] > ph[i]:
                hn = min(hn + 1, 4); hcount[i] = hn; leg_open_h = False
            ln = 0; ep_l = False; ll = l[i]
        elif ai[i] < 0:                                 # bear: count L legs
            if l[i] < ll:
                ll = l[i]
                if ep_l:
                    ep_l = False; ln = 0; leg_open_l = False
            elif l[i] > pl[i]:
                ep_l = True; leg_open_l = True
            if ep_l and leg_open_l and l[i] < pl[i]:
                ln = min(ln + 1, 4); lcount[i] = ln; leg_open_l = False
            hn = 0; ep_h = False; hh = h[i]

    # ---- tight channel: heavy bar overlap with a consistent tilt ---------
    ov = np.minimum(h, ph) - np.maximum(l, pl)
    overlap_frac = np.where(rng > 0, ov / rng, 0.0)
    # A channel needs BOTH heavy overlap and a consistent one-way tilt;
    # overlap alone also describes a flat chop, which trades differently.
    slope = pd.Series(e).diff().rolling(5).mean().to_numpy()
    tilt = np.abs(slope) > 0.15 * a.to_numpy()
    tight = (pd.Series(overlap_frac).rolling(5).mean().to_numpy() > 0.70) & tilt

    # ---- measured move from the last impulse leg ------------------------
    lead = pd.Series(np.abs(body)).rolling(10).max().shift(1).to_numpy()
    mm_up = c + lead
    mm_dn = c - lead

    return pd.DataFrame({
        "trend_bar_up": trend_up, "trend_bar_dn": trend_dn, "doji": doji,
        "inside": inside, "outside": outside, "ii": ii, "ioi": ioi,
        "always_in": ai, "h_count": hcount, "l_count": lcount,
        "tight_channel": tight, "body_frac": body_frac, "close_pos": close_pos,
        "mm_up": mm_up, "mm_dn": mm_dn, "ema": e,
    }, index=df.index)
