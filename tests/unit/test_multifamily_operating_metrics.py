# ABOUTME: Tests for the multifamily rent roll, going-in cap rate and expense ratios (#15).
# ABOUTME: Values are hand-computed from small synthetic unit mixes and cash-flow lists.

import copy
from pathlib import Path

import pytest

from assethold.modules.multifamily import operating_metrics as om
from assethold.modules.multifamily.multifamily_analysis import MultiFamily

PACKAGE = Path(om.__file__).resolve().parent

UNIT_MIX = [
    {"Type": "A", "number": 2, "sqft": 500, "rent": 1000, "rent_sq_ft": None},
    {"Type": "B", "number": 3, "sqft": 1000, "rent": 1500, "rent_sq_ft": None},
]


def test_rent_roll_totals_are_unit_weighted():
    roll = om.rent_roll(UNIT_MIX)
    assert roll.total_units == 5
    assert roll.total_sqft == 4000
    assert roll.monthly_rent == 6500
    assert roll.annual_gpr == 78000
    assert roll.average_rent_per_unit == pytest.approx(1300.0)
    assert roll.rent_per_sqft_per_month == pytest.approx(1.625)


def test_rent_roll_rows_carry_unit_and_rent_shares():
    rows = {row.unit_type: row for row in om.rent_roll(UNIT_MIX).rows}
    assert rows["A"].monthly_rent == 2000
    assert rows["A"].share_of_units == pytest.approx(0.4)
    assert rows["A"].share_of_rent == pytest.approx(2000 / 6500)
    assert rows["B"].rent_per_sqft == pytest.approx(1.5)
    assert sum(r.share_of_rent for r in rows.values()) == pytest.approx(1.0)


def test_rent_roll_without_sqft_reports_no_rent_per_sqft():
    roll = om.rent_roll([{"Type": "S", "number": 4, "rent": 900}])
    assert roll.total_sqft == 0
    assert roll.rent_per_sqft_per_month is None
    assert roll.rows[0].rent_per_sqft is None


@pytest.mark.parametrize(
    "unit_mix",
    [[], [{"Type": "A", "number": 0, "rent": 1000}], [{"Type": "A", "number": -1, "rent": 1000}]],
)
def test_rent_roll_rejects_an_empty_or_negative_mix(unit_mix):
    with pytest.raises(ValueError):
        om.rent_roll(unit_mix)


def test_going_in_cap_rate_is_year_one_noi_over_price_in_percent():
    assert om.going_in_cap_rate(750000, 10000000) == pytest.approx(7.5)


@pytest.mark.parametrize("price", [0, -1])
def test_going_in_cap_rate_rejects_a_non_positive_price(price):
    with pytest.raises(ValueError):
        om.going_in_cap_rate(750000, price)


def _project(name, expenses):
    return {
        "Name": name,
        "GPR": [100000, 104000],
        "other_income": [10000, 10000],
        "vacancy": {"amount": [-5500, -5700]},
        "expenses": expenses,
        "property_management_fee": {"amount": [-3150, -3249]},
    }


def test_expense_ratio_is_opex_over_effective_gross_income():
    ratios = om.expense_ratios(_project("p", [-30000, -30900]))
    # EGI = 100000 + 10000 - 5500 = 104500; opex = 30000 + 3150 = 33150.
    assert ratios[0] == pytest.approx(100 * 33150 / 104500)
    # EGI = 104000 + 10000 - 5700 = 108300; opex = 30900 + 3249 = 34149.
    assert ratios[1] == pytest.approx(100 * 34149 / 108300)


def test_expense_ratio_rejects_non_positive_income():
    project = _project("p", [-30000, -30900])
    project["GPR"] = [0, 0]
    project["other_income"] = [0, 0]
    project["vacancy"]["amount"] = [0, 0]
    with pytest.raises(ValueError):
        om.expense_ratios(project)


def test_compare_expense_ratios_orders_projects_lowest_first():
    config = {"projects": [_project("high", [-40000, -41000]), _project("low", [-20000, -20600])]}
    table = om.compare_expense_ratios(config)
    assert [row["name"] for row in table] == ["low", "high"]
    assert table[0]["year_0_percent"] == pytest.approx(100 * 23150 / 104500)
    assert table[0]["mean_percent"] == pytest.approx(
        (100 * 23150 / 104500 + 100 * 23849 / 108300) / 2
    )


def _bundled_config():
    mf = MultiFamily()
    config = mf.get_config_data(str(PACKAGE / "multifamily_2.yaml"))
    return mf, mf.add_missing_inputs(config)


def test_add_cap_rate_fills_the_going_in_cap_rate_from_noi_and_price():
    mf, config = _bundled_config()
    project = config["projects"][0]
    assert project["entry"]["Cap_Rate"] is None
    config = mf.add_Cap_Rate(config)
    expected = 100 * project["NOI"]["amount"][0] / project["entry"]["Purchase_Price"]
    assert project["entry"]["Cap_Rate"] == pytest.approx(expected)


def test_add_cap_rate_keeps_a_cap_rate_the_input_gives():
    mf, config = _bundled_config()
    config["projects"][0]["entry"]["Cap_Rate"] = 6.25
    before = copy.deepcopy(config)
    assert mf.add_Cap_Rate(config) == before


def test_operating_summary_of_the_bundled_example():
    mf, config = _bundled_config()
    project = config["projects"][0]
    summary = om.operating_summary(project)
    assert summary["rent_roll"].total_units == project["entry"]["total_units"]
    assert summary["rent_roll"].annual_gpr == pytest.approx(project["GPR"][0])
    assert summary["going_in_cap_rate_percent"] == pytest.approx(
        100 * project["NOI"]["amount"][0] / project["entry"]["Purchase_Price"]
    )
    assert len(summary["expense_ratio_percent"]) == project["hold_years"] + 1


def test_multifamily_package_docstring_explains_purpose_and_usage():
    import assethold.modules.multifamily as package

    assert "operating_metrics" in package.__doc__
    assert "python -m assethold.modules.multifamily" in package.__doc__
