"""Instrument specs. Pip sizes, typical costs, trading hours.

Costs are deliberately pessimistic (retail-ECN-plus) so results are not
flattered.  Override per-broker via `Instrument.replace(...)`.
"""
from __future__ import annotations
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Instrument:
    symbol: str
    pip: float              # price change of 1 pip
    digits: int
    # Median spread in pips, by session. FX spreads widen hard at rollover.
    spread_london: float
    spread_ny: float
    spread_asia: float
    spread_offhours: float
    commission_pips: float  # round-turn commission expressed in pips
    slippage_pips: float    # per side, market orders
    swap_pips_long: float   # per day, negative = cost
    swap_pips_short: float
    contract_size: float = 100_000.0
    quote_ccy: str = "USD"
    base_ccy: str = "EUR"
    tradable: bool = True   # DXY is an index: signal-only, not tradable

    def replace(self, **kw) -> "Instrument":
        return replace(self, **kw)

    def spread(self, session: str) -> float:
        return {
            "london": self.spread_london,
            "ny": self.spread_ny,
            "london_ny": min(self.spread_london, self.spread_ny),
            "asia": self.spread_asia,
        }.get(session, self.spread_offhours)


MAJORS = {
    "EURUSD": Instrument("EURUSD", 1e-4, 5, 0.6, 0.7, 1.1, 2.2, 0.7, 0.3,
                         -0.55, 0.15, base_ccy="EUR", quote_ccy="USD"),
    "GBPUSD": Instrument("GBPUSD", 1e-4, 5, 0.9, 1.1, 1.8, 3.4, 0.7, 0.5,
                         -0.70, 0.20, base_ccy="GBP", quote_ccy="USD"),
    "USDJPY": Instrument("USDJPY", 1e-2, 3, 0.8, 0.9, 1.0, 2.6, 0.7, 0.4,
                         0.95, -1.45, base_ccy="USD", quote_ccy="JPY"),
    "USDCAD": Instrument("USDCAD", 1e-4, 5, 1.3, 1.1, 2.4, 4.0, 0.7, 0.6,
                         0.10, -0.60, base_ccy="USD", quote_ccy="CAD"),
    "DXY":    Instrument("DXY", 1e-2, 3, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                         0.0, 0.0, tradable=False, base_ccy="USD", quote_ccy="USD"),
}

# Which leg of the pair the USD sits on. Drives the DXY confirmation gate.
USD_SIDE = {"EURUSD": "quote", "GBPUSD": "quote", "USDJPY": "base", "USDCAD": "base"}


def get(symbol: str) -> Instrument:
    try:
        return MAJORS[symbol.upper()]
    except KeyError:
        raise KeyError(f"unknown instrument {symbol!r}; known: {sorted(MAJORS)}")
