"""SYNTHETIC workflow checks including Windows-style UTF-8 inputs."""
import json
from pathlib import Path

import numpy as np
import pytest
import yaml
from bs4 import BeautifulSoup

from assethold.engine import engine


@pytest.mark.parametrize("incomplete", [True, False])
def test_comparison_reports(tmp_path, monkeypatch, incomplete):
    path = Path("examples/workflows/keep-or-sell/input.yml")
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    spec = cfg["portfolio"]["keep_or_sell"]
    spec.pop("years")
    spec["holdings"][0]["source"] = "SYNTHETIC café <script> & £"
    if incomplete:
        spec["holdings"][1]["bad"].pop("income_growth")
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "input.yml"
    source.write_bytes(yaml.safe_dump(cfg, allow_unicode=True, line_break="\r\n").encode("utf-8"))
    result = engine(str(source))
    summary, report = map(Path, result["outputs"]["portfolio"])
    assert all(b"\r\n" not in f.read_bytes() for f in (summary, report))
    data = json.loads(summary.read_text(encoding="utf-8"))
    details = data["details"]
    assert details["years"] == 10 and details["ranked"] is not incomplete
    page = report.read_text(encoding="utf-8")
    assert "Cash and bonds held to maturity keep their nominal principal" in page
    assert page.count("<table>") == 1 and page.count('<th scope="row">') == 4
    assert page.index(details["answer"]) < page.index("<table>") < page.index("Inputs and sources")
    assert "café &lt;script&gt; &amp; £" in page and "<script" not in page
    assert "A calculation from your own inputs, not investment or tax advice." in page
    assert "Continual improvement" in page and "How it is calculated" in page
    if incomplete:
        deposit = BeautifulSoup(page, "html.parser").find(string="Deposit")
        assert data["screening_status"] == "FAIL"
        assert deposit is not None
        row = deposit.find_parent("tr").get_text()
        assert "—" in row and "Missing income growth in the bad case" in row
        assert "no ranking" in page and "Highest" not in page
    else:
        assert data["screening_status"] == "PASS" and "—" not in page
        assert "7.7%" in page and "+$370,176" in page and "10.4%" in page
        assert "-0.8%" in page and "1.7%" in page and "370,176.00" not in page
        building = details["rows"][0]
        assert building["base"]["keep_minus_sell"] == pytest.approx(370175.996357, abs=1e-6)
        assert round(building["bad"]["real_return"] * 100, 4) == -.8172


def test_break_even_reads_as_a_tie(tmp_path):
    from assethold.portfolio.keep_or_sell import keep_or_sell

    path = Path("examples/workflows/keep-or-sell/input.yml")
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    spec = cfg["portfolio"]["keep_or_sell"]
    spec["holdings"] = [spec["holdings"][3]]
    spec["other_use"]["rate"] = keep_or_sell(spec)["rows"][0]["base"]["break_even"]
    output = engine(cfg=cfg, embed=True, root_folder=str(tmp_path))["outputs"]["portfolio"]
    page = Path(output[1]).read_text(encoding="utf-8")
    assert "the same amount in the base case" in page
    assert ">$0</td>" in page


def test_missing_rates_explained_in_their_row(tmp_path):
    path = Path("examples/workflows/keep-or-sell/input.yml")
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    spec = cfg["portfolio"]["keep_or_sell"]
    cash = spec["holdings"][2]
    spec.update(years=np.int32(2), holdings=[cash])
    # With a $100 sale, doubling expenses gives -100, 230, -132 or -100, 220, -122.
    cash.update(value=100, tax_basis=100, income_tax=0)
    cash["base"].update(income=692, costs=462, cost_growth=1)
    cash["bad"].update(income=662, costs=442, cost_growth=1)
    output = engine(cfg=cfg, embed=True, root_folder=str(tmp_path))["outputs"]["portfolio"]
    data = json.loads(Path(output[0]).read_text(encoding="utf-8"))
    assert data["details"]["inputs"]["years"] == 2
    assert data["screening_status"] == "FLAG"
    page = Path(output[1]).read_text(encoding="utf-8")
    row = BeautifulSoup(page, "html.parser").select_one("tbody tr")
    assert row.get_text().count("—") == 4
    assert "Base case" in row.text and "No single return" in row.text
    assert "Bad case" in row.text and "No yearly return" in row.text
    for key in ("base", "bad"):
        case = data["details"]["rows"][0][key]
        assert case["yearly_return"] is case["real_return"] is case["break_even"] is None
        assert case["keep_minus_sell"] is not None
