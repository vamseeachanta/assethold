"""SYNTHETIC examples. Rates in the expected columns are percentage points."""
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
import yaml

from assethold.modules.asset_value.projection import project
from assethold.portfolio.keep_or_sell import _break_even, keep_or_sell


@pytest.fixture
def spec():
    source = Path("examples/workflows/keep-or-sell/input.yml")
    return yaml.safe_load(source.read_text(encoding="utf-8"))["portfolio"]["keep_or_sell"]


@pytest.mark.parametrize("index,key,penalty,today,first,end,nominal,real,difference", [
    (0, "base", None, 90915, 1700, 144317.59, 6.6204, 4.0199, 27351.11),
    (0, "bad", None, 90915, 1700, 82795.60, 1.0169, -1.4469, -24506.52),
    (1, "base", 0, 50000, 1710, 50000, 3.4200, 0.8976, -2719.95),
    (1, "base", .015, 49250, 1710, 50000, 3.6013, 1.0744, -1852.68),
    (2, "base", None, 20000, 456, 20000, 2.2800, -.2146, -3226.43),
    (2, "bad", None, 20000, 0, 20000, 0, -2.4390, -7503.32),
    (3, "base", None, 487500, 23480, 843923.22, 10.3721, 7.6801, 370176),
])
def test_reference_and_break_even(spec, index, key, penalty, today, first, end, nominal, real, difference):
    h = spec["holdings"][index]
    spec["holdings"] = [h]
    if penalty is not None:
        h["penalty_today"] = penalty
    case = keep_or_sell(spec)["rows"][0][key]
    assert round(case["sold_today"], 2) == today
    assert round(case["annual_cash"][0], 2) == first
    assert round(case["cash_at_end"], 2) == end
    assert round(case["yearly_return"] * 100, 4) == nominal
    assert round(case["real_return"] * 100, 4) == real
    assert round(case["keep_minus_sell"], 2) == difference
    spec["other_use"]["rate"] = case["break_even"]
    assert keep_or_sell(spec)["rows"][0][key]["keep_minus_sell"] == pytest.approx(0, abs=1e-7)


def test_bad_building_multiple_sign_changes(spec):
    result = keep_or_sell(spec)
    assert result["ranked"] and [r["name"] for r in result["rows"]] == ["Building", "Stock", "Deposit", "Cash"]
    case = result["rows"][0]["bad"]
    assert case["sold_today"] == 487500
    assert case["annual_cash"][0] == 8280
    assert [round(v, 2) for v in case["annual_cash"][7:]] == [-44.96, -1557.07, -3265.49]
    assert round(case["cash_at_end"], 2) == 540543.48
    assert round(case["loan_left"], 2) == 219745.05
    assert round(case["keep_minus_sell"], 2) == -109372.14
    assert case["reason"] is None
    assert round(case["yearly_return"] * 100, 4) == 1.6624
    assert round(case["real_return"] * 100, 4) == -.8172
    assert case["break_even"] == case["yearly_return"]
    spec["other_use"]["rate"] = case["break_even"]
    assert keep_or_sell(spec)["rows"][0]["bad"]["keep_minus_sell"] == pytest.approx(0, abs=1e-7)


def test_two_distinct_returns():
    # -100(x - 1.1)(x - 1.2). An extra zero year adds only the excluded root x = 0.
    for flows in ([-100, 230, -132], [-100, 230, -132, 0]):
        rate, reason = _break_even(flows)
        assert rate is None and "more than one rate" in reason


def test_double_root_counts_once():
    # -100x(x - 1.1)^2 touches zero without crossing it at the valid root.
    rate, reason = _break_even([-100, 220, -121, 0])
    assert rate == pytest.approx(.10) and reason is None


def test_multiple_sign_changes_without_a_return():
    # -100(x - 1.1)^2 - 1 is strictly negative.
    rate, reason = _break_even([-100, 220, -122])
    assert rate is None and "No yearly return" in reason


def test_loss_partial_recapture_and_early_payoff(spec):
    h = spec["holdings"][3]
    spec.update(holdings=[h], years=2)
    h.update(value=650000, debt=10000, loan_payment=36000, loan_rate=.05)
    h["base"].update(price_growth=-.2, income=0, costs=5000, cost_growth=0)
    case = keep_or_sell(spec)["rows"][0]["base"]
    # Today's 17,500 gain is all recapture. No tax credit on later losses.
    assert case["sold_today"] == 617500 - 10000 - 17500 * .25
    assert case["annual_cash"] == [-15500, -5000]
    assert case["loan_left"] == 0
    assert case["cash_at_end"] == pytest.approx(650000 * .8**2 * .95)
    assert case["yearly_return"] < 0


@pytest.mark.parametrize("debt", [887500, 900000])
def test_nonpositive_proceeds(spec, debt):
    spec["holdings"][3].update(debt=debt, loan_payment=60000)
    result = keep_or_sell(spec)
    assert not result["ranked"]
    case = result["rows"][3]["base"]
    assert case["sold_today"] <= 0 and "zero or negative" in case["reason"]
    assert case["real_return"] is case["yearly_return"] is case["break_even"] is None
    assert case["keep_minus_sell"] is not None


@pytest.mark.parametrize("key,value,issue", [
    ("bad", None, "bad case"), ("gain_tax", None, "gain tax"), ("source", " ", "source"),
    ("days_to_cash", None, "days to cash"), ("as_of", "2026-01-01", "stale"),
    ("as_of", date(2026, 12, 30), "after the valuation"), ("penalty_today", None, "penalty today"),
])
def test_one_incomplete_holding_removes_ranking(spec, key, value, issue):
    spec["holdings"][1][key] = value
    result = keep_or_sell(spec)
    assert not result["ranked"]
    assert [r["name"] for r in result["rows"]] == ["Stock", "Deposit", "Cash", "Building"]
    assert sum(r["base"] is not None for r in result["rows"]) == 3
    row = result["rows"][1]
    assert row["base"] is row["bad"] is None and issue in " ".join(row["issues"])


@pytest.mark.parametrize("field,missing", [("inflation", "rate"), ("other_use", "source")])
def test_missing_common_input(spec, field, missing):
    spec[field].pop(missing)
    result = keep_or_sell(spec)
    assert not result["ranked"]
    for row in result["rows"]:
        assert row["base"] is row["bad"] is None
        assert field.replace("_", " ") + " " + missing in " ".join(row["issues"])


@pytest.mark.parametrize("key,value", [
    ("value", True), ("income_tax", float("nan")), ("selling_cost", float("inf")),
    ("loan_rate", -.01), ("gain_tax", 1.1), ("tax_basis", "40000"), ("debt", date(2026, 1, 1)),
    ("days_to_cash", 1.5), ("currency", "EUR"), ("name", " cash "),
])
def test_reject_invalid_input(spec, key, value):
    spec["holdings"][0][key] = value
    with pytest.raises(ValueError):
        keep_or_sell(spec)


def test_projection_uses_only_price_and_current_horizon(spec):
    fixture = Path("tests/modules/asset_value/fixtures/synthetic_inputs.yml")
    projection = yaml.safe_load(fixture.read_text(encoding="utf-8"))
    projection["costs"] = {"default": {"fee_fraction_per_yr": .3}}
    row = next(r for r in project(projection) if r["asset_class"] == "equities" and r["scenario"] == "base")
    stock = spec["holdings"][0]
    spec.update(years=4, holdings=[stock])
    stock["base"].pop("price_growth")
    stock["base"]["projection"] = row
    case = keep_or_sell(spec)["rows"][0]["base"]
    nominal = 1.015 * (30 / 18)**(-1 / 4) * 1.025
    assert case["price_growth"] == pytest.approx(nominal - 1)
    assert case["cash_at_end"] == pytest.approx(99900 * nominal**4 * .85 + 6000)
    assert case["annual_cash"][0] == 1700
    row.pop("price_vs_anchor_pct")
    assert "price gap" in keep_or_sell(spec)["rows"][0]["issues"][0]
    stock["base"]["price_growth"] = 0
    with pytest.raises(ValueError, match="only one"):
        keep_or_sell(spec)


@pytest.mark.parametrize("years", [True, 0, 1.5, 101, "10"])
def test_whole_years_only(spec, years):
    spec["years"] = years
    with pytest.raises(ValueError, match="whole years"):
        keep_or_sell(spec)


def test_penalty_cannot_reduce_sale_tax(spec):
    deposit = spec["holdings"][1]
    spec.update(holdings=[deposit], years=1)
    deposit.update(tax_basis=40000, gain_tax=.15, penalty_today=.015)
    case = keep_or_sell(spec)["rows"][0]["base"]
    assert case["sold_today"] == 50000 - 1500 - 750
    assert case["cash_at_end"] == 50000 - 1500


def test_no_cash_inflow_and_zero_inflation(spec):
    h = spec["holdings"][2]
    spec.update(years=1, holdings=[h])
    spec["inflation"]["rate"] = spec["other_use"]["rate"] = 0
    h["base"].update(income=0, costs=20000)
    row = keep_or_sell(spec)["rows"][0]
    assert row["base"]["real_return"] is None and "no positive" in row["base"]["reason"]
    assert row["bad"]["real_return"] == row["bad"]["keep_minus_sell"] == 0


@pytest.mark.parametrize("method", ["cash_tbill", "bond_real_yield"])
def test_projection_preserves_nominal_principal(spec, method):
    fixture = Path("tests/modules/asset_value/fixtures/synthetic_inputs.yml")
    rows = project(yaml.safe_load(fixture.read_text(encoding="utf-8")))
    cash = spec["holdings"][2]
    spec["holdings"] = [cash]
    cash["base"]["income"] = 800
    flat = keep_or_sell(spec)["rows"][0]["base"]
    cash["base"].pop("price_growth")
    cash["base"]["projection"] = next(
        r for r in rows if r["method"] == method and r["scenario"] == "base"
    )
    case = keep_or_sell(spec)["rows"][0]["base"]
    assert case["cash_at_end"] == 20000
    assert case["annual_cash"] == [608] * 10
    assert round(case["keep_minus_sell"], 2) == -1800.80
    assert case == flat
    cash["income_tax"] = 0
    assert keep_or_sell(spec)["rows"][0]["base"]["keep_minus_sell"] == pytest.approx(0, abs=1e-9)


@pytest.mark.parametrize("debt,payment", [(100000, 7000), (200000, 14000), (300000, 21000)])
def test_interest_only_and_one_cent_short(spec, debt, payment):
    building = spec["holdings"][3]
    spec["holdings"] = [building]
    building.update(debt=debt, loan_rate=.07, loan_payment=payment)
    case = keep_or_sell(spec)["rows"][0]["base"]
    assert case["loan_left"] == debt
    # A sub-tolerance difference must never add to the debt.
    building["loan_payment"] = payment - 5e-10
    assert keep_or_sell(spec)["rows"][0]["base"]["loan_left"] == debt
    building["loan_payment"] = payment - .01
    with pytest.raises(ValueError, match="cover interest"):
        keep_or_sell(spec)


def test_depreciation_at_basis_and_one_cent_over(spec):
    building = spec["holdings"][3]
    spec.update(years=3, holdings=[building])
    building.update(tax_basis=.3, yearly_depreciation=.1, depreciation_taken=0)
    assert keep_or_sell(spec)["ranked"]
    building["tax_basis"] = .29
    with pytest.raises(ValueError, match="exceeds the tax basis"):
        keep_or_sell(spec)


@pytest.mark.parametrize("update,total,limit", [
    (dict(value=200000000, tax_basis=150000000, debt=140000000, loan_rate=.14,
          loan_payment=19600000), 140000000 * .14, 19600000),
    (dict(currency="KRW", value=560000000, tax_basis=280000000, depreciation_taken=0,
          yearly_depreciation=0, debt=280000000, loan_rate=.07, loan_payment=19600000),
     280000000 * .07, 19600000),
])
def test_large_exact_interest_and_one_cent_short(spec, update, total, limit):
    # The float product misses the exact interest; the check must still pass it.
    assert total != limit
    building = spec["holdings"][3]
    spec["holdings"] = [building]
    building.update(update)
    assert keep_or_sell(spec)["rows"][0]["base"]["loan_left"] == update["debt"]
    building["loan_payment"] = limit - .01
    with pytest.raises(ValueError, match="cover interest"):
        keep_or_sell(spec)


def test_large_depreciation_at_basis_and_one_cent_over(spec):
    building = spec["holdings"][3]
    spec.update(years=7, holdings=[building])
    building.update(tax_basis=16779503.47, depreciation_taken=.10,
                    yearly_depreciation=2397071.91, value=20000000)
    assert .10 + 7 * 2397071.91 != 16779503.47
    assert keep_or_sell(spec)["ranked"]
    building["tax_basis"] = 16779503.46
    with pytest.raises(ValueError, match="exceeds the tax basis"):
        keep_or_sell(spec)


def test_numpy_inputs_and_missing_payment_column(spec):
    expected = keep_or_sell(spec)
    spec["years"] = np.int32(10)
    spec["inflation"]["rate"] = np.float64(.025)
    for h in spec["holdings"]:
        h["loan_payment"] = np.int32(h["loan_payment"])
        h["days_to_cash"] = np.uint32(h["days_to_cash"])
        h["base"]["income"] = np.int32(h["base"]["income"])
    assert keep_or_sell(spec) == expected
    for h in spec["holdings"]:
        h.pop("loan_payment")
    result = keep_or_sell(spec)
    assert not result["ranked"]
    assert all(r["base"] is None and "Missing loan payment" in r["issues"] for r in result["rows"])


def test_invalid_projection_and_payment_inputs(spec):
    cash = spec["holdings"][2]
    spec["holdings"] = [cash]
    cash["base"].pop("price_growth")
    row = dict(asset_class="cash", scenario="base", method="cash_tbill",
               real_growth_pct_per_yr=0, price_vs_anchor_pct=0)
    cash["base"]["projection"] = row
    for record, key in [(row, "method"), (row, "real_growth_pct_per_yr"),
                        (row, "price_vs_anchor_pct"),
                        (cash, "loan_payment"), (cash, "yearly_depreciation"), (spec, "years")]:
        original = record[key]
        for invalid in (True, np.bool_(False), np.ma.masked, float("nan"), timedelta(days=1),
                        np.timedelta64(1, "D"), datetime(2026, 1, 1), np.datetime64("2026-01-01"),
                        1+0j, "invalid"):
            record[key] = invalid
            with pytest.raises(ValueError):
                keep_or_sell(spec)
        if key not in ("years", "price_vs_anchor_pct"):
            record[key] = None
            assert keep_or_sell(spec)["rows"][0]["base"] is None
        record[key] = original


def test_exact_zero_proceeds_with_float_noise(spec):
    # Exact: 1,456,000 x 0.999 = 1,454,544; tax (1,454,544 - 599,000) x 15%
    # = 128,331.60; proceeds 1,454,544 - 1,326,212.40 - 128,331.60 = 0.
    building = spec["holdings"][3]
    building.update(value=1456000, selling_cost=.001, tax_basis=599000, depreciation_taken=0,
                    yearly_depreciation=0, gain_tax=.15, debt=1326212.40, loan_rate=.05,
                    loan_payment=66311)
    spec["holdings"][3]["base"]["income"] = 220000
    spec["holdings"][3]["bad"]["income"] = 190000
    result = keep_or_sell(spec)
    assert not result["ranked"]
    for key in ("base", "bad"):
        case = result["rows"][3][key]
        assert case["sold_today"] == 0
        assert "zero or negative" in case["reason"]
        assert case["real_return"] is case["yearly_return"] is None


@pytest.mark.parametrize("update,match", [
    (dict(tax_basis=99999999999.00, depreciation_taken=99999999999.01, yearly_depreciation=0,
          debt=0, loan_rate=0, loan_payment=0), "exceeds the tax basis"),
    (dict(tax_basis=99999999999.00, depreciation_taken=0, yearly_depreciation=9999999999.901,
          debt=0, loan_rate=0, loan_payment=0), "exceeds the tax basis"),
    (dict(tax_basis=2e12, debt=999999999990.0, loan_rate=.1, loan_payment=99999999998.99),
     "cover interest"),
])
@pytest.mark.parametrize("value", [3e11, 3e12])
def test_one_cent_refused_just_below_100_billion(spec, update, match, value):
    building = spec["holdings"][3]
    spec["holdings"] = [building]
    building.update(value=value, **update)
    with pytest.raises(ValueError, match=match):
        keep_or_sell(spec)
