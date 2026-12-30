"""property writes a verdict to screening.json and a self-contained report.html (issue #29).

Verdict from the plan on #29: FLAG when the mid estimate is below
``screening.min_value`` when set, NO_VERDICT without a threshold. The workflow's own
``summary_json`` output holds the valuation and keeps its content, so the
verdict file is ``screening.json`` (declared as ``outputs.screening_json``).
"""

import json
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
import yaml

from assethold.modules.property.property import PropertyWorkflow, screen
from assethold.modules.workflow_io import input_file, output_root
from assethold.property.valuation import ValuationError

EXAMPLE = Path("examples/workflows/property/input.yml")


def _cfg(tmp_path, screening=None, **extra_outputs):
    cfg = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))  # SYNTHETIC subject
    cfg["property"]["outputs"] = {
        "report_md": str(tmp_path / "out" / "valuation.md"),
        "summary_json": str(tmp_path / "out" / "valuation.json"),
        **extra_outputs,
    }
    if screening is not None:
        cfg["property"]["screening"] = screening
    return cfg


@pytest.mark.parametrize(
    "path",
    [EXAMPLE, Path("src/assethold/base_configs/modules/property/property.yml")],
)
def test_property_workflow_uses_the_invented_grid(path):
    settings = yaml.safe_load(path.read_text(encoding="utf-8"))["property"]
    sites = [settings["subject"], *settings["market_data"]["comparable_sales"]]
    # One subject and three comparisons, within three 0.001° steps of (1, -2).
    assert len(sites) == 4
    assert all(site["address"].startswith("Demo Site ") for site in sites)
    assert all(
        abs(site["lat"] - 1) <= 0.003 and abs(site["lon"] + 2) <= 0.003
        for site in sites
    )


def test_property_template_values_the_dated_snapshot(tmp_path):
    template = Path("src/assethold/base_configs/modules/property/property.yml")
    cfg = yaml.safe_load(template.read_text(encoding="utf-8"))
    with output_root(str(tmp_path)):
        PropertyWorkflow().router(cfg)
    result = json.loads((tmp_path / cfg["property"]["outputs"]["summary_json"]).read_text())
    assert result["confidence"] == "high"
    assert result["as_of"] == "2025-03-31"


def test_screen_has_no_verdict_without_a_threshold():
    status, details = screen(300000.0, None)
    assert status == "NO_VERDICT"
    assert "min_value" in details["reasons"][0]


@pytest.mark.parametrize("min_value, expected", [(250000.0, "PASS"), (300000.0, "PASS"),
                                                 (300000.01, "FLAG")])
def test_screen_compares_the_mid_estimate_with_min_value(min_value, expected):
    status, details = screen(300000.0, {"min_value": min_value})
    assert status == expected
    assert details["min_value"] == min_value
    assert bool(details["reasons"]) is (expected == "FLAG")


def test_router_writes_screening_and_report_with_an_input_file(tmp_path):
    cfg = _cfg(tmp_path)
    source = tmp_path / "input.yml"
    source.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with input_file(str(source)):
        out = PropertyWorkflow().router(cfg)
    screening = json.loads((tmp_path / "out" / "screening.json").read_text(encoding="utf-8"))
    assert screening["screening_status"] == "NO_VERDICT"
    valuation = json.loads((tmp_path / "out" / "valuation.json").read_text(encoding="utf-8"))
    assert "screening_status" not in valuation
    # 315,000 × [1 + (0.81 - 0.5) × 0.30] = 344,295.
    assert valuation["estimated_value_mid"] == 344295
    assert screening["details"]["estimated_value_mid"] == valuation["estimated_value_mid"]
    report = tmp_path / "out" / "report.html"
    recorded = out["outputs"]["property"]
    assert str(report) in recorded and str(tmp_path / "out" / "screening.json") in recorded
    page = report.read_text(encoding="utf-8")
    assert "NO_VERDICT" in page and "assumption" in page
    assert "estimated_value_mid" in page and "comparable_sales" in page
    assert "<script" not in page and "https://" not in page


def test_router_flags_below_min_value_and_skips_report_without_input_file(tmp_path):
    out = PropertyWorkflow().router(_cfg(tmp_path, screening={"min_value": 1.0e9}))
    screening = json.loads((tmp_path / "out" / "screening.json").read_text(encoding="utf-8"))
    assert screening["screening_status"] == "FLAG"
    assert not (tmp_path / "out" / "report.html").exists()
    assert str(tmp_path / "out" / "screening.json") in out["outputs"]["property"]


def test_medians_come_from_individual_sales(tmp_path):
    data = _cfg(tmp_path)["property"]["market_data"]
    data.pop("median_comp_price", None)
    data.pop("median_price_per_sqft", None)
    market = PropertyWorkflow()._market_data(data)
    # Prices sort to 310k, 315k, 335k. Ratios sort to 157.50, 158.974..., 163.41.
    assert market.median_comp_price == 315000
    assert market.median_price_per_sqft == pytest.approx(310000 / 1950)


@pytest.mark.parametrize("fault", [
    "median_comp_price", "median_price_per_sqft", "stale", "future",
    "sale_date", "distance_m", "sale_price", "comparable_sales",
])
def test_unusable_sales_cannot_pass(tmp_path, fault):
    cfg = _cfg(tmp_path, screening={"min_value": 1})
    market = cfg["property"]["market_data"]
    sales = market["comparable_sales"]
    market.pop("median_price_per_sqft", None)
    # The middle of [1, 1, 1] is 1, not 315,000. The middle ratio is 158.97.
    if fault == "median_comp_price":
        market[fault] = 315000
        for sale in sales:
            sale["sale_price"] = 1
    elif fault == "median_price_per_sqft":
        market[fault] = 157.5
    elif fault == "stale":
        sales[0]["sale_date"] = "2023-03-31"  # 731 days old
    elif fault == "future":
        sales[0]["sale_date"] = "2025-04-01"  # one day ahead
    elif fault == "comparable_sales":
        market[fault] = []
    else:
        sales[0].pop(fault)
    PropertyWorkflow().router(cfg)
    summary = json.loads((tmp_path / "out/screening.json").read_text())
    assert summary["screening_status"] == "NOT_AVAILABLE"
    reason = summary["details"]["reasons"][0]
    assert "not available" in reason and fault in reason
    valuation = json.loads((tmp_path / "out/valuation.json").read_text())
    assert valuation["estimated_value_mid"] is None
    assert reason in (tmp_path / "out/valuation.md").read_text()


@pytest.mark.parametrize("change", ["age", "distance", "spread", "count"])
def test_confidence_uses_sale_quality(tmp_path, change):
    cfg = _cfg(tmp_path)
    market = cfg["property"]["market_data"]
    market.pop("median_price_per_sqft", None)
    market.pop("median_comp_price", None)
    sales = market["comparable_sales"]

    def confidence():
        PropertyWorkflow().router(cfg)
        return json.loads((tmp_path / "out/valuation.json").read_text())["confidence"]

    # 3 sales within 75 days and 510 m, range 25k / 315k = 7.94%.
    assert confidence() == "high"
    if change == "age":
        sales[0]["sale_date"] = "2024-07-01"  # 273 days
    elif change == "distance":
        sales[0]["distance_m"] = 2000  # twice the 1 km radius
    elif change == "spread":
        sales[1]["sale_price"] = 625000  # range 315k / 315k = 100%
    else:
        sales.pop()  # 3 - 1 = 2 sales
    assert confidence() == "medium"
    if change == "count":
        # (310,000 + 335,000) / 2 = 322,500.
        assert json.loads((tmp_path / "out/valuation.json").read_text())["base_value"] == 322500


def test_only_used_sources_and_assumptions(tmp_path):
    cfg = _cfg(tmp_path)
    PropertyWorkflow().router(cfg)
    report = (tmp_path / "out/valuation.md").read_text()
    # No network requests. All six factors are supplied assumptions.
    assert not any(source in report for source in ("FEMA", "DOT", "NCES", "OpenStreetMap"))
    assert "comparable_sales" in report
    for factor in ("Flood", "Traffic", "School", "Transit", "Park", "Commercial"):
        assert any(factor in line and "assumption" in line for line in report.splitlines())


def test_input_refuses_mismatched_median_before_valuation(tmp_path):
    data = _cfg(tmp_path)["property"]["market_data"]
    # 310k < 315k < 335k, so 310k cannot be the median.
    data["median_comp_price"] = 310000
    with pytest.raises(ValueError, match="not available.*median_comp_price"):
        PropertyWorkflow()._market_data(data)


def test_absent_estimate_cannot_pass_a_threshold():
    # No numeric mid exists to compare with 1.
    status, details = screen(None, {"min_value": 1})
    assert status == "NOT_AVAILABLE"
    assert "not available" in details["reasons"][0]


def test_historical_valuation_discloses_date_and_confidence_rules(tmp_path):
    PropertyWorkflow().router(_cfg(tmp_path))
    # 31 March minus 15 January = 75 days. All three sales fall within 180 days.
    report = (tmp_path / "out/valuation.md").read_text()
    valuation = json.loads((tmp_path / "out/valuation.json").read_text())
    assert valuation["as_of"] == "2025-03-31"
    assert "2025-03-31" in report and "180 days" in report and "20%" in report


def test_market_data_rejects_invalid_scalars_before_conversion(tmp_path):
    market = _cfg(tmp_path)["property"]["market_data"]
    sale = market["comparable_sales"][0]
    workflow = PropertyWorkflow()
    for bad in (
        True, np.bool_(True), np.ma.masked, float("nan"), float("inf"), None,
        timedelta(days=1), np.timedelta64(1, "D"), datetime(2025, 3, 1),
        np.datetime64("2025-03-01"), 1 + 0j, np.complex128(1), "bad",
    ):
        for key in ("sale_price", "distance_m", "building_sqft", "lat", "lon", "sale_date"):
            row = {**sale, key: bad}
            with pytest.raises((ValueError, ValuationError), match=key):
                workflow._market_data({"comparable_sales": [row]})
        for key in ("median_comp_price", "median_price_per_sqft", "assessed_value"):
            with pytest.raises((ValueError, ValuationError), match=key):
                workflow._market_data({**market, key: bad})


def test_invalid_sale_or_infinite_area_is_unavailable(tmp_path):
    cfg = _cfg(tmp_path)
    sales = cfg["property"]["market_data"]["comparable_sales"]
    for invalid in (None, dict(sales[0], building_sqft=float("inf"))):
        sales[0] = invalid
        PropertyWorkflow().router(cfg)
        summary = json.loads((tmp_path / "out/screening.json").read_text())
        assert summary["screening_status"] == "NOT_AVAILABLE"


def test_confidence_reports_apply_the_screen_to_every_sale(tmp_path):
    cfg = _cfg(tmp_path)
    sales = cfg["property"]["market_data"]["comparable_sales"]
    for sale in sales:
        sale.update(sale_price=310000, sale_date="2025-03-01", distance_m=300)
    PropertyWorkflow().router(cfg)
    output = tmp_path / "out"
    assert json.loads((output / "valuation.json").read_text())["confidence"] == "high"

    # The fourth sale is 300 days old. All four have the same price and distance.
    sales.append(dict(sales[0], sale_date="2024-06-04"))
    source = tmp_path / "input.yml"
    source.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with input_file(str(source)):
        PropertyWorkflow().router(cfg)
    assert json.loads((output / "valuation.json").read_text())["confidence"] == "medium"
    for path in (output / "valuation.md", output / "report.html"):
        report = path.read_text(encoding="utf-8")
        assert "screening assumptions" in report.lower()
        assert "at least three sales, all within 180 days and 1,000 m" in report
        assert "price range across all sales" in report and "20%" in report


def test_confidence_includes_the_exact_spread_in_cents(tmp_path):
    cfg = _cfg(tmp_path)
    sales = cfg["property"]["market_data"]["comparable_sales"]
    # 110220.22 - 90180.18 = 20040.04 = 100200.20 / 5.
    for sale, price in zip(sales, (90180.18, 100200.20, 110220.22)):
        sale["sale_price"] = price
    PropertyWorkflow().router(cfg)
    output = tmp_path / "out/valuation.json"
    result = json.loads(output.read_text())
    assert result["confidence"] == "high"
    # 100200.20 × 1.093 = 109518.8186, then apply ±5% before rounding.
    assert result["estimated_value_low"] == 104042.88
    assert result["estimated_value_high"] == 114994.76

    sales[2]["sale_price"] = 110220.23
    PropertyWorkflow().router(cfg)
    assert json.loads(output.read_text())["confidence"] == "medium"

    # A limit of 20040.038 is below the 20040.04 spread even though both
    # round to the same number of cents.
    sales[2]["sale_price"] = 110220.22
    sales[1]["sale_price"] = 100200.19
    PropertyWorkflow().router(cfg)
    assert json.loads(output.read_text())["confidence"] == "medium"


def test_one_dollar_sales_without_a_supplied_median(tmp_path):
    cfg = _cfg(tmp_path)
    for sale in cfg["property"]["market_data"]["comparable_sales"]:
        sale["sale_price"] = 1
    PropertyWorkflow().router(cfg)
    # Median(1, 1, 1) = 1. Adjust by (0.81 - 0.5) × 30% = 9.3%, giving $1.09.
    valuation = json.loads((tmp_path / "out/valuation.json").read_text())
    assert valuation["estimated_value_mid"] == 1.09
