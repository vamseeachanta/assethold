# SYNTHETIC test fixtures.
"""market_alerts writes a screening_status summary (issue #29).

Rule from the issue plan: FLAG if the alerts list is non-empty, else PASS.
"""

import json

from assethold.modules.market_alerts.market_alerts import MarketAlertsWorkflow
from assethold.modules.market_alerts.marketdata import FixtureProvider, Quote
from assethold.modules.workflow_io import SCREENING_STATUSES


def _cfg(tmp_path, outputs=None):
    return {
        "basename": "market_alerts",
        "market_alerts": {
            "positions": [{"ticker": "SYNA", "usd": 1000}, {"ticker": "SYNB", "usd": 3000}],
            "signals": {"price_move_pct": 5.0},
            "outputs": outputs if outputs is not None else {
                "snapshot_csv": str(tmp_path / "out" / "snapshot.csv"),
                "alerts_json": str(tmp_path / "out" / "alerts.json"),
            },
        },
    }


def _provider(syna_price):
    return FixtureProvider({
        "SYNA": Quote(ticker="SYNA", price=syna_price, prev_close=100.0),
        "SYNB": Quote(ticker="SYNB", price=100.5, prev_close=100.0),
    })


def _summary(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_quiet_day_passes(tmp_path):
    MarketAlertsWorkflow().router(_cfg(tmp_path), provider=_provider(101.0))
    summary = _summary(tmp_path / "out" / "summary.json")
    assert summary["screening_status"] == "PASS"
    assert summary["screening_status"] in SCREENING_STATUSES
    assert summary["details"] == {"alert_count": 0, "reasons": []}


def test_any_alert_flags(tmp_path):
    # SYNA +10 % against a 5 % move threshold: one move alert.
    MarketAlertsWorkflow().router(_cfg(tmp_path), provider=_provider(110.0))
    summary = _summary(tmp_path / "out" / "summary.json")
    assert summary["screening_status"] == "FLAG"
    assert summary["details"] == {"alert_count": 1, "reasons": ["1 alert(s) raised"]}


def test_summary_path_is_recorded_and_can_be_declared(tmp_path):
    target = tmp_path / "elsewhere" / "verdict.json"
    cfg = _cfg(tmp_path, {"alerts_json": str(tmp_path / "a.json"), "summary_json": str(target)})
    result = MarketAlertsWorkflow().router(cfg, provider=_provider(101.0))
    assert target.is_file()
    assert str(target) in result["outputs"]["market_alerts"]


def test_no_declared_outputs_writes_no_summary(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = MarketAlertsWorkflow().router(_cfg(tmp_path, {}), provider=_provider(101.0))
    assert result["outputs"]["market_alerts"] == []
    assert list(tmp_path.iterdir()) == []
