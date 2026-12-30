"""
valuation.py — Spatial factor screening valuation model.

Produces an ESTIMATED RANGE for a US property based on:
  1. A base value (median comparable sale price or tax assessment).
  2. A spatial adjustment percentage derived from GIS factor scores.
  3. A confidence band applied symmetrically around the adjusted mid-point.

IMPORTANT DISCLAIMER:
  Output is an estimated screening range, NOT a certified real-estate appraisal.
  Do not use this output as the sole basis for purchase, financing, or legal
  decisions. Always consult a licensed appraiser for formal valuations.

Methodology:
  spatial_adjustment_pct = (composite_score - 0.5) * MAX_ADJUSTMENT_PCT * 2
  adjusted_mid           = base_value * (1 + spatial_adjustment_pct / 100)
  range_half_width       = adjusted_mid * confidence_band_pct
  low                    = adjusted_mid - range_half_width
  high                   = adjusted_mid + range_half_width
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from types import EllipsisType
from typing import Dict

from assethold.property.market_data import (
    ComparableSale,
    MarketDataResult,
    sale_medians,
)
from assethold.property.property_model import Property
from assethold.property.spatial_factors import SpatialFactors
from assethold.returns import amount


# Maximum spatial adjustment (±%) applied when composite_score = 0 or 1
_MAX_ADJUSTMENT_PCT: float = 15.0
_FACTORS = ("flood_zone", "traffic", "school", "transit", "park", "commercial")

# Screening assumptions, reported alongside the estimate.
_MAX_AGE_DAYS = 365
_RECENT_DAYS = 180
_NEARBY_M = 1000
_MAX_SPREAD = Decimal("0.20")
CONFIDENCE_RULES = (
    "These are screening assumptions. "
    f"High confidence requires at least three sales, all within {_RECENT_DAYS} days "
    f"and {_NEARBY_M:,} m. The price range across all sales must be at most "
    f"{_MAX_SPREAD:.0%} of their median. "
    f"Sales older than {_MAX_AGE_DAYS} days make the estimate unavailable."
)

# Confidence band half-width by confidence level
_CONFIDENCE_BANDS: Dict[str, float] = {
    "high": 0.05,    # ±5 %
    "medium": 0.10,  # ±10 %
    "low": 0.20,     # ±20 %
}

_DISCLAIMER = (
    "This is an estimated range produced by a spatial factor screening model "
    "for informational purposes only. It is NOT a certified real-estate "
    "appraisal and should not be used as the sole basis for any purchase, "
    "financing, insurance, or legal decision. Consult a licensed appraiser "
    "for a formal valuation."
)


class ValuationError(Exception):
    """Raised when a valuation cannot be computed."""


@dataclass
class ValuationResult:
    """
    Estimated value range for a property.

    All monetary values are in USD.
    """

    estimated_value_low: float
    estimated_value_high: float
    estimated_value_mid: float

    base_value: float              # anchor before spatial adjustment
    spatial_adjustment_pct: float  # positive = premium, negative = discount

    confidence: str                # "high" | "medium" | "low"
    data_source: str               # from MarketDataResult.data_source

    factor_scores: Dict[str, float]  # individual spatial scores
    disclaimer: str
    as_of: str | None = None
    assumptions: tuple[str, ...] = _FACTORS


class ValuationEngine:
    """
    Computes a screening-level value range for a property.

    Args:
        max_adjustment_pct:  Maximum spatial adjustment percentage (default 15 %).
    """

    def __init__(self, max_adjustment_pct: float = _MAX_ADJUSTMENT_PCT) -> None:
        self._max_adj = max_adjustment_pct

    def estimate(
        self,
        property_: Property,
        spatial_factors: SpatialFactors,
        market_data: MarketDataResult,
        as_of: date | EllipsisType = ...,
    ) -> ValuationResult:
        """
        Produce a ValuationResult for the given property.

        Args:
            property_:       Subject Property.
            spatial_factors: SpatialFactors with finite scores in [0, 1].
            market_data:     MarketDataResult with sales or a positive assessment.
            as_of:           Calendar date without time. Omit to use today.

        Returns:
            ValuationResult with estimated range and factor breakdown.

        Raises:
            ValuationError: if any required input is missing or invalid.
        """
        if not isinstance(property_, Property):
            raise ValuationError("not available: invalid property")
        if not isinstance(spatial_factors, SpatialFactors):
            raise ValuationError("not available: invalid spatial_factors")
        base_value = self._select_base_value(market_data)
        if as_of is ...:
            as_of = date.today()
        confidence = self._determine_confidence(market_data, as_of, base_value)
        band = _CONFIDENCE_BANDS[confidence]

        factor_scores = {}
        for factor in (*_FACTORS, "composite"):
            name = f"{factor}_score"
            try:
                score = amount(getattr(spatial_factors, name), name)
            except ValueError as exc:
                raise ValuationError(str(exc)) from exc
            if not 0 <= score <= 1:
                raise ValuationError(f"not available: invalid {name}")
            factor_scores[factor] = score
        composite = factor_scores.pop("composite")
        spatial_adj_pct = self._compute_spatial_adjustment(composite)
        adjusted_mid = base_value * (1.0 + spatial_adj_pct / 100.0)
        low = adjusted_mid * (1.0 - band)
        high = adjusted_mid * (1.0 + band)

        return ValuationResult(
            estimated_value_low=round(low, 2),
            estimated_value_high=round(high, 2),
            estimated_value_mid=round(adjusted_mid, 2),
            base_value=base_value,
            spatial_adjustment_pct=round(spatial_adj_pct, 3),
            confidence=confidence,
            data_source=market_data.data_source,
            factor_scores=factor_scores,
            disclaimer=_DISCLAIMER,
            as_of=as_of.isoformat(),
        )

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _select_base_value(self, market_data: MarketDataResult) -> float:
        """
        Choose the base value anchor.

        Require a market result with valid comparable sales or, when the
        list is empty, a finite positive county tax assessment.
        """
        if not isinstance(market_data, MarketDataResult):
            raise ValuationError("not available: invalid market_data")
        try:
            supplied = {k: v for k, v in vars(market_data).items() if v is not None}
            price, _ = sale_medians(market_data.comparable_sales, supplied)
            if price is not None:
                return price
            if market_data.assessed_value is not None:
                assessment = amount(market_data.assessed_value, "assessed_value")
                if assessment <= 0:
                    raise ValuationError("not available: invalid assessed_value")
                return assessment
        except ValueError as exc:
            raise ValuationError(str(exc)) from exc
        raise ValuationError(
            "not available: missing base value (no sales or assessed_value)"
        )

    def _compute_spatial_adjustment(self, composite_score: float) -> float:
        """
        Map composite_score [0, 1] to an adjustment percentage [-max, +max].

        composite_score = 0.5 → 0 % adjustment (neutral)
        composite_score = 1.0 → +max_adjustment_pct
        composite_score = 0.0 → -max_adjustment_pct
        """
        return (composite_score - 0.5) * self._max_adj * 2.0

    def _determine_confidence(
        self, market_data: MarketDataResult, as_of: date, median: float
    ) -> str:
        """Apply screening assumptions to a market result and a date without time.

        Prices and the median (assessment for an empty list) must be finite
        and positive. Distances must be finite and nonnegative. Each ISO sale
        date must be 0 to 365 days old. High confidence requires at least three
        sales, all within 180 days and 1,000 m. The range across all prices
        must be at most 20% of their median.
        """
        if not isinstance(market_data, MarketDataResult):
            raise ValuationError("not available: invalid market_data")
        if type(as_of) is not date:
            raise ValuationError("not available: invalid as_of date")
        sales = market_data.comparable_sales
        if not isinstance(sales, list) or not all(
            isinstance(s, ComparableSale) for s in sales
        ):
            raise ValuationError("not available: invalid comparable_sales")
        try:
            median = amount(median, "median")
            prices = [amount(s.sale_price, "sale_price") for s in sales]
            distances = [amount(s.distance_m, "distance_m") for s in sales]
        except ValueError as exc:
            raise ValuationError(str(exc)) from exc
        if median <= 0:
            raise ValuationError("not available: invalid median")
        if not sales:
            return "low"
        if min(prices) <= 0:
            raise ValuationError("not available: invalid sale_price")
        if min(distances) < 0:
            raise ValuationError("not available: invalid distance_m")
        ages = []
        for sale in sales:
            try:
                age = (as_of - date.fromisoformat(sale.sale_date)).days
            except (TypeError, ValueError) as exc:
                raise ValuationError("not available: invalid sale_date") from exc
            if age < 0:
                raise ValuationError("not available: future sale_date")
            if age > _MAX_AGE_DAYS:
                raise ValuationError(
                    f"not available: stale sale_date exceeds {_MAX_AGE_DAYS} days"
                )
            ages.append(age)
        # Subtract decimal amounts so a spread exactly on the limit qualifies
        # without rounding a slightly excessive spread down to the limit.
        spread = Decimal(str(max(prices))) - Decimal(str(min(prices)))
        if (
            len(sales) >= 3
            and max(ages) <= _RECENT_DAYS
            and max(distances) <= _NEARBY_M
            and spread <= _MAX_SPREAD * Decimal(str(median))
        ):
            return "high"
        return "medium" if len(sales) >= 2 else "low"
