"""SYNTHETIC workflow checks including Windows-style UTF-8 inputs."""
import json
from pathlib import Path

import pytest
import yaml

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
    assert page.count("<table>") == 1 and page.count('<th scope="row">') == 4
    assert page.index(details["answer"]) < page.index("<table>") < page.index("Inputs and sources")
    assert "café &lt;script&gt; &amp; £" in page and "<script" not in page
    assert "A calculation from your own inputs, not investment or tax advice." in page
    assert "Continual improvement" in page and "How it is calculated" in page
    if incomplete:
        assert data["screening_status"] == "FAIL" and "Missing bad income growth" in page
        assert "no ranking" in page and "Highest" not in page
    else:
        assert data["screening_status"] == "FLAG" and "No single return" in page
        assert "7.6801%" in page and "+370,176.00" in page and "10.3721%" in page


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
    assert ">0.00</td>" in page
