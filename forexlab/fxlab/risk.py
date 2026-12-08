"""Position sizing, stop placement and portfolio-level risk limits."""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np

from .instruments import Instrument


def pip_value_usd(inst: Instrument, price: float, lots: float = 1.0) -> float:
    """USD value of one pip, for an account denominated in USD.

    XXX/USD  -> pip * contract_size                 (quote is USD)
    USD/XXX  -> pip * contract_size / price         (quote is foreign)
    """
    notional_pip = inst.pip * inst.contract_size * lots
    if inst.quote_ccy == "USD":
        return notional_pip
    return notional_pip / max(price, 1e-9)


def size_for_risk(inst: Instrument, price: float, stop_pips: float,
                  risk_usd: float, min_lots=0.01, max_lots=100.0,
                  lot_step=0.01) -> float:
    """Lots such that a stop-out loses ~`risk_usd`. Rounded DOWN to the
    broker lot step, so realised risk never exceeds the budget."""
    if stop_pips <= 0:
        return 0.0
    pv = pip_value_usd(inst, price, 1.0)
    raw = risk_usd / (stop_pips * pv)
    lots = np.floor(raw / lot_step) * lot_step
    return float(np.clip(lots, 0.0, max_lots)) if lots >= min_lots else 0.0


@dataclass
class RiskConfig:
    risk_pct: float = 0.5              # % of equity risked per trade
    # Research default: risk a constant fraction of the STARTING equity,
    # not of the running balance. Compounding makes position size depend
    # on the equity path, which (a) makes every statistic depend on the
    # order the trades happened to arrive in and (b) can drive size to
    # zero after a bad run, silently truncating the sample - which is
    # exactly what it did here before this was fixed. R-multiples are
    # unaffected either way; set compound=True only to model a live
    # account's growth.
    compound: bool = False
    ruin_pct: float = 90.0             # stop and flag if equity falls this far
    max_concurrent: int = 4
    max_per_symbol: int = 1
    max_correlated_risk_pct: float = 1.5   # total risk across dollar-aligned trades
    daily_loss_stop_pct: float = 2.0   # stand down for the rest of the day
    max_spread_mult: float = 2.5       # skip entries when spread > this x normal
    block_rollover: bool = True
    # Stop: the wider of a structural level and an ATR floor, so a stop is
    # never parked inside the noise band of the instrument.
    stop_atr_mult: float = 1.1
    stop_buffer_atr: float = 0.25
    min_stop_atr: float = 0.6
    max_stop_atr: float = 3.5
    # A stop smaller than a few round trips cannot pay, whatever the
    # signal quality: the spread, commission and slippage consume the
    # whole risk unit. On M1 the ATR-derived stop is often 2-3 pips
    # against a ~2.7 pip round trip, which is why most published
    # low-timeframe results are arithmetically impossible. The floor is
    # expressed as a multiple of the full round-trip cost.
    min_stop_cost_mult: float = 8.0
    # Targets
    tp1_r: float = 1.0
    tp2_r: float = 2.0
    tp1_fraction: float = 0.5          # scale out half at TP1
    move_to_be_at_r: float = 1.0       # breakeven after TP1
    trail_atr_mult: float = 0.0        # 0 disables the ATR trail
    time_stop_bars: int = 0            # 0 disables
    min_rr: float = 1.3                # reject setups whose structure target
                                       # does not pay at least this
