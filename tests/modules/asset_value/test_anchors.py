"""Anchor and projection formulas on SYNTHETIC fixtures (issue #44).

Every expected value is worked by hand from the formula in
docs/asset_value_method.md; no market value is asserted.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from assethold.modules.asset_value import anchors, projection

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_inputs.yml"


# --- anchors ---------------------------------------------------------------


def test_fisher_real_rate():
    # (1.05 / 1.03) - 1 = 0.0194175 (to 7 places)
    assert anchors.fisher_real_rate(0.05, 0.03) == pytest.approx(0.0194175, abs=5e-8)


def test_equity_anchor_cape():
    a = anchors.equity_cape(
        cape=25.0,
        cape_long_run_mean=20.0,
        real_bond_yield=0.02,
        dividend_yield=0.015,
        real_earnings_growth=0.01,
    )
    assert a.valuation_gap == pytest.approx(0.25)  # 25/20 - 1
    assert a.diagnostics["earnings_yield"] == pytest.approx(0.04)  # 1/25
    assert a.diagnostics["excess_earnings_yield"] == pytest.approx(0.02)  # 0.04 - 0.02
    assert a.income_yield == pytest.approx(0.015)
    assert a.real_growth == pytest.approx(0.01)


def test_bond_anchor_price_gap_from_duration():
    a = anchors.bond_real_yield(
        nominal_yield=0.04,
        expected_inflation=0.02,
        neutral_real_rate=0.01,
        modified_duration=8.0,
    )
    real = 1.04 / 1.02 - 1
    assert a.income_yield == pytest.approx(real)
    assert a.diagnostics["real_yield_gap"] == pytest.approx(real - 0.01)
    # yield above neutral -> price below anchor: -D * gap
    assert a.valuation_gap == pytest.approx(-8.0 * (real - 0.01))
    # held to maturity: no valuation term in the projection
    assert a.reverts is False


def test_housing_anchor_rent_to_price():
    a = anchors.housing_rent(
        rent_to_price=0.04,
        rent_to_price_long_run_mean=0.05,
        cost_ratio=0.25,
        real_rent_growth=0.005,
        price_to_income=5.0,
        price_to_income_long_run_mean=4.0,
    )
    assert a.valuation_gap == pytest.approx(0.25)  # 0.05/0.04 - 1
    assert a.income_yield == pytest.approx(0.03)  # 0.04 * (1 - 0.25)
    assert a.diagnostics["price_to_income_gap"] == pytest.approx(0.25)


def test_real_price_and_reversion_gap():
    real_now = anchors.real_price(nominal_price=200.0, cpi=250.0, cpi_base=100.0)
    assert real_now == pytest.approx(80.0)
    a = anchors.real_price_reversion(
        nominal_price=200.0,
        cpi=250.0,
        cpi_base=100.0,
        real_price_long_run_mean=64.0,
        carry_yield=0.0,
        real_drift=0.0,
    )
    assert a.valuation_gap == pytest.approx(0.25)  # 80/64 - 1


def test_cash_anchor():
    a = anchors.cash_tbill(tbill_yield=0.03, expected_inflation=0.03, neutral_real_rate=0.005)
    assert a.income_yield == pytest.approx(0.0)
    assert a.diagnostics["real_yield_gap"] == pytest.approx(-0.005)
    assert a.valuation_gap is None
    assert a.reverts is False


@pytest.mark.parametrize("bad", [0.0, -1.0, math.nan])
def test_anchor_rejects_non_positive_cape(bad):
    with pytest.raises(ValueError):
        anchors.equity_cape(
            cape=bad,
            cape_long_run_mean=20.0,
            real_bond_yield=0.0,
            dividend_yield=0.0,
            real_earnings_growth=0.0,
        )


def test_inflation_at_or_below_minus_one_rejected():
    with pytest.raises(ValueError):
        anchors.fisher_real_rate(0.05, -1.0)


# --- projection ------------------------------------------------------------


def test_building_block_full_reversion():
    # (1.02)(1.01)(1/1.25)^(1/10) - 1
    r = projection.building_block_real_return(
        income_yield=0.02, real_growth=0.01, valuation_gap=0.25, horizon_years=10
    )
    expected = 1.02 * 1.01 * (1 / 1.25) ** 0.1 - 1
    assert r == pytest.approx(expected)


def test_building_block_no_valuation_term():
    r = projection.building_block_real_return(
        income_yield=0.02, real_growth=0.0, valuation_gap=None, horizon_years=10
    )
    assert r == pytest.approx(0.02)


def test_building_block_rejects_gap_at_minus_one():
    with pytest.raises(ValueError):
        projection.building_block_real_return(0.0, 0.0, -1.0, 10)


def test_fixture_projects_three_scenarios_per_class():
    table = projection.project_from_file(FIXTURE)
    classes = {row["asset_class"] for row in table}
    assert classes == {"equities", "bonds", "housing", "gold", "commodities", "cash"}
    assert {row["scenario"] for row in table} == {"base", "higher_inflation", "policy_normalised"}
    assert len(table) == 18
    # units are in every column header
    for key in table[0]:
        assert key in {"asset_class", "scenario", "method"} or "_pct" in key


def test_fixture_cash_higher_inflation_value():
    # SYNTHETIC fixture: base tbill 0.04, inflation 0.02; higher_inflation sets inflation 0.05
    table = projection.project_from_file(FIXTURE)
    row = next(r for r in table if r["asset_class"] == "cash" and r["scenario"] == "higher_inflation")
    assert row["real_return_pct_per_yr"] == pytest.approx((1.04 / 1.05 - 1) * 100)


def test_scenario_override_of_unknown_input_rejected(tmp_path):
    bad = FIXTURE.read_text().replace("cape_long_run_mean: 18.0", "cape_long_run_mean: 18.0\n      not_an_input: 1.0", 1)
    p = tmp_path / "bad.yml"
    p.write_text(bad)
    with pytest.raises(ValueError, match="not_an_input"):
        projection.project_from_file(p)


def test_inputs_without_citation_rejected_unless_synthetic(tmp_path):
    text = FIXTURE.read_text().replace("synthetic: true", "synthetic: false")
    p = tmp_path / "uncited.yml"
    p.write_text(text)
    with pytest.raises(ValueError, match="citation"):
        projection.project_from_file(p)


def test_range_summary_whiskers():
    table = projection.project_from_file(FIXTURE)
    summary = projection.summarise(table)
    eq = summary["equities"]
    vals = [r["real_return_pct_per_yr"] for r in table if r["asset_class"] == "equities"]
    assert eq["base_pct_per_yr"] in vals
    assert eq["low_pct_per_yr"] == pytest.approx(min(vals))
    assert eq["high_pct_per_yr"] == pytest.approx(max(vals))


def test_chart_written(tmp_path):
    pytest.importorskip("matplotlib")
    from assethold.modules.asset_value import chart

    out = tmp_path / "asset_value.png"
    chart.write_chart(projection.project_from_file(FIXTURE), out, source_note="SYNTHETIC fixture")
    assert out.exists() and out.stat().st_size > 1000


# --- housing user cost (Himmelberg, Mayer and Sinai 2005) -------------------
# Source: FRB New York Staff Report no. 218 (September 2005), printed page 7
# (PDF page 9): u = r_rf + omega - tau*(r_m + omega) + delta - g + gamma, and
# P/R = 1/u. The illustration on printed pages 7-8 (PDF pages 9-10) takes
# r_rf 4.5 %, r_m 5.5 %, delta 2.5 %, tau 25 %, omega 1.5 %, gamma 2.0 % and
# g 3.8 % and reports a user cost of "5.0 percent" and a multiple of 20.

HMS_ILLUSTRATION = dict(
    risk_free_rate=0.045,
    mortgage_rate=0.055,
    property_tax_rate=0.015,
    income_tax_rate=0.25,
    depreciation_rate=0.025,
    expected_appreciation=0.038,
    risk_premium=0.02,
)


def test_housing_user_cost_hms_illustration():
    u = anchors.housing_user_cost(**HMS_ILLUSTRATION)
    # 0.045 + 0.015 - 0.25 * (0.055 + 0.015) + 0.025 - 0.038 + 0.02 = 0.0495
    assert u == pytest.approx(0.0495, abs=1e-12)
    assert round(u * 100, 1) == 5.0  # the paper's "5.0 percent"
    ratio = anchors.equilibrium_price_to_rent(**HMS_ILLUSTRATION)
    assert ratio == pytest.approx(1 / 0.0495)
    assert round(ratio) == 20  # the paper's 20 (1/0.05)


def test_housing_user_cost_rate_cut_lowers_cost_by_one_minus_tau():
    # Paper, printed p. 8 (PDF p. 10): a 1 point fall in the real interest rate
    # lowers the user cost by 1 - tau. Its example drops r_rf and r_m from 4.5
    # and 5.5 % to 4 and 5 %.
    base = anchors.housing_user_cost(**HMS_ILLUSTRATION)
    cut = dict(HMS_ILLUSTRATION, risk_free_rate=0.04, mortgage_rate=0.05)
    u_cut = anchors.housing_user_cost(**cut)
    assert base - u_cut == pytest.approx(0.005 * (1 - 0.25))
    # 0.0495 - 0.00375 = 0.04575 and 1 / 0.04575 = 21.858: the paper's
    # "4.6 percent" and 21.9.
    assert u_cut == pytest.approx(0.04575, abs=1e-12)
    assert round(u_cut * 100, 1) == 4.6
    ratio = anchors.equilibrium_price_to_rent(**cut)
    assert ratio == pytest.approx(1 / 0.04575)
    assert round(ratio, 1) == 21.9


def test_housing_user_cost_refuses_non_positive_cost():
    with pytest.raises(ValueError, match="user cost"):
        anchors.equilibrium_price_to_rent(**dict(HMS_ILLUSTRATION, expected_appreciation=0.09))
    with pytest.raises(ValueError, match="income_tax_rate"):
        anchors.housing_user_cost(**dict(HMS_ILLUSTRATION, income_tax_rate=1.2))


# --- gold real price reversion (Erb and Harvey 2013) ------------------------
# Source: Erb, C. B. and Harvey, C. R. (2013), "The Golden Dilemma", Financial
# Analysts Journal 69(4), Table 1, p. 16, and its notes: initial gold price
# $1,665, March 2012 CPI 229, ending real price ratio (gold price/CPI) after 10
# years, annualized return exp[ln(ending/initial)/10] - 1. At 0 % inflation
# the nominal return equals the real return. Printed values are to 0.01 %;
# the CPI level is printed rounded, hence the 0.01-point tolerance.

ERB_HARVEY_TABLE_1 = [
    # (ending real price ratio, return at 0 % inflation, return at 2 % inflation)
    (12.2, 0.0532, 0.0742),
    (7.2, -0.0009, 0.0190),
    (3.2, -0.0788, -0.0603),
    (1.2, -0.1648, -0.1481),
    (0.2, -0.3018, -0.2879),
]


@pytest.mark.parametrize("ending, real_return, nominal_at_2pct", ERB_HARVEY_TABLE_1)
def test_real_price_reversion_reproduces_erb_harvey_table_1(ending, real_return, nominal_at_2pct):
    a = anchors.real_price_reversion(
        nominal_price=1665.0,
        cpi=229.0,
        cpi_base=1.0,  # real price as the paper's ratio gold price/CPI
        real_price_long_run_mean=ending,
        carry_yield=0.0,
        real_drift=0.0,
    )
    assert a.diagnostics["real_price"] == pytest.approx(1665.0 / 229.0)
    r = projection.building_block_real_return(a.income_yield, a.real_growth, a.valuation_gap, 10)
    assert r == pytest.approx(real_return, abs=1e-4)
    assert (1.0 + r) * 1.02 - 1.0 == pytest.approx(nominal_at_2pct, abs=1e-4)


def test_building_block_table_line_sums_to_its_total():
    # Grinold, Kroner and Siegel (2011) Table 1, p. 56: the components the method doc
    # lists must add to the printed total within the table's 0.01-point rounding.
    import re

    doc = (Path(__file__).resolve().parents[3] / "docs" / "asset_value_method.md").read_text(encoding="utf-8")
    line = next(t for t in doc.splitlines() if "historical decomposition of the S&P 500 return" in t)
    parts, total = line.split("total", 1)
    values = [float(v) for v in re.findall(r"(\d+\.\d+) %", parts)]
    stated = float(re.search(r"(\d+\.\d+) %", total).group(1))
    assert stated == 9.87
    assert abs(sum(values) - stated) <= 0.01 + 1e-9
