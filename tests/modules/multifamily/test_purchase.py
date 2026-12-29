"""SYNTHETIC purchase, partnership and sensitivity regressions (#18, #32)."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
import yaml

from assethold.modules.multifamily import multifamily
from assethold.modules.multifamily.multifamily_analysis import MultiFamily
from assethold.modules.multifamily.multifamily_stress import (
    _apply_percent_change,
    calculate_project,
    get_sensitivity_arrays,
    run_one_way_sensitivity,
    run_stress_tests,
    stress_project,
)

EXAMPLE = Path(__file__).with_name("synthetic_tx_example.yaml")
ROOT = EXAMPLE.parents[3]


@pytest.fixture
def project():
    return MultiFamily().get_config_data(EXAMPLE)["projects"][0]


def calculate(project):
    model = MultiFamily()
    model.get_metrics(model.add_missing_inputs({"projects": [project]}))


@pytest.mark.parametrize("years", [5, 10, 11, 15])
def test_partner_cash_reconciles_each_year(project, years):
    project["hold_years"] = years
    calculate(project)
    equity = project["finance"]["equity"]
    gp, lp = equity["general_partner"], equity["limited_partner"]
    flows = project["cash_flow"]["leveraged_cash_flow"]
    # One purchase plus one payment per year, with sale in the last payment.
    assert len(flows) == len(gp["cash_flow"]) == len(lp["cash_flow"]) == years + 1
    assert len(project["renovation_costs"]) == len(project["cash_flow"]["free_cash_flow"]) == years
    # 5% + 95% = 100%, including calls, operating surplus and sale.
    for i, cash in enumerate(flows):
        assert round(gp["cash_flow"][i] + lp["cash_flow"][i] - cash, 2) == 0


def test_calls_and_multiple(project):
    calculate(project)
    # 1,188,219 and 1,245,898 less 535,000 + 63,500 + 1,079,190.95 each.
    # 5% of each shortfall to GP, remainder to LP (to the cent).
    eq = project["finance"]["equity"]
    assert eq["general_partner"]["equity_contributions"][1:3] == [-24473.60, -21589.65]
    assert eq["limited_partner"]["equity_contributions"][1:3] == [-464998.35, -410203.30]
    # LP balance = 6,032,500 * 1.08 + 464,998.35 after the first year-end call.
    assert eq["limited_partner"]["beginning_balance"][1] == 6980098.35
    # 2,571,773.38 operating receipts + 18,629,706.57 at sale, divided by
    # 6,350,000 + 489,471.95 + 431,792.95 = 21,201,479.95 / 7,271,264.90.
    assert project["cash_flow"]["equity_multiple"] == 2.9158


def test_partner_and_class_returns_include_later_calls(project):
    project["hold_years"] = 2
    project["cash_flow"]["leveraged_cash_flow"] = [-100, -20, 255]
    eq = project["finance"]["equity"]
    eq.update(preferred_return_percent=0, promotion_over_preferred_return_percent=0)
    eq["general_partner"]["equity_percent"] = 10
    eq["limited_partner"]["share_classes"] = [
        dict(priority=i, preferred_return_percent=0, equity_percent_of_lp=50)
        for i in (1, 2)
    ]
    model = MultiFamily()
    cfg = model.add_partnership_waterfall_structure({"projects": [project]})
    model.add_equity_multiple(model.add_irr(cfg))
    # Each class funds 90% / 2 of 20. All shares have the same return:
    # 100 * 1.5^2 + 20 * 1.5 = 255, and 255 / 120 = 2.125 (ties to even).
    for item in eq["share_class_results"]:
        assert item["contributions"] == [-45, -9, 0]
    for item in [eq["general_partner"], eq["limited_partner"], *eq["share_class_results"]]:
        assert item["irr"] == 50
        assert item["equity_multiple"] == 2.12


def test_interim_surplus_and_final_call(project):
    project["hold_years"] = 2
    project["cash_flow"]["leveraged_cash_flow"] = [-100, 200, -20]
    eq = project["finance"]["equity"]
    eq["preferred_return_percent"] = 0
    MultiFamily().add_partnership_waterfall_structure({"projects": [project]})
    # GP gets 5 capital + 5 surplus + 20% of 95, then contributes 5% of 20.
    assert eq["general_partner"]["cash_flow"] == [-5, 29, -1]
    assert eq["limited_partner"]["cash_flow"] == [-95, 171, -19]
    assert eq["sale_cash_for_final_split"] == 0


@pytest.mark.parametrize("exit_cost", [0, 10])
def test_ltc_uses_entry_costs(project, exit_cost):
    project["exit"]["closing_cost_percentage"] = exit_cost
    calculate(project)
    # Millions: 15 / (20 price + 1 closing + .2 acquisition + 1 * 1.07 work).
    assert project["finance"]["loan"]["ltc"] == 67.36


def test_supplied_entry_noi(project):
    project["entry"].update(Purchase_Price=None, Cap_Rate=5)
    project["NOI"].update(amount=[750000], growth_rate=4)
    calculate(project)
    # 750,000 / .05 = 15,000,000. Next NOI = 750,000 * 1.04.
    assert project["entry"]["Purchase_Price"] == 15000000
    assert project["NOI"]["amount"][1] == 780000


def test_calculated_entry_noi(project):
    project["entry"].update(Purchase_Price=None, Cap_Rate=5)
    calculate(project)
    # (2,400,000 + 96,000) * .91 - 68,141 management - 1,015,000 expenses
    # = 1,188,219. Capitalise at 5% before charging the 1% acquisition fee.
    assert project["entry"]["Purchase_Price"] == 23764380
    assert project["entry"]["acquisition_fee"]["amount"] == pytest.approx(237643.80)


@pytest.mark.parametrize("growth", [None, 4])
def test_expense_stress_holds_derived_price(project, growth):
    project["entry"].update(Purchase_Price=None, Cap_Rate=5.95)
    if growth is not None:
        project["NOI"]["growth_rate"] = growth
    key = "entry_Operating_Expenses"
    project["sensitivity"] = {key: [0, 20]}
    base = calculate_project(project)
    stressed = calculate_project(project, {key: 20})
    # 200 units at 5,075 per unit. Only expenses change after purchase.
    assert stressed["NOI"]["amount"][0] == 1_188_219 - 200 * 5_075 * 0.20
    expected = 1_188_219 / 0.0595
    assert base["entry"]["Purchase_Price"] == pytest.approx(expected, abs=0.01)
    assert stressed["entry"]["Purchase_Price"] == base["entry"]["Purchase_Price"]
    assert stressed["finance"]["loan"]["ltv"] == base["finance"]["loan"]["ltv"]
    assert stressed["cash_flow"]["irr"] < base["cash_flow"]["irr"]
    for mode in ("grid", "one_way"):
        first, last = stress_project(project, base, mode)["rows"]
        assert first["irr"] == base["cash_flow"]["irr"]
        assert last["irr"] == stressed["cash_flow"]["irr"]
    assert project["entry"]["Purchase_Price"] is None


def test_grid_values_the_purchase_only_once(project, monkeypatch):
    project["entry"].update(Purchase_Price=None, Cap_Rate=5.95)
    project["NOI"]["growth_rate"] = 4
    project["sensitivity"] = {
        "entry_Operating_Expenses": [0, 20],
        "entry_NOI_growth_rate": [0, 50],
    }
    derive = MultiFamily.add_Purchase_Price
    valuations = []

    def record_valuation(model, config):
        raw = config["projects"][0]
        if raw["entry"]["Purchase_Price"] is None:
            valuations.append(raw["NOI"]["amount"][0])
        return derive(model, config)

    monkeypatch.setattr(MultiFamily, "add_Purchase_Price", record_valuation)
    rows = stress_project(project, calculate_project(project), "grid")["rows"]
    assert valuations == [1_188_219]
    # An extra 20% of 1,015,000 lowers entry NOI. 4% growth rises to 6%.
    assert rows[-1]["noi_year_1"] == round((1_188_219 - 203_000) * 1.06, 2)


def test_tier_totals_include_interim_surplus(project):
    project["hold_years"] = 2
    project["cash_flow"]["leveraged_cash_flow"] = [-100, 128, 20]
    eq = project["finance"]["equity"]
    eq["general_partner"]["equity_percent"] = 10
    eq["waterfall_tiers"] = [
        dict(irr_hurdle_percent=8, gp_promote_percent=20),
        dict(irr_hurdle_percent=12, gp_promote_percent=30),
    ]
    MultiFamily().add_partnership_waterfall_structure({"projects": [project]})
    first, last = eq["waterfall_tier_results"]
    # Each year has 20 surplus. LP needs 90 * (12% - 8%) = 3.60
    # to clear the first hurdle, using 3.60 / .80 = 4.50 in year one.
    assert (first["lp_amount"], first["gp_amount"]) == pytest.approx((3.60, 0.90))
    # The upper band splits 2 * 20 * .90 - 4.50 = 31.50 at 70/30.
    assert (last["lp_amount"], last["gp_amount"]) == pytest.approx((22.05, 9.45))
    assert eq["sale_cash_for_final_split"] == 20


@pytest.mark.parametrize("bad", [
    True, np.bool_(False), np.ma.masked, np.nan, None, np.timedelta64(1, "D"),
    np.datetime64("2020-01-01"), datetime(2020, 1, 1), timedelta(days=1),
    1 + 2j, np.complex64(1), "10%",
])
def test_invalid_numbers_are_refused_before_arithmetic(project, bad):
    result = calculate_project(project, {"entry_Operating_Expenses": bad})
    assert result.get("status") == "not available" and "percent" in result["reason"]
    project["finance"]["loan"]["r"] = bad
    result = calculate_project(project, {"finance_Loan_r": 10})
    assert result.get("status") == "not available" and "loan" in result["reason"]
    project["cash_flow"]["leveraged_cash_flow"] = [-100, bad] + [20] * 9
    with pytest.raises(ValueError, match="leveraged_cash_flow"):
        MultiFamily().add_partnership_waterfall_structure({"projects": [project]})


def test_numpy_integers_are_usable_and_json_safe(project):
    project["hold_years"] = np.int32(10)
    project["finance"]["loan"]["Amount"] = np.int32(15_000_000)
    project["sensitivity"] = {"entry_Operating_Expenses": [np.int32(10)]}
    result = multifamily.analyze_projects({"projects": [project]})["projects"][0]
    assert result["stress"]["rows"][0]["noi_year_1"] == 1_245_898 - 104_545
    json.dumps(result, allow_nan=False)


def test_raw_driver_and_percent_must_be_scalars(project):
    project["finance"]["loan"]["r"] = np.bool_(True)
    with pytest.raises(ValueError, match="loan"):
        _apply_percent_change(project, "loan_rate", 10)
    project["sensitivity"] = {"exit_cap_rate": [[]]}
    with pytest.raises(ValueError, match="exit_cap_rate"):
        get_sensitivity_arrays(project)


def test_invalid_baseline_price_cannot_be_replaced_by_stressed_noi(project):
    project["entry"].update(Purchase_Price=None, Cap_Rate=5.95)
    base = calculate_project(project)
    base["entry"]["Purchase_Price"] = None
    result = stress_project(project, base)
    assert result.get("status") == "not available"
    assert "Purchase_Price" in result["reason"]


def test_one_way_preserves_refusal_rows_for_unpriceable_purchase(project):
    project["entry"]["Purchase_Price"] = None
    project["sensitivity"] = {"entry_Operating_Expenses": [0, 20]}
    rows = run_one_way_sensitivity(project)
    assert [row["percent_change"] for row in rows] == [0, 20]
    assert all("Cap_Rate" in row["reason"] for row in rows)


@pytest.mark.parametrize("field", ["equity_percent", "preferred_return_percent"])
def test_missing_partner_number_names_field(project, field):
    eq = project["finance"]["equity"]
    target = eq if field == "preferred_return_percent" else eq["general_partner"]
    target[field] = None
    assert field in calculate_project(project)["reason"]


def test_malformed_sensitivity_and_missing_rents_stay_local(project):
    missing_rents = dict(project, unit_mix=[{"number": 100}, {"number": 100}])
    malformed = dict(project, sensitivity={"exit_cap_rate": 10})
    config = {"projects": [missing_rents, malformed, project]}
    results = multifamily.analyze_projects(config)
    missing, invalid, valid = results["projects"]
    assert "rent" in missing["reason"]
    assert "exit_cap_rate" in invalid["reason"]
    assert valid["stress"]["rows"]


@pytest.mark.parametrize("mode", ["one_way", "grid"])
def test_cap_stress_targets_noi_or_refuses(project, tmp_path, mode):
    project["entry"]["Cap_Rate"] = 6
    project["NOI"]["growth_rate"] = 4
    project["sensitivity"] = {"entry_NOI_growth_rate": [0, 50], "entry_Operating_Expenses": [0, 10]}
    path = tmp_path / "stress.yaml"
    path.write_text(yaml.safe_dump({"projects": [project]}, sort_keys=False))
    result = run_stress_tests(str(path), mode=mode)
    # 20m * .06 = 1.2m. Growth 4% * 1.5 = 6%, giving 1,272,000 next year.
    # The fixed entry cap and growth leave no independent expense driver.
    growth, refused = result["rows"][1 if mode == "one_way" else 2], result["rows"][-1]
    assert growth["irr"] > result["base"]["irr"]
    assert growth["noi_year_1"] == 1272000
    assert refused["status"] == "not available"
    assert "expense" in refused["reason"].lower()
    assert "irr" not in refused


@pytest.mark.parametrize("bad", ["Cap_Rate", "NOI", "stale", "growth_rate", "closing_cost"])
def test_missing_or_stale_inputs(project, bad, tmp_path, monkeypatch):
    if bad == "Cap_Rate":
        project["entry"]["Purchase_Price"] = None
    elif bad == "NOI":
        project["NOI"]["amount"] = [100, 200]  # 2 values cannot cover 10 + 1 periods.
    elif bad == "stale":
        project["cash_flow"]["leveraged_cash_flow"] = [-1] + [2] * 10
    elif bad == "growth_rate":
        project["entry"]["Cap_Rate"] = 5
    else:
        del project["entry"]["closing_cost"]
    path = tmp_path / "case.yaml"
    path.write_text(yaml.safe_dump({"projects": [project]}))
    monkeypatch.setattr(multifamily.MultiFamilyCharts, "get_all_charts", lambda *_: None)
    multifamily.run_analysis([str(path)])
    result = json.loads((tmp_path / "output/case_out.yaml").read_text())["projects"][0]
    assert result["status"] == "not available"
    assert bad in result["reason"]
    assert "cash_flow" not in result


def test_analysis_runs_stress(tmp_path, monkeypatch):
    path = tmp_path / EXAMPLE.name
    path.write_bytes(EXAMPLE.read_bytes())
    monkeypatch.setattr(multifamily.MultiFamilyCharts, "get_all_charts", lambda *_: None)
    multifamily.run_analysis([str(path)])
    output = tmp_path / "output/synthetic_tx_example_out.yaml"
    result = json.loads(output.read_text())["projects"][0]
    # 5 expense + 3 renovation + 2 growth + 3 exit scenarios.
    # Base multiple = 21,201,479.95 / 7,271,264.90 = 2.9158.
    assert len(result["stress"]["rows"]) == 13
    assert result["stress"]["base"]["equity_multiple"] == 2.9158


def test_registered_purchase_example(tmp_path, monkeypatch):
    from assethold.engine import engine

    registry = yaml.safe_load((ROOT / "docs/registry/workflows.yaml").read_text())
    workflow = next(w for w in registry["workflows"] if w["basename"] == "multifamily")
    monkeypatch.chdir(tmp_path)
    engine(str(ROOT / workflow["input"]))
    project = json.loads(Path(workflow["outputs"][0]).read_text())["projects"][0]
    # One base and one shock for each of two parameters = four rows.
    # Base multiple = 21,201,479.95 / 7,271,264.90 = 2.9158.
    assert len(project["stress"]["rows"]) == 4
    assert project["cash_flow"]["equity_multiple"] == 2.9158


def test_operating_stress_changes_the_named_driver(project):
    project["sensitivity"] = {"entry_Operating_Expenses": [10], "entry_NOI_growth_rate": [50]}
    expense, growth = run_one_way_sensitivity(project)
    # Next year's 1,015,000 * 1.03 expenses rise 10%, costing 104,545.
    assert expense["noi_year_1"] == 1141353  # 1,245,898 - 104,545
    # 1,188,219 + (1,245,898 - 1,188,219) * 1.5 = 1,274,737.50.
    assert growth["noi_year_1"] == 1274737.50


@pytest.mark.parametrize("field", ["yearly_percent", "annual_loan_payment", "r", "stale"])
def test_unusable_financing_or_renovation_is_not_priced(project, field, tmp_path):
    loan = project["finance"]["loan"]
    if field == "yearly_percent":
        # A missing schedule would silently spend 0 of the 1,000,000 budget.
        project["entry"]["renovation_costs"][field] = []
    elif field == "annual_loan_payment":
        loan[field] = 1  # $1 cannot cover even 15,000,000 * .06 / 12 interest.
    elif field == "r":
        loan[field] = float("nan")
    else:
        loan[field] = True
    path = tmp_path / "invalid.yaml"
    path.write_text(yaml.safe_dump({"projects": [project]}))
    result = run_stress_tests(str(path), mode="one_way")
    assert result["status"] == "not available"
    assert field in result["reason"]
    assert "base" not in result
