"""
market_data.py — Market data integration for property valuation.

Provides comparable sales and tax assessment data for supported US counties.

Data availability:
  - Tax assessment records: public record for Harris TX, Los Angeles CA, Cook IL
  - Comparable sales: no free API available (Zillow deprecated 2021; MLS not public).
    Stub implementation returns empty list; override _fetch_comparable_sales()
    with a paid API (Bridge Interactive, etc.) when available.

LIMITATION: Automated comparable sales data requires a paid API subscription.
When comps are unavailable, the fallback is the county tax assessment value.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from decimal import Decimal
from types import EllipsisType
from typing import List, Optional

from assethold.property.property_model import Property
from assethold.returns import amount


class MarketDataError(Exception):
    """Raised when market data retrieval fails unrecoverably."""


@dataclass
class ComparableSale:
    """A single comparable property sale record."""

    address: str
    lat: float
    lon: float
    sale_price: float
    sale_date: str          # ISO-8601 date string
    building_sqft: int
    distance_m: float       # distance from subject property (metres)

    @property
    def price_per_sqft(self) -> Optional[float]:
        """Sale price per square foot, or None if sqft is zero."""
        if not self.building_sqft:
            return None
        return self.sale_price / self.building_sqft


@dataclass
class MarketDataResult:
    """Aggregated market data for a property valuation."""

    assessed_value: Optional[float]
    comparable_sales: List[ComparableSale]
    median_comp_price: Optional[float]
    median_price_per_sqft: Optional[float]
    data_source: str          # "comparable_sales" | "tax_assessment_fallback"
    county_supported: bool    # True if assessor integration is available


def sale_medians(
    sales: List[ComparableSale], supplied: dict | EllipsisType = ...,
) -> tuple[Optional[float], Optional[float]]:
    """Compute independent medians from a list of comparable sales.

    Require finite positive prices and nonnegative whole square feet. Zero
    area omits the rate. An empty list gives two missing medians. Optional
    finite medians in the supplied dict must agree to the cent. Omit the
    dict when no medians were supplied.
    """
    if not isinstance(sales, list) or not all(isinstance(s, ComparableSale) for s in sales):
        raise ValueError("not available: invalid comparable_sales")
    if supplied is ...:
        supplied = {}
    if not isinstance(supplied, dict):
        raise ValueError("not available: invalid supplied medians")
    prices = []
    rates = []
    for sale in sales:
        value = amount(sale.sale_price, "sale_price")
        area = amount(sale.building_sqft, "building_sqft")
        if value <= 0:
            raise ValueError("not available: invalid sale_price")
        if area < 0 or not area.is_integer():
            raise ValueError("not available: invalid building_sqft")
        prices.append(Decimal(str(value)))
        if area:
            rates.append(value / area)
    # Average the middle pair in decimal before passing the median to the screen.
    price = float(statistics.median(prices)) if prices else None
    rate = statistics.median(rates) if rates else None
    medians = {"median_comp_price": price, "median_price_per_sqft": rate}
    for name, actual in medians.items():
        if name not in supplied:
            continue
        stated = amount(supplied[name], name)
        if actual is None or round(stated, 2) != round(actual, 2):
            raise ValueError(
                f"not available: {name} disagrees with comparable_sales"
            )
    return price, rate


class MarketDataProvider:
    """
    Retrieves market data (assessment values and comparable sales) for
    a given property.

    For supported counties the tax assessment value is fetched from
    public records.  Comparable sales currently require a paid API;
    _fetch_comparable_sales() returns an empty list by default.
    """

    def get_market_data(
        self,
        property_: Property,
        radius_m: float = 1_000.0,
    ) -> MarketDataResult:
        """
        Build a MarketDataResult for the given property.

        Steps:
          1. Fetch tax assessment value (or None for unsupported counties).
          2. Fetch comparable sales within radius_m.
          3. Compute median comp price and price/sqft.
          4. Set data_source label.

        Args:
            property_:  Subject property.
            radius_m:   Search radius for comparable sales (metres).

        Returns:
            MarketDataResult

        Raises:
            MarketDataError: on unrecoverable data-fetch failure.
        """
        try:
            assessed = self._fetch_tax_assessment(property_)
            comps = self._fetch_comparable_sales(property_, radius_m)
        except Exception as exc:
            raise MarketDataError(
                f"Failed to fetch market data for {property_.address!r}: {exc}"
            ) from exc

        county_supported = bool(
            property_.county and property_.state
            and self._is_supported_county(property_.county, property_.state)
        )

        median_price, median_psf = sale_medians(comps)
        source = "comparable_sales" if comps else "tax_assessment_fallback"

        return MarketDataResult(
            assessed_value=assessed,
            comparable_sales=comps,
            median_comp_price=median_price,
            median_price_per_sqft=median_psf,
            data_source=source,
            county_supported=county_supported,
        )

    # ------------------------------------------------------------------
    # Data-fetch stubs (override / patch for live data)
    # ------------------------------------------------------------------

    def _fetch_tax_assessment(
        self, property_: Property
    ) -> Optional[float]:
        """
        Return the assessed value from county public records.

        Default stub: returns property.assessed_value if already populated,
        else None.  Override to scrape supported county web portals.

        Supported county portals (initial set):
          - Harris County TX:    https://hcad.org/
          - Los Angeles County:  https://assessor.lacounty.gov/
          - Cook County IL:      https://www.cookcountyassessor.com/
        """
        return property_.assessed_value

    def _fetch_comparable_sales(
        self,
        property_: Property,
        radius_m: float,
    ) -> List[ComparableSale]:
        """
        Return recent comparable sales within radius_m of the property.

        Default stub: returns empty list.

        NOTE: Automated comp data requires a paid API subscription.
        Zillow Zestimate API was deprecated in 2021. MLS data is not
        publicly available. Bridge Interactive and similar providers offer
        comp data via paid API — integrate by overriding this method.
        """
        return []

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _is_supported_county(self, county: str, state: str) -> bool:
        """Return True for counties with supported assessor integrations."""
        supported = {
            ("harris", "TX"),
            ("los angeles", "CA"),
            ("cook", "IL"),
        }
        return (county.lower(), state.upper()) in supported
