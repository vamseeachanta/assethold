from __future__ import annotations

from datetime import date
from math import isfinite
from pathlib import Path

import pandas as pd

from assethold.modules.workflow_io import (
    current_input_file,
    record_outputs,
    section,
    write_json,
    write_summary,
    write_text,
)
from assethold.modules.workflow_report import write_html_report
from assethold.property.market_data import ComparableSale, MarketDataResult, sale_medians
from assethold.property.property_model import Property, PropertyType, ZoningClass
from assethold.property.spatial_factors import FloodZone, SpatialFactors, TrafficLevel
from assethold.property.valuation import CONFIDENCE_RULES, ValuationEngine, ValuationError, ValuationResult
from assethold.property.valuation_report import ValuationReport


def screen(estimated_value_mid: float | None, screening: dict | None = None) -> tuple[str, dict]:
    """Return the screening verdict and its details for a valuation.

    Without a minimum there is no verdict.
    """
    screening = screening or {}
    raw = screening.get("min_value")
    unavailable = {"reasons": ["not available: invalid estimate or min_value"]}
    try:
        min_value = None if raw is None else float(raw)
        mid = float(estimated_value_mid) if estimated_value_mid is not None else None
    except (ValueError, TypeError):
        return "NOT_AVAILABLE", unavailable
    reasons = []
    if mid is None or not isfinite(mid) or (min_value is not None and not isfinite(min_value)):
        return "NOT_AVAILABLE", unavailable
    if min_value is None:
        return "NO_VERDICT", {"estimated_value_mid": mid, "min_value": None,
                              "reasons": ["no verdict: no min_value supplied"]}
    if mid < min_value:
        reasons.append(f"estimated_value_mid below min_value {min_value}")
    details = {"estimated_value_mid": mid, "min_value": min_value, "reasons": reasons}
    return ("FLAG" if reasons else "PASS"), details


class PropertyWorkflow:
    """Run a deterministic property valuation screening report from cfg."""

    def router(self, cfg: dict) -> dict:
        settings = section(cfg, "property")
        outputs = settings["outputs"]

        summary: dict | ValuationResult
        try:
            property_ = self._property(settings["subject"])
            spatial = self._spatial_factors(settings["spatial_factors"])
            market = self._market_data(settings["market_data"])
            as_of = date.fromisoformat(str(settings.get("data_as_of", date.today())))
            valuation = ValuationEngine().estimate(property_, spatial, market, as_of)
        except (ValuationError, KeyError, TypeError, ValueError) as exc:
            reason = str(exc)
            if not reason.startswith("not available"):
                reason = f"not available: invalid or missing input {reason}"
            status = "NOT_AVAILABLE"
            details = {"estimated_value_mid": None, "reasons": [reason]}
            summary = {"estimated_value_low": None, "estimated_value_high": None,
                       "confidence": "not available", **details}
            markdown = f"# Property Valuation Screening Report\n\n{reason}\n"
            tables = {}
        else:
            status, details = screen(valuation.estimated_value_mid, settings.get("screening"))
            summary = valuation
            markdown = ValuationReport(property_, spatial, market, valuation).to_markdown()
            tables = {
                "Valuation": pd.DataFrame([{
                    "estimated_value_low": valuation.estimated_value_low,
                    "estimated_value_mid": valuation.estimated_value_mid,
                    "estimated_value_high": valuation.estimated_value_high,
                    "base_value": valuation.base_value,
                    "spatial_adjustment_pct": valuation.spatial_adjustment_pct,
                    "as_of": valuation.as_of,
                    "confidence": valuation.confidence,
                    "confidence_rules": CONFIDENCE_RULES,
                    "data_source": valuation.data_source,
                }]),
                "Spatial factor scores": pd.DataFrame([
                    {"factor": k, "score": v, "basis": "assumption"}
                    for k, v in valuation.factor_scores.items()
                ]),
            }

        report_file = write_text(outputs["report_md"], markdown)
        summary_file = write_json(outputs["summary_json"], summary)
        out_dir = Path(outputs["report_md"]).parent
        screening_path = outputs.get("screening_json") or str(out_dir / "screening.json")
        screening_file = write_summary(screening_path, screening_status=status, details=details)

        written = [report_file, summary_file, screening_file]
        source = current_input_file()
        if source is not None:  # no input file on the embed path: no report
            written.append(write_html_report(
                outputs.get("report_html") or str(out_dir / "report.html"),
                title="Property valuation screen",
                screening_status=status,
                tables=tables,
                input_file=source,
                details=details,
                data_as_of=settings.get("data_as_of"),
            ))

        return record_outputs(cfg, "property", written)

    def _property(self, data: dict) -> Property:
        zoning = data.get("zoning")
        return Property(
            address=str(data["address"]),
            lat=float(data["lat"]),
            lon=float(data["lon"]),
            parcel_id=data.get("parcel_id"),
            zoning=ZoningClass(zoning) if zoning else None,
            lot_size_sqft=data.get("lot_size_sqft"),
            building_sqft=data.get("building_sqft"),
            property_type=PropertyType(data.get("property_type", "residential")),
            year_built=data.get("year_built"),
            assessed_value=data.get("assessed_value"),
            county=data.get("county"),
            state=data.get("state"),
        )

    def _spatial_factors(self, data: dict) -> SpatialFactors:
        return SpatialFactors(
            flood_zone=FloodZone(data["flood_zone"]),
            flood_zone_score=float(data["flood_zone_score"]),
            traffic_aadt=int(data["traffic_aadt"]),
            traffic_level=TrafficLevel(data["traffic_level"]),
            traffic_score=float(data["traffic_score"]),
            school_rating=float(data["school_rating"]),
            school_score=float(data["school_score"]),
            transit_distance_m=float(data["transit_distance_m"]),
            transit_score=float(data["transit_score"]),
            park_distance_m=float(data["park_distance_m"]),
            park_score=float(data["park_score"]),
            commercial_distance_m=float(data["commercial_distance_m"]),
            commercial_score=float(data["commercial_score"]),
            composite_score=float(data["composite_score"]),
        )

    def _market_data(self, data: dict) -> MarketDataResult:
        if not data.get("comparable_sales"):
            raise ValuationError("not available: missing comparable_sales")
        for sale in data["comparable_sales"]:
            for key in ("sale_date", "sale_price", "distance_m", "building_sqft"):
                if sale.get(key) is None:
                    raise ValuationError(f"not available: missing {key}")
            if int(sale["building_sqft"]) <= 0:
                raise ValuationError("not available: invalid building_sqft")
        comps = [
            ComparableSale(
                address=str(comp["address"]),
                lat=float(comp["lat"]),
                lon=float(comp["lon"]),
                sale_price=float(comp["sale_price"]),
                sale_date=str(comp["sale_date"]),
                building_sqft=int(comp["building_sqft"]),
                distance_m=float(comp["distance_m"]),
            )
            for comp in data["comparable_sales"]
        ]
        price, rate = sale_medians(comps, data)
        return MarketDataResult(
            assessed_value=data.get("assessed_value"),
            comparable_sales=comps,
            median_comp_price=price,
            median_price_per_sqft=rate,
            data_source="comparable_sales",
            county_supported=bool(data.get("county_supported")),
        )
