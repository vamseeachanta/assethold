"""portfolio writes a self-contained report.html beside its summary (issue #29).

Synthetic positions and prices; no real holdings. The report is written only
when the run has an input file to echo (the engine path), as options and
fundamentals; the embed path, with no input file, writes no report.
"""

import json

import yaml

from assethold.modules.portfolio.portfolio import PortfolioWorkflow
from assethold.modules.workflow_io import input_file

TRANSACTIONS = (
    "Run Date,Account,Account Number,Action,Symbol,Description,Type,Price ($),Quantity,"
    "Commission ($),Fees ($),Accrued Interest ($),Amount ($),Settlement Date\n"
    "01/05/2026,Individual,X0001,YOU BOUGHT AAA (Cash),AAA,AAA FUND,Cash,10.00,60,,,,-600.00,01/06/2026\n"
    "01/06/2026,Individual,X0001,YOU BOUGHT BBB (Cash),BBB,BBB FUND,Cash,10.00,40,,,,-400.00,01/07/2026\n"
)


def _cfg(tmp_path, targets):
    data = tmp_path / "data"
    data.mkdir()
    (data / "transactions.csv").write_text(TRANSACTIONS, encoding="utf-8")
    lines = ["target_allocation:"] + [f"  {k}: {v}" for k, v in targets.items()]
    (tmp_path / "targets.yml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"basename": "portfolio", "portfolio": {
        "data_dir": str(data),
        "targets": str(tmp_path / "targets.yml"),
        "as_of": "2026-01-06",
        "prices_as_of": "2026-01-06",
        "prices": {"AAA": 10.0, "BBB": 10.0},
        "outputs": {
            "positions_csv": str(tmp_path / "out" / "positions.csv"),
            "allocation_csv": str(tmp_path / "out" / "allocation.csv"),
        },
    }}


def _run(tmp_path, cfg):
    source = tmp_path / "input.yml"
    source.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with input_file(str(source)):
        return PortfolioWorkflow().router(cfg)


def test_router_writes_report_with_an_input_file(tmp_path):
    # 600 / 1000 = 60 % AAA against a 60 % target: no drift, PASS.
    out = _run(tmp_path, _cfg(tmp_path, {"AAA": 0.6, "BBB": 0.4}))
    report = tmp_path / "out" / "report.html"
    assert str(report) in out["outputs"]["portfolio"]
    page = report.read_text(encoding="utf-8")
    # Verdict, both tables, a symbol, the drift detail, the as-of date and the echoed input.
    assert "PASS" in page and "Positions" in page and "Allocation" in page
    assert "AAA" in page and "max_abs_drift_pct" in page and "2026-01-06" in page
    assert "targets.yml" in page
    assert "<script" not in page and "https://" not in page


def test_router_writes_flag_report_for_drift(tmp_path):
    # 60 % AAA against a 50 % target drifts 10 pct points > 5: FLAG.
    _run(tmp_path, _cfg(tmp_path, {"AAA": 0.5, "BBB": 0.5}))
    summary = json.loads((tmp_path / "out" / "summary.json").read_text(encoding="utf-8"))
    assert summary["screening_status"] == "FLAG"
    assert "FLAG" in (tmp_path / "out" / "report.html").read_text(encoding="utf-8")


def test_router_honours_declared_report_path(tmp_path):
    cfg = _cfg(tmp_path, {"AAA": 0.6, "BBB": 0.4})
    target = tmp_path / "elsewhere" / "r.html"
    cfg["portfolio"]["outputs"]["report_html"] = str(target)
    _run(tmp_path, cfg)
    assert target.is_file()
    assert not (tmp_path / "out" / "report.html").exists()


def test_router_skips_report_without_input_file(tmp_path):
    out = PortfolioWorkflow().router(_cfg(tmp_path, {"AAA": 0.6, "BBB": 0.4}))
    assert not (tmp_path / "out" / "report.html").exists()
    assert all(not p.endswith("report.html") for p in out["outputs"]["portfolio"])
