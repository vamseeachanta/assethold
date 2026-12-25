# ABOUTME: Tests for the opt-in Class A / Class B LP share classes in the multifamily waterfall (issue #36 item (d)).
# ABOUTME: Synthetic round-number cash flows only; comparators are hand accruals, conservation and numpy_financial IRR.

import copy

import numpy_financial as npf
import pytest

from assethold.modules.multifamily.multifamily_analysis import MultiFamily

CLASSES = [
    {"name": "A", "equity_percent_of_lp": 70, "preferred_return_percent": 9, "priority": 1},
    {"name": "B", "equity_percent_of_lp": 30, "preferred_return_percent": 7, "priority": 2},
]


def _config(annual=60_000.0, sale=3_000_000.0, share_classes=None):
    """One synthetic project: 1,000,000 equity (GP 10 %), level cash, sale in year 10."""
    leveraged = [-1_000_000.0] + [annual] * 9 + [annual + sale]
    lp = {"equity_percent": None, "equity_contributions": []}
    if share_classes is not None:
        lp["share_classes"] = share_classes
    equity = {
        "general_partner": {"equity_percent": 10, "equity_contributions": []},
        "limited_partner": lp,
        "preferred_return_percent": 8.0,
        "promotion_over_preferred_return_percent": 20.0,
    }
    project = {"hold_years": 10, "finance": {"equity": equity},
               "cash_flow": {"leveraged_cash_flow": leveraged}}
    return {"projects": [project]}


def _run(config):
    out = MultiFamily().add_partnership_waterfall_structure(copy.deepcopy(config))
    return out["projects"][0]["finance"]["equity"]


def test_absent_key_keeps_the_single_lp_class():
    eq = _run(_config())
    assert "share_class_results" not in eq
    # Hand accrual, year 1: LP balance 900,000 at 8 % gives 72,000 of preferred
    # interest; the LP cash is 54,000 (90 % of 60,000), so all of it is paid.
    assert eq["limited_partner"]["preferred_interest"][0] == 72_000.0
    assert eq["limited_partner"]["distributions"][0] == 54_000.0


def test_lean_year_pays_class_a_before_class_b():
    eq = _run(_config(share_classes=CLASSES))
    a, b = eq["share_class_results"]
    assert (a["name"], b["name"]) == ("A", "B")
    assert a["contributions"][0] == pytest.approx(-630_000.0)
    assert b["contributions"][0] == pytest.approx(-270_000.0)
    # Year 1: Class A accrues 630,000 x 9 % = 56,700 > 54,000 of LP cash, so
    # Class A takes all of it and Class B (270,000 x 7 % = 18,900) gets nothing.
    assert a["preferred_interest"][0] == 56_700.0
    assert b["preferred_interest"][0] == 18_900.0
    assert a["distributions"][0] == 54_000.0
    assert b["distributions"][0] == 0.0


def test_generous_year_pays_both_classes_in_full():
    # 1,000,000 a year: LP cash 900,000 covers A (630,000 + 56,700) and leaves
    # 900,000 - 686,700 = 213,300 for B, less than B's 288,900, so B takes it all.
    eq = _run(_config(annual=1_000_000.0, share_classes=CLASSES))
    a, b = eq["share_class_results"]
    assert a["distributions"][0] == 686_700.0
    assert b["distributions"][0] == 213_300.0


def test_class_cash_flows_sum_to_the_lp_cash_flow():
    eq = _run(_config(share_classes=CLASSES))
    lp = eq["limited_partner"]
    classes = eq["share_class_results"]
    for key in ("preferred_interest", "distributions"):
        total = [sum(c[key][i] for c in classes) for i in range(10)]
        assert total == pytest.approx(lp[key], abs=0.011)
    total_cf = [sum(c["cash_flow"][i] for c in classes) for i in range(11)]
    assert total_cf == pytest.approx(lp["cash_flow"], abs=0.011)
    # The final residual after the promote is shared by equity_percent_of_lp.
    s = eq["sale_cash_for_final_split"]
    residual = s * 90 / 100 * (1 - 20 / 100)
    a, b = classes
    assert a["cash_flow"][-1] - a["distributions"][-1] == pytest.approx(residual * 0.7, abs=0.011)
    assert b["cash_flow"][-1] - b["distributions"][-1] == pytest.approx(residual * 0.3, abs=0.011)


def test_class_irr_and_equity_multiple():
    eq = _run(_config(share_classes=CLASSES))
    for item in eq["share_class_results"]:
        flows = item["cash_flow"]
        assert item["irr"] == pytest.approx(round(npf.irr(flows) * 100, 2), abs=1e-9)
        assert item["equity_multiple"] == pytest.approx(
            round(sum(f for f in flows if f > 0) / -flows[0], 2), abs=1e-9)
    a, b = eq["share_class_results"]
    # Class A is paid first and at the higher preferred rate.
    assert a["irr"] > b["irr"]


def test_gp_leg_keeps_its_accrual_and_the_single_split_formula():
    base = _run(_config())
    eq = _run(_config(share_classes=CLASSES))
    # The GP accrual does not depend on the LP classes.
    assert eq["general_partner"]["distributions"] == base["general_partner"]["distributions"]
    # The final residual changes with the LP class distributions; the GP takes
    # its own 10 % plus the 20 % promote on the LP 90 %, as without classes.
    s = eq["sale_cash_for_final_split"]
    assert s == pytest.approx(3_060_000.0 - eq["limited_partner"]["distributions"][-1]
                              - eq["general_partner"]["distributions"][-1])
    assert eq["general_partner"]["cash_flow"][-1] == round(
        eq["general_partner"]["distributions"][-1] + s * 10 / 100 + s * 90 / 100 * 20 / 100, 2)


@pytest.mark.parametrize("bad, message", [
    ([], "non-empty"),
    ([dict(CLASSES[0], equity_percent_of_lp=60), CLASSES[1]], "sum to 100"),
    ([CLASSES[0], dict(CLASSES[1], priority=1)], "priorities"),
    ([CLASSES[0], dict(CLASSES[1], name="A")], "names"),
    ([dict(CLASSES[0], preferred_return_percent=True), CLASSES[1]], "number"),
    ([dict(CLASSES[0], equity_percent_of_lp=-10), dict(CLASSES[1], equity_percent_of_lp=110)],
     "equity_percent_of_lp"),
    ([{"name": "A", "equity_percent_of_lp": 100, "priority": 1}], "preferred_return_percent"),
])
def test_invalid_share_classes_are_refused(bad, message):
    with pytest.raises(ValueError, match=message):
        _run(_config(share_classes=bad))
