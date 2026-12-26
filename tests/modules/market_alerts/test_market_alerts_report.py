"""market_alerts writes and records report.html when the run has an input file (issue #29)."""

import yaml

from assethold.modules.market_alerts.market_alerts import MarketAlertsWorkflow
from assethold.modules.market_alerts.marketdata import FixtureProvider, Quote
from assethold.modules.workflow_io import input_file

# Synthetic tickers and fixture quotes; no real holdings.


def _cfg(tmp_path, **extra_outputs):
    outputs = {
        "snapshot_csv": str(tmp_path / "out" / "snapshot.csv"),
        "alerts_json": str(tmp_path / "out" / "alerts.json"),
        **extra_outputs,
    }
    return {
        "basename": "market_alerts",
        "market_alerts": {
            "positions": [{"ticker": "SYNA", "usd": 1000}, {"ticker": "SYNB", "usd": 3000}],
            "signals": {"price_move_pct": 5.0},
            "outputs": outputs,
        },
    }


def _provider(syna_price):
    return FixtureProvider({
        "SYNA": Quote(ticker="SYNA", price=syna_price, prev_close=100.0),
        "SYNB": Quote(ticker="SYNB", price=100.5, prev_close=100.0),
    })


def _run(tmp_path, cfg, syna_price=110.0, source_text=None):
    source = tmp_path / "input.yml"
    source.write_text(source_text or yaml.safe_dump(cfg), encoding="utf-8")
    with input_file(str(source)):
        return MarketAlertsWorkflow().router(cfg, provider=_provider(syna_price))


def test_router_writes_report_beside_the_first_output(tmp_path):
    out = _run(tmp_path, _cfg(tmp_path))
    report = tmp_path / "out" / "report.html"
    assert str(report) in out["outputs"]["market_alerts"]
    page = report.read_text(encoding="utf-8")
    assert "FLAG" in page  # SYNA +10 % against a 5 % threshold
    assert "SYNA" in page and "SYNB" in page  # holdings table
    assert "vs prev close" in page  # alerts table
    assert "price_move_pct" in page  # the input echo
    assert "<script" not in page and "https://" not in page


def test_quiet_day_report_says_pass_and_no_alerts(tmp_path):
    _run(tmp_path, _cfg(tmp_path), syna_price=101.0)
    page = (tmp_path / "out" / "report.html").read_text(encoding="utf-8")
    assert "PASS" in page
    assert "No alerts" in page


def test_router_honours_declared_report_html_path(tmp_path):
    target = tmp_path / "elsewhere" / "r.html"
    _run(tmp_path, _cfg(tmp_path, report_html=str(target)), source_text="basename: market_alerts\n")
    assert target.is_file()
    assert not (tmp_path / "out" / "report.html").exists()


def test_router_writes_no_report_without_an_input_file(tmp_path):
    out = MarketAlertsWorkflow().router(_cfg(tmp_path), provider=_provider(110.0))
    assert not (tmp_path / "out" / "report.html").exists()
    assert all(not p.endswith("report.html") for p in out["outputs"]["market_alerts"])


def test_router_writes_no_report_without_declared_outputs(tmp_path):
    cfg = _cfg(tmp_path)
    cfg["market_alerts"]["outputs"] = {}
    _run(tmp_path, cfg)
    assert not any(tmp_path.rglob("report.html"))


def test_report_sits_beside_a_lone_declared_summary(tmp_path):
    cfg = _cfg(tmp_path)
    cfg["market_alerts"]["outputs"] = {"summary_json": str(tmp_path / "s" / "summary.json")}
    _run(tmp_path, cfg)
    assert (tmp_path / "s" / "report.html").is_file()


def test_lone_declared_report_html_is_written(tmp_path):
    # Codex point on #106: a run that declares only report_html wrote no report.
    target = tmp_path / "only" / "report.html"
    cfg = _cfg(tmp_path)
    cfg["market_alerts"]["outputs"] = {"report_html": str(target)}
    out = _run(tmp_path, cfg)
    assert target.is_file()
    assert "FLAG" in target.read_text(encoding="utf-8")
    assert str(target) in out["outputs"]["market_alerts"]
    assert not (tmp_path / "only" / "summary.json").exists()  # no summary was declared
