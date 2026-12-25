# ABOUTME: Tests for the opt-in tiered promote brackets in the multifamily waterfall (issue #36 item (a)).
# ABOUTME: Synthetic round-number cash flows only; comparators are closed forms and numpy_financial IRR.

import copy

import numpy_financial as npf
import pytest

from assethold.modules.multifamily.multifamily_analysis import MultiFamily

PREF = 8.0


def _waterfall_config(sale=3_000_000.0, tiers=None, promote=20.0):
    """One synthetic project: 1,000,000 equity, 60,000 a year, sale in year 10."""
    leveraged = [-1_000_000.0] + [60_000.0] * 9 + [60_000.0 + sale]
    equity = {
        "general_partner": {"equity_percent": 10, "equity_contributions": []},
        "limited_partner": {"equity_percent": None, "equity_contributions": []},
        "preferred_return_percent": PREF,
        "promotion_over_preferred_return_percent": promote,
    }
    if tiers is not None:
        equity["waterfall_tiers"] = tiers
    project = {
        "hold_years": 10,
        "finance": {"equity": equity},
        "cash_flow": {"leveraged_cash_flow": leveraged},
    }
    return {"projects": [project]}


def _run(config):
    out = MultiFamily().add_partnership_waterfall_structure(copy.deepcopy(config))
    return out["projects"][0]["finance"]["equity"]


TIERS = [
    {"irr_hurdle_percent": 8, "gp_promote_percent": 20},
    {"irr_hurdle_percent": 12, "gp_promote_percent": 30},
    {"irr_hurdle_percent": 15, "gp_promote_percent": 40},
]


class TestNoTiers:
    def test_absent_key_keeps_single_split(self):
        eq = _run(_waterfall_config())
        s = eq["sale_cash_for_final_split"]
        lp_dist = eq["limited_partner"]["distributions"]
        gp_dist = eq["general_partner"]["distributions"]
        assert eq["limited_partner"]["cash_flow"][-1] == round(
            lp_dist[-1] + s * 90 / 100 * (1 - 20 / 100), 2)
        assert eq["general_partner"]["cash_flow"][-1] == round(
            gp_dist[-1] + s * 10 / 100 + s * 90 / 100 * 20 / 100, 2)
        assert "waterfall_tier_results" not in eq


class TestTiers:
    def test_single_tier_reproduces_single_split(self):
        base = _run(_waterfall_config())
        tiered = _run(_waterfall_config(
            tiers=[{"irr_hurdle_percent": PREF, "gp_promote_percent": 20}]))
        assert tiered["limited_partner"]["cash_flow"] == base["limited_partner"]["cash_flow"]
        assert tiered["general_partner"]["cash_flow"] == base["general_partner"]["cash_flow"]

    def test_escalating_tiers_raise_gp_take(self):
        base = _run(_waterfall_config())
        tiered = _run(_waterfall_config(tiers=TIERS))
        assert tiered["general_partner"]["cash_flow"][-1] > base["general_partner"]["cash_flow"][-1]
        assert tiered["limited_partner"]["cash_flow"][-1] < base["limited_partner"]["cash_flow"][-1]

    def test_tier_amounts_conserve_final_split(self):
        eq = _run(_waterfall_config(tiers=TIERS))
        s = eq["sale_cash_for_final_split"]
        results = eq["waterfall_tier_results"]
        assert [r["irr_hurdle_percent"] for r in results] == [8, 12, 15]
        lp_share = sum(r["lp_amount"] + r["gp_amount"] for r in results)
        assert lp_share == pytest.approx(s * 90 / 100, rel=1e-12)
        gp_final = eq["general_partner"]["cash_flow"][-1]
        gp_dist = eq["general_partner"]["distributions"][-1]
        assert gp_final == pytest.approx(
            gp_dist + s * 10 / 100 + sum(r["gp_amount"] for r in results), abs=0.01)

    def test_first_band_lifts_lp_irr_to_next_hurdle(self):
        eq = _run(_waterfall_config(sale=5_000_000.0, tiers=TIERS))
        results = eq["waterfall_tier_results"]
        lp = [eq["limited_partner"]["equity_contributions"][0]] + list(
            eq["limited_partner"]["distributions"])
        lp[-1] += results[0]["lp_amount"]
        assert npf.irr(lp) * 100 == pytest.approx(12.0, abs=1e-6)
        lp[-1] += results[1]["lp_amount"]
        assert npf.irr(lp) * 100 == pytest.approx(15.0, abs=1e-6)
        # the top band is open: the final LP IRR sits above the last hurdle
        assert npf.irr(eq["limited_partner"]["cash_flow"]) * 100 > 15.0

    def test_band_promotes_apply_within_each_band(self):
        eq = _run(_waterfall_config(sale=5_000_000.0, tiers=TIERS))
        for r in eq["waterfall_tier_results"]:
            total = r["lp_amount"] + r["gp_amount"]
            assert r["gp_amount"] == pytest.approx(
                total * r["gp_promote_percent"] / 100, rel=1e-12)

    def test_small_residual_stays_in_first_band(self):
        # residual too small to lift the LP to 12 %: everything at the first promote
        base = _run(_waterfall_config(sale=2_000_000.0))
        tiered = _run(_waterfall_config(sale=2_000_000.0, tiers=TIERS))
        assert base["sale_cash_for_final_split"] > 0
        assert npf.irr(base["limited_partner"]["cash_flow"]) * 100 < 12.0
        assert tiered["limited_partner"]["cash_flow"] == base["limited_partner"]["cash_flow"]
        assert [r["lp_amount"] for r in tiered["waterfall_tier_results"][1:]] == [0.0, 0.0]


class TestTierValidation:
    @pytest.mark.parametrize("tiers", [
        [],
        [{"irr_hurdle_percent": 10, "gp_promote_percent": 20}],
        [{"irr_hurdle_percent": 8, "gp_promote_percent": 20},
         {"irr_hurdle_percent": 8, "gp_promote_percent": 30}],
        [{"irr_hurdle_percent": 8, "gp_promote_percent": 120}],
        [{"irr_hurdle_percent": 8, "gp_promote_percent": -5}],
        [{"irr_hurdle_percent": 8}],
        [{"irr_hurdle_percent": 8, "gp_promote_percent": True}],
    ])
    def test_invalid_schedule_raises(self, tiers):
        with pytest.raises(ValueError):
            _run(_waterfall_config(tiers=tiers))
