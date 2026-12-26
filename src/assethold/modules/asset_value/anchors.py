# ABOUTME: Fundamental anchor formulas, one per asset-class method (issue #44).
# ABOUTME: Each returns the income yield, real growth and price gap the projection uses.
"""Fundamental anchors.

Every rate is a decimal fraction per year (0.02 = 2 %/yr). ``valuation_gap`` is
today's price relative to its fundamental anchor minus one (0.25 = 25 % above
the anchor); ``None`` means the class has no price anchor (cash). Formulas and
their sources are listed in ``docs/asset_value_method.md``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Anchor:
    """Inputs to the building-block projection for one asset class."""

    income_yield: float
    real_growth: float
    valuation_gap: float | None
    reverts: bool = True
    diagnostics: dict[str, float] = field(default_factory=dict)


def _finite(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return value


def _positive(name: str, value: float) -> float:
    value = _finite(name, value)
    if value <= 0.0:
        raise ValueError(f"{name} must be > 0, got {value!r}")
    return value


def _rate(name: str, value: float) -> float:
    value = _finite(name, value)
    if value <= -1.0:
        raise ValueError(f"{name} must be > -1 (a decimal rate), got {value!r}")
    return value


def fisher_real_rate(nominal_rate: float, inflation: float) -> float:
    """Exact Fisher relation: (1 + nominal) / (1 + inflation) - 1."""
    return (1.0 + _rate("nominal_rate", nominal_rate)) / (1.0 + _rate("inflation", inflation)) - 1.0


def trailing_real_bond_yield(
    *, nominal_yield: float, cpi: float, cpi_prior: float, years: float = 10.0
) -> float:
    """Nominal yield less the trailing annualized CPI inflation (a difference, not Fisher).

    inflation = (cpi / cpi_prior) ** (1 / years) - 1, with ``cpi_prior`` read
    ``years`` earlier. This is the backward-looking real 10-year yield of
    Shiller's "Excess CAPE Yield" column (``ie_data.xls``, sheet Data, column Q),
    which the tests reproduce; pass the result as ``real_bond_yield`` of
    ``equity_cape``. A forward-looking yield such as TIPS is a different input.
    """
    nominal = _finite("nominal_yield", nominal_yield)
    ratio = _positive("cpi", cpi) / _positive("cpi_prior", cpi_prior)
    inflation = ratio ** (1.0 / _positive("years", years)) - 1.0
    return nominal - inflation


def real_price(nominal_price: float, cpi: float, cpi_base: float) -> float:
    """Nominal price restated in base-period money: price * cpi_base / cpi."""
    return _positive("nominal_price", nominal_price) * _positive("cpi_base", cpi_base) / _positive("cpi", cpi)


def equity_cape(
    *,
    cape: float,
    cape_long_run_mean: float,
    real_bond_yield: float,
    dividend_yield: float,
    real_earnings_growth: float,
) -> Anchor:
    """Equities: CAPE against its long-run mean; earnings yield against real bonds."""
    cape = _positive("cape", cape)
    mean = _positive("cape_long_run_mean", cape_long_run_mean)
    earnings_yield = 1.0 / cape
    return Anchor(
        income_yield=_rate("dividend_yield", dividend_yield),
        real_growth=_rate("real_earnings_growth", real_earnings_growth),
        valuation_gap=cape / mean - 1.0,
        diagnostics={
            "earnings_yield": earnings_yield,
            "excess_earnings_yield": earnings_yield - _rate("real_bond_yield", real_bond_yield),
        },
    )


def bond_real_yield(
    *,
    nominal_yield: float,
    expected_inflation: float,
    neutral_real_rate: float,
    modified_duration: float,
) -> Anchor:
    """Bonds held to maturity: return is the real yield; the gap is vs the neutral rate.

    The price gap is the first-order duration estimate -D * (real yield - neutral);
    it is reported, not reverted, because a bond held to maturity returns its yield.
    """
    real = fisher_real_rate(nominal_yield, expected_inflation)
    gap = real - _rate("neutral_real_rate", neutral_real_rate)
    duration = _positive("modified_duration", modified_duration)
    return Anchor(
        income_yield=real,
        real_growth=0.0,
        valuation_gap=-duration * gap,
        reverts=False,
        diagnostics={"real_yield": real, "real_yield_gap": gap},
    )


def housing_rent(
    *,
    rent_to_price: float,
    rent_to_price_long_run_mean: float,
    cost_ratio: float,
    real_rent_growth: float,
    price_to_income: float,
    price_to_income_long_run_mean: float,
) -> Anchor:
    """Housing: rent-to-price against its long-run mean; price-to-income as a check."""
    rtp = _positive("rent_to_price", rent_to_price)
    rtp_mean = _positive("rent_to_price_long_run_mean", rent_to_price_long_run_mean)
    cost = _finite("cost_ratio", cost_ratio)
    if not 0.0 <= cost < 1.0:
        raise ValueError(f"cost_ratio must be in [0, 1), got {cost!r}")
    pti = _positive("price_to_income", price_to_income)
    pti_mean = _positive("price_to_income_long_run_mean", price_to_income_long_run_mean)
    return Anchor(
        income_yield=rtp * (1.0 - cost),
        real_growth=_rate("real_rent_growth", real_rent_growth),
        valuation_gap=rtp_mean / rtp - 1.0,
        diagnostics={"price_to_income_gap": pti / pti_mean - 1.0},
    )


def housing_user_cost(
    *,
    risk_free_rate: float,
    mortgage_rate: float,
    property_tax_rate: float,
    income_tax_rate: float,
    depreciation_rate: float,
    expected_appreciation: float,
    risk_premium: float,
) -> float:
    """Annual user cost of owner-occupied housing per unit of house value.

    u = r_rf + omega - tau * (r_m + omega) + delta - g + gamma, from
    Himmelberg, Mayer and Sinai (2005), FRB New York Staff Report no. 218,
    printed page 7. Rates are nominal decimal fractions per year; ``g`` is the
    expected nominal appreciation. A second check on ``housing_rent``: the
    paper compares price-to-rent with 1/u rather than with its own long-run
    mean.
    """
    tau = _finite("income_tax_rate", income_tax_rate)
    if not 0.0 <= tau < 1.0:
        raise ValueError(f"income_tax_rate must be in [0, 1), got {tau!r}")
    omega = _finite("property_tax_rate", property_tax_rate)
    return (
        _rate("risk_free_rate", risk_free_rate)
        + omega
        - tau * (_rate("mortgage_rate", mortgage_rate) + omega)
        + _finite("depreciation_rate", depreciation_rate)
        - _rate("expected_appreciation", expected_appreciation)
        + _finite("risk_premium", risk_premium)
    )


def equilibrium_price_to_rent(**user_cost_inputs: float) -> float:
    """No-arbitrage price-to-rent multiple P/R = 1/u (same source, page 7)."""
    u = housing_user_cost(**user_cost_inputs)
    if u <= 0.0:
        raise ValueError(f"user cost must be > 0 for a price-to-rent multiple, got {u!r}")
    return 1.0 / u


def real_price_reversion(
    *,
    nominal_price: float,
    cpi: float,
    cpi_base: float,
    real_price_long_run_mean: float,
    carry_yield: float,
    real_drift: float,
) -> Anchor:
    """Gold and commodities: real price against its long-run mean real price."""
    now = real_price(nominal_price, cpi, cpi_base)
    mean = _positive("real_price_long_run_mean", real_price_long_run_mean)
    return Anchor(
        income_yield=_rate("carry_yield", carry_yield),
        real_growth=_rate("real_drift", real_drift),
        valuation_gap=now / mean - 1.0,
        diagnostics={"real_price": now},
    )


def cash_tbill(*, tbill_yield: float, expected_inflation: float, neutral_real_rate: float) -> Anchor:
    """Cash: the T-bill yield against inflation (Fisher); no price anchor."""
    real = fisher_real_rate(tbill_yield, expected_inflation)
    return Anchor(
        income_yield=real,
        real_growth=0.0,
        valuation_gap=None,
        reverts=False,
        diagnostics={"real_yield": real, "real_yield_gap": real - _rate("neutral_real_rate", neutral_real_rate)},
    )


METHODS = {
    "equity_cape": equity_cape,
    "bond_real_yield": bond_real_yield,
    "housing_rent": housing_rent,
    "real_price_reversion": real_price_reversion,
    "cash_tbill": cash_tbill,
}
