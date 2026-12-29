"""options writes a screening_status summary (issue #29).

Rule from the issue plan: PASS with the opportunity count in details; FLAG if
zero opportunities are found.
"""

import json

import pandas as pd

from assethold.modules.options.options import OptionsWorkflow
from assethold.modules.workflow_io import SCREENING_STATUSES

# Synthetic call chain: two strikes clear premium >= 1.0 and delta <= 0.45.
CHAIN = {
    "strike": [500.0, 510.0, 520.0, 540.0],
    "lastPrice": [12.00, 8.00, 4.25, 0.75],
    "bid": [11.50, 7.60, 4.00, 0.60],
    "ask": [12.50, 8.40, 4.50, 0.90],
    "delta": [0.55, 0.42, 0.31, 0.18],
}


def _cfg(tmp_path, filters):
    chain = tmp_path / "calls.csv"
    pd.DataFrame(CHAIN).to_csv(chain, index=False)
    return {
        "basename": "options",
        "options": {
            "ticker": "SYNTH",
            "shares": 100,
            "current_price": 500.0,
            "today": "2026-01-02",
            "expiry": "2026-02-01",
            "chain_csv": str(chain),
            "filters": filters,
            "outputs": {"opportunities_csv": str(tmp_path / "out" / "opportunities.csv")},
        },
    }


def _summary(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_opportunities_found_pass_with_count(tmp_path):
    OptionsWorkflow().router(
        _cfg(tmp_path, {"min_days_to_expiry": 20, "min_premium": 1.0, "max_delta": 0.45})
    )
    summary = _summary(tmp_path / "out" / "summary.json")
    assert summary["screening_status"] == "PASS"
    assert summary["screening_status"] in SCREENING_STATUSES
    assert summary["details"] == {"opportunity_count": 2, "reasons": []}


def test_no_opportunities_flags(tmp_path):
    OptionsWorkflow().router(_cfg(tmp_path, {"min_premium": 100.0}))
    summary = _summary(tmp_path / "out" / "summary.json")
    assert summary["screening_status"] == "FLAG"
    assert summary["details"] == {
        "opportunity_count": 0,
        "reasons": ["no opportunities found"],
    }


def test_summary_path_is_recorded_and_can_be_declared(tmp_path):
    cfg = _cfg(tmp_path, {})
    target = tmp_path / "elsewhere" / "verdict.json"
    cfg["options"]["outputs"]["summary_json"] = str(target)
    result = OptionsWorkflow().router(cfg)
    assert target.is_file()
    assert str(target) in result["outputs"]["options"]


def test_offline_missing_coverage_or_quote_has_a_reason(tmp_path):
    # One required field missing leaves no verified rows.
    for field in ("shares", "delta", "premium"):
        cfg = _cfg(tmp_path, {"min_premium": 1, "max_delta": 0.45})
        if field == "shares":
            cfg["options"].pop(field)
        else:
            cols = ["lastPrice", "bid", "ask"] if field == "premium" else [field]
            pd.DataFrame(CHAIN).drop(columns=cols).to_csv(tmp_path / "calls.csv", index=False)
        OptionsWorkflow().router(cfg)
        summary = _summary(tmp_path / "out/summary.json")
        assert summary["screening_status"] == "NOT_AVAILABLE"
        assert summary["details"]["opportunity_count"] is None
        reason = summary["details"]["reasons"][0]
        assert field in reason and "not available" in reason


def test_expired_chain_cannot_produce_a_count(tmp_path):
    cfg = _cfg(tmp_path, {})
    # February 1 minus February 2 gives -1 day remaining.
    cfg["options"]["today"] = "2026-02-02"
    OptionsWorkflow().router(cfg)
    summary = _summary(tmp_path / "out/summary.json")
    assert summary["screening_status"] == "NOT_AVAILABLE"
    assert "expired" in summary["details"]["reasons"][0]


def test_partial_delta_discloses_incomplete_screen(tmp_path):
    cfg = _cfg(tmp_path, {"max_delta": 0.45, "min_premium_per_share": 1.0})
    chain = pd.DataFrame(CHAIN)
    chain.loc[1, "delta"] = None
    chain.to_csv(tmp_path / "calls.csv", index=False)
    OptionsWorkflow().router(cfg)
    # 500 exceeds 0.45, 510 lacks delta, 540 pays 0.75 < 1. Only 520 is verified.
    table = pd.read_csv(tmp_path / "out/opportunities.csv")
    assert table.strike.tolist() == [520]
    summary = _summary(tmp_path / "out/summary.json")
    assert summary["screening_status"] == "NOT_AVAILABLE"
    assert "delta" in summary["details"]["reasons"][0]


def test_missing_price_cannot_produce_per_share_returns(tmp_path):
    cfg = _cfg(tmp_path, {"min_premium": 1})
    cfg["options"].pop("current_price")
    # Without the price, the premium / price return has no denominator.
    OptionsWorkflow().router(cfg)
    summary = _summary(tmp_path / "out/summary.json")
    assert summary["screening_status"] == "NOT_AVAILABLE"
    assert "current_price" in summary["details"]["reasons"][0]


def test_quote_on_the_floor_passes(tmp_path):
    # (0.01 + 0.09) / 2 = 0.05 exactly in decimal: one row and PASS.
    cfg = _cfg(tmp_path, {"min_premium_per_share": 0.05})
    pd.DataFrame({"strike": [520.0], "lastPrice": [9.0], "bid": [0.01], "ask": [0.09],
                  "delta": [0.3]}).to_csv(cfg["options"]["chain_csv"], index=False)
    OptionsWorkflow().router(cfg)
    summary = _summary(tmp_path / "out" / "summary.json")
    assert summary["screening_status"] == "PASS"
    assert summary["details"] == {"opportunity_count": 1, "reasons": []}


def test_nan_floor_is_not_available(tmp_path):
    OptionsWorkflow().router(_cfg(tmp_path, {"min_premium_per_share": float("nan")}))
    summary = _summary(tmp_path / "out" / "summary.json")
    assert summary["screening_status"] == "NOT_AVAILABLE"
    assert summary["details"]["reasons"] == ["not available: invalid min_premium"]
