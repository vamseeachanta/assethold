"""Fees and tax as caller inputs to the projection and the report (issue #45).

All inputs are SYNTHETIC (the fixture plus a caller-chosen cost block); the
expected values are worked by hand from the formula in
docs/asset_value_method.md, section "Fees and tax":

    g     = (1 + r) (1 - fee)            real factor after the fee
    N     = g (1 + inflation) - 1        nominal return after the fee
    N_tax = N (1 - tax)  if N > 0 else N  (no relief on a nominal loss)
    r_net = (1 + N_tax) / (1 + inflation) - 1

Hand values on the fixture (base scenario):
- cash r = 1.04/1.02 - 1 = 0.0196078; fee 0.005, no tax:
  1.0196078 x 0.995 - 1 = 0.0145098 -> 1.451 %/yr.
- cash with tax 0.25 on the nominal return, inflation 0.02:
  N = 1.0145098 x 1.02 - 1 = 0.0348000; N_tax = 0.0261000;
  1.0261/1.02 - 1 = 0.0059804 -> 0.598 %/yr.
- gold r = (5/3)^-0.1 - 1 = 0.6^0.1 - 1 = -0.0497998; fee 0.005, tax 0.25,
  inflation 0.02: N = 0.9502002 x 0.995 x 1.02 - 1 = -0.0356418 < 0, no tax:
  0.9502002 x 0.995 - 1 = -0.0545508 -> -5.455 %/yr.
"""

from __future__ import annotations

import copy
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from assethold.modules.asset_value import projection, report

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_inputs.yml"


def _spec(costs=None):
    spec = projection.load_inputs(FIXTURE)
    if costs is not None:
        spec["costs"] = copy.deepcopy(costs)
    return spec


def _row(rows, cname, scen="base"):
    return next(r for r in rows if r["asset_class"] == cname and r["scenario"] == scen)


def test_net_real_return_after_a_fee_only():
    hand = 1.04 / 1.02 * 0.995 - 1.0
    assert hand == pytest.approx(0.0145098, abs=1e-7)
    assert projection.net_real_return(1.04 / 1.02 - 1.0, fee_fraction_per_yr=0.005) == pytest.approx(hand, rel=1e-12)


def test_net_real_return_after_fee_and_tax_on_the_nominal_return():
    nominal = (1.04 / 1.02) * 0.995 * 1.02 - 1.0
    hand = (1.0 + nominal * 0.75) / 1.02 - 1.0
    assert hand == pytest.approx(0.0059804, abs=1e-7)
    got = projection.net_real_return(1.04 / 1.02 - 1.0, fee_fraction_per_yr=0.005,
                                     tax_rate_fraction=0.25, inflation_fraction_per_yr=0.02)
    assert got == pytest.approx(hand, rel=1e-12)


def test_no_tax_relief_on_a_nominal_loss():
    r = (5.0 / 3.0) ** -0.1 - 1.0
    got = projection.net_real_return(r, fee_fraction_per_yr=0.005, tax_rate_fraction=0.25,
                                     inflation_fraction_per_yr=0.02)
    assert got == pytest.approx((1.0 + r) * 0.995 - 1.0, rel=1e-12)
    assert got * 100.0 == pytest.approx(-5.455, abs=5e-4)


def test_zero_costs_leave_the_return_unchanged():
    assert projection.net_real_return(0.03) == 0.03


@pytest.mark.parametrize("kw", [
    {"fee_fraction_per_yr": -0.01},
    {"fee_fraction_per_yr": 1.0},
    {"tax_rate_fraction": 1.5},
    {"tax_rate_fraction": 0.2},  # tax without inflation
    {"tax_rate_fraction": 0.2, "inflation_fraction_per_yr": -1.0},
    {"fee_fraction_per_yr": float("nan")},
])
def test_bad_cost_inputs_refused(kw):
    with pytest.raises(ValueError):
        projection.net_real_return(0.03, **kw)


COSTS = {
    "basis": "SYNTHETIC: caller's own fee and tax, not a market or legal figure",
    "default": {"fee_fraction_per_yr": 0.005, "tax_rate_fraction": 0.25},
    "classes": {"cash": {"fee_fraction_per_yr": 0.0}},
    "inflation_fraction_per_yr": {"base": 0.02, "higher_inflation": 0.05, "policy_normalised": 0.02},
}


def test_project_adds_net_columns_with_per_class_overrides():
    rows = projection.project(_spec(COSTS))
    gold = _row(rows, "gold")
    assert gold["fee_fraction_per_yr"] == 0.005 and gold["tax_rate_fraction"] == 0.25
    assert gold["net_real_return_pct_per_yr"] == pytest.approx(-5.45508, abs=5e-5)
    cash = _row(rows, "cash")
    assert cash["fee_fraction_per_yr"] == 0.0
    # cash: no fee, tax 0.25 on nominal 1.04 - 1 = 0.04: (1 + 0.03)/1.02 - 1 = 0.980 %/yr
    assert cash["net_real_return_pct_per_yr"] == pytest.approx((1.03 / 1.02 - 1.0) * 100.0, rel=1e-12)
    # gross column is unchanged by the cost block
    assert cash["real_return_pct_per_yr"] == pytest.approx((1.04 / 1.02 - 1.0) * 100.0, rel=1e-12)


def test_without_a_cost_block_no_net_columns():
    rows = projection.project(_spec())
    assert "net_real_return_pct_per_yr" not in rows[0]


@pytest.mark.parametrize("bad", [
    {**COSTS, "classes": {"not_a_class": {"fee_fraction_per_yr": 0.0}}},
    {**COSTS, "default": {"fee_pct": 0.5}},
    {k: v for k, v in COSTS.items() if k != "inflation_fraction_per_yr"},
    {**COSTS, "inflation_fraction_per_yr": {"base": 0.02}},
])
def test_bad_cost_blocks_refused(bad):
    with pytest.raises(ValueError):
        projection.project(_spec(bad))


def test_a_cost_block_in_a_cited_file_needs_a_basis():
    spec = _spec({k: v for k, v in COSTS.items() if k != "basis"})
    spec["synthetic"] = False
    for cls in spec["classes"].values():
        cls["citations"] = [{"source": "s", "locator": "p. 1"}]
    with pytest.raises(ValueError, match="basis"):
        projection.check_costs(spec)


def test_report_gives_net_returns_and_a_number_for_fees_and_tax():
    spec = _spec(COSTS)
    result = report.build_report(spec, projection.project(spec))
    md = result.markdown
    assert "| Class | Base | Higher inflation | Policy normalised | Low | High | Price vs anchor (%) | Base gross |" in md
    # 0.9502002 × 0.995 - 1 = -5.455%, with no tax on a loss.
    assert "| gold | -5.455 | -5.455 | -5.455 | -5.455 | -5.455 | +66.667 | -4.980 |" in md
    section = md.split("## Good practice for any holder", 1)[1].split("\n## ", 1)[0]
    first = section.splitlines()[[l.startswith("- ") for l in section.splitlines()].index(True)]
    assert "Fees and tax are not modelled here" not in first
    assert "after fees and tax" in first
    for text in (md, result.html):
        # Cash keeps 3% nominal after tax. Deflating by 5% and 2% gives the range.
        assert "cash returns -1.905 to 0.980 %/yr real" in text
        assert "its net return is its real yield less fees and tax" in text
        assert "base real income yields before fees and tax" in text
        assert "cash (1.961 %/yr)" in text
        # Commodities: 0.995 * 0.995 * 1.02 = 1.0098255 before tax.
        assert ("For classes with no income, price changes less fees and tax explain the returns on "
                "gold (-5.455 %/yr base), commodities (-1.238 %/yr base)." in text)
    assert "Fees and tax as scenario inputs" not in md.split("## Continual improvement", 1)[1]
    assert COSTS["basis"] in md


def test_net_report_labels_negative_income_before_costs():
    spec = _spec(COSTS)
    spec["classes"]["cash"]["inputs"]["tbill_yield"] = 0.01
    md = report.build_report(spec, projection.project(spec)).markdown
    # 1.01 / 1.02 - 1 before tax.
    assert "Negative real income yields before fees and tax include cash (-0.980 %/yr)" in md


def test_zero_real_cash_yield_is_not_a_price_change():
    spec = _spec(COSTS)
    spec["classes"]["cash"]["inputs"]["tbill_yield"] = 0.02  # matches base inflation
    md = report.build_report(spec, projection.project(spec)).markdown
    income = next(line for line in md.splitlines() if "**Sources of real income." in line)
    assert "gold" in income and "cash" not in income


def test_report_without_costs_still_says_they_are_not_modelled():
    spec = _spec()
    md = report.build_report(spec, projection.project(spec)).markdown
    assert "Fees and tax are not modelled here" in md
    assert "Base net of fees and tax" not in md


def _contrast():
    # SYNTHETIC zero inflation. A earns 10%, 5%, 15% gross, B always earns 8%.
    spec = {"synthetic": True, "classes": {
        name: {"method": "cash_tbill", "inputs": {
            "tbill_yield": rate, "expected_inflation": 0, "neutral_real_rate": 0}}
        for name, rate in [("A", 0.10), ("B", 0.08)]},
        "scenarios": {"base": {},
                      "higher_inflation": {"overrides": {"A": {"tbill_yield": 0.05}}},
                      "policy_normalised": {"overrides": {"A": {"tbill_yield": 0.15}}}},
        "costs": {"classes": {"A": {"tax_rate_fraction": 0.5}},
                  "inflation_fraction_per_yr": dict.fromkeys(projection.SCENARIOS, 0)}}
    return spec, projection.project(spec)


def test_net_ranking_and_extremes():
    # A after 50% tax = 5%, 2.5%, 7.5%. B at 8% leads all three.
    spec, rows = _contrast()
    result = report.build_report(spec, rows)
    assert result.best_by_scenario == dict.fromkeys(projection.SCENARIOS, "B")
    assert result.lowest == ("A", "higher_inflation")
    for text in (result.markdown, result.html):
        assert "net of fees and tax" in text and "base, B (8.000 %/yr)" in text
        assert "A, 2.500 %/yr" in text
    spec.pop("costs")
    gross = report.build_report(spec, projection.project(spec))
    assert gross.best_by_scenario["base"] == "A" and "gross" in gross.markdown


def test_net_chart_bars_and_whiskers(tmp_path, monkeypatch):
    from matplotlib.figure import Figure
    from assethold.modules.asset_value.chart import write_chart

    # A bar 10 / 2 = 5, whiskers 5 / 2 to 15 / 2. B stays at 8.
    _, rows = _contrast()
    figures = []
    monkeypatch.setattr(Figure, "savefig", lambda fig, *a, **kw: figures.append(fig))
    write_chart(rows, tmp_path / "chart.png", source_note="SYNTHETIC")
    axis = figures[0].axes[0]
    assert [bar.get_height() for bar in axis.patches] == pytest.approx([5, 8])
    segment = axis.collections[0].get_segments()[0]
    assert segment[:, 1] == pytest.approx([2.5, 7.5])
    assert "net of fees and tax" in axis.get_title().lower()


def test_partial_net_results_cannot_rank():
    # A's 10% gross cannot substitute for its missing 5% net (10 / 2).
    spec, rows = _contrast()
    rows[0].pop("net_real_return_pct_per_yr")
    with pytest.raises(ValueError, match="not available.*net"):
        report.build_report(spec, rows)


@pytest.mark.parametrize("column", [projection.GROSS, projection.NET, "income_yield_pct_per_yr", "price_vs_anchor_pct"])
def test_net_report_requires_complete_columns(column):
    spec, rows = _contrast()
    for row in rows:
        row.pop(column)
    with pytest.raises(ValueError, match=column):
        report.build_report(spec, rows)


@pytest.mark.parametrize("field", [
    "horizon_years", projection.GROSS, projection.NET, "income_yield_pct_per_yr", "price_vs_anchor_pct",
    "real_growth_pct_per_yr", "fee_fraction_per_yr", "tax_rate_fraction",
])
def test_report_requires_finite_real_numbers(field):
    spec = _spec(COSTS)
    rows = projection.project(spec)
    inputs = spec if field == "horizon_years" else _row(rows, "gold")
    inputs[field] = np.int32(1 if field == "horizon_years" else 0)
    report.build_report(spec, rows)
    for invalid in (True, np.bool_(False), np.ma.masked, np.nan, np.inf, None, timedelta(days=1),
                    np.timedelta64(1, "ns"), datetime(2020, 1, 1), np.datetime64("2020-01-01"),
                    1j, np.complex128(1), "bad", "1"):
        inputs[field] = invalid
        with pytest.raises(ValueError, match=field):
            report.build_report(spec, rows)


def test_report_rejects_invalid_horizon_and_labels():
    spec, rows = _contrast()
    for horizon in (0, -1):
        with pytest.raises(ValueError, match="horizon_years"):
            report.build_report({**spec, "horizon_years": horizon}, rows)
    for field in ("title", "chart_path"):
        for invalid in (True, np.bool_(False), np.ma.masked, np.nan, " ", "a\nb"):
            with pytest.raises(ValueError, match=field):
                report.build_report(spec, rows, **{field: invalid})
