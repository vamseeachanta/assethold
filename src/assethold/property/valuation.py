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
from math import isfinite
from typing import Dict

from assethold.property.property_model import Property
from assethold.property.spatial_factors import SpatialFactors
from assethold.property.market_data import MarketDataResult, sale_medians


# Maximum spatial adjustment (±%) applied when composite_score = 0 or 1
_MAX_ADJUSTMENT_PCT: float = 15.0

# Screening assumptions, reported alongside the estimate.
_MAX_AGE_DAYS = 365
_RECENT_DAYS = 180
_NEARBY_M = 1000
_MAX_SPREAD = 0.20
CONFIDENCE_RULES = (
    f"High confidence requires at least three sales within {_RECENT_DAYS} days "
    f"and {_NEARBY_M:,} m, with a price range at most {_MAX_SPREAD:.0%} of the median. "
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
    assumptions: tuple[str, ...] = ("flood_zone", "traffic", "school", "transit", "park", "commercial")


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
        as_of: date | None = None,
    ) -> ValuationResult:
        """
        Produce a ValuationResult for the given property.

        Args:
            property_:       Subject property.
            spatial_factors: Output from SpatialFactorExtractor.
            market_data:     Output from MarketDataProvider.
            as_of:           Date for measuring sale ages, defaulting to today.

        Returns:
            ValuationResult with estimated range and factor breakdown.

        Raises:
            ValuationError: if no base value is available.
        """
        base_value = self._select_base_value(market_data)

        spatial_adj_pct = self._compute_spatial_adjustment(
            spatial_factors.composite_score
        )

        adjusted_mid = base_value * (1.0 + spatial_adj_pct / 100.0)

        as_of = as_of or date.today()
        confidence = self._determine_confidence(market_data, as_of, base_value)
        band = _CONFIDENCE_BANDS[confidence]

        low = adjusted_mid * (1.0 - band)
        high = adjusted_mid * (1.0 + band)

        factor_scores = {
            "flood_zone": spatial_factors.flood_zone_score,
            "traffic": spatial_factors.traffic_score,
            "school": spatial_factors.school_score,
            "transit": spatial_factors.transit_score,
            "park": spatial_factors.park_score,
            "commercial": spatial_factors.commercial_score,
        }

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

        Priority: median comparable sale price → assessed value.
        Raises ValuationError if neither is available.
        """
        try:
            price, _ = sale_medians(market_data.comparable_sales, vars(market_data))
        except ValueError as exc:
            raise ValuationError(str(exc)) from exc
        if price is not None:
            return price
        if market_data.assessed_value is not None:
            return market_data.assessed_value
        raise ValuationError(
            "not available: missing base value "
            "(median comp price and assessed value are both None)"
        )

    def _compute_spatial_adjustment(self, composite_score: float) -> float:
        """
        Map composite_score [0, 1] to an adjustment percentage [-max, +max].

        composite_score = 0.5 → 0 % adjustment (neutral)
        composite_score = 1.0 → +max_adjustment_pct
        composite_score = 0.0 → -max_adjustment_pct
        """
        return (composite_score - 0.5) * self._max_adj * 2.0

    def _determine_confidence(self, market_data: MarketDataResult, as_of: date, median: float) -> str:
        """Screening assumptions, measured against the valuation date.

        Reject sales over 365 days old. High requires at least three sales
        within 180 days and 1 km, with price range at most 20% of the median.
        """
        sales = market_data.comparable_sales
        if not sales:
            return "low"
        ages = []
        for sale in sales:
            if not isfinite(sale.sale_price) or sale.sale_price <= 0:
                raise ValuationError("not available: invalid sale_price")
            if not isfinite(sale.distance_m) or sale.distance_m < 0:
                raise ValuationError("not available: invalid distance_m")
            try:
                age = (as_of - date.fromisoformat(sale.sale_date)).days
            except (TypeError, ValueError) as exc:
                raise ValuationError("not available: invalid sale_date") from exc
            if age < 0:
                raise ValuationError("not available: future sale_date")
            if age > _MAX_AGE_DAYS:
                raise ValuationError(f"not available: stale sale_date exceeds {_MAX_AGE_DAYS} days")
            ages.append(age)
        prices = [sale.sale_price for sale in sales]
        if (
            len(sales) >= 3
            and max(ages) <= _RECENT_DAYS
            and max(sale.distance_m for sale in sales) <= _NEARBY_M
            and max(prices) - min(prices) <= _MAX_SPREAD * median
        ):
            return "high"
        return "medium" if len(sales) >= 2 else "low"
