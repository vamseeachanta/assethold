"""``workflow_report.write_html_report``: self-contained HTML report per workflow run (#29)."""

import re

import pandas as pd
import pytest

from assethold.modules.workflow_io import SCREENING_STATUSES, output_root
from assethold.modules.workflow_report import write_html_report

INPUT_YML = (
    "basename: risk_metrics\n"
    "risk_metrics:\n"
    "  note: <synthetic & example>\n"
    "  outputs:\n"
    "    metrics_csv: outputs/metrics.csv\n"
)


def _write(tmp_path, **overrides):
    input_file = tmp_path / "input.yml"
    input_file.write_text(INPUT_YML, encoding="utf-8")
    kwargs = dict(
        title="Risk metrics (synthetic)",
        screening_status="FLAG",
        tables={"Metrics": pd.DataFrame({"ticker": ["AAA", "BBB"], "sharpe": [0.5, -0.25]})},
        input_file=str(input_file),
        details={"min_sharpe": 0.0, "flagged": ["BBB"]},
        data_as_of="2026-06-27",
    )
    kwargs.update(overrides)
    path = write_html_report(str(tmp_path / "out" / "report.html"), **kwargs)
    return path, path.read_text(encoding="utf-8")


def test_report_holds_title_verdict_tables_details_and_input(tmp_path):
    path, html = _write(tmp_path)
    assert path == tmp_path / "out" / "report.html"
    assert html.startswith("<!DOCTYPE html>")
    assert "<title>Risk metrics (synthetic)</title>" in html
    assert 'class="verdict verdict-flag"' in html and "screening_status: FLAG" in html
    assert "<h2>Metrics</h2>" in html and "<td>BBB</td>" in html and "-0.25" in html
    assert "min_sharpe" in html and "flagged" in html
    # The input is echoed verbatim, HTML-escaped.
    assert "note: &lt;synthetic &amp; example&gt;" in html
    assert "<details><summary>Input (verbatim)</summary>" in html


def test_report_is_self_contained(tmp_path):
    _, html = _write(tmp_path)
    assert "http://" not in html and "https://" not in html
    assert "<script" not in html.lower()
    assert not re.search(r"<link\b|\bsrc=|@import", html)
    assert "<style>" in html


def test_provenance_footer_stamps_assethold_and_data_as_of(tmp_path, monkeypatch):
    from assethold.modules import workflow_report

    calls = []

    def fake_provenance(input_hash_value, *, package_name, data_as_of):
        calls.append((input_hash_value, package_name, data_as_of))
        return {"code_version": {"package_version": "9.9.9", "git_sha": "abc1234"},
                "standard_revisions": [], "data_as_of": data_as_of, "input_hash": None}

    monkeypatch.setattr(workflow_report, "make_provenance", fake_provenance)
    _, html = _write(tmp_path)
    assert calls == [(None, "assethold", "2026-06-27")]
    assert "assethold 9.9.9" in html and "git abc1234" in html and "data as of 2026-06-27" in html


def test_missing_data_as_of_and_version_render_na(tmp_path, monkeypatch):
    from assethold.modules import workflow_report

    monkeypatch.setattr(
        workflow_report, "make_provenance",
        lambda h, *, package_name, data_as_of: {
            "code_version": {"package_version": None, "git_sha": None}, "data_as_of": data_as_of},
    )
    _, html = _write(tmp_path, data_as_of=None)
    assert "assethold n/a" in html and "git n/a" in html and "data as of n/a" in html


@pytest.mark.parametrize("status", SCREENING_STATUSES)
def test_every_status_renders_its_banner(tmp_path, status):
    _, html = _write(tmp_path, screening_status=status)
    assert f'class="verdict verdict-{status.lower()}"' in html


@pytest.mark.parametrize("status", ["pass", "OK", "", None])
def test_invalid_status_is_refused_and_nothing_is_written(tmp_path, status):
    with pytest.raises(ValueError, match="screening_status"):
        _write(tmp_path, screening_status=status)
    assert not (tmp_path / "out" / "report.html").exists()


def test_table_values_are_escaped(tmp_path):
    frame = pd.DataFrame({"name": ["<b>x</b>"]})
    _, html = _write(tmp_path, tables={"T": frame})
    assert "&lt;b&gt;x&lt;/b&gt;" in html and "<b>x</b>" not in html


def test_bytes_are_lf_only_and_repeatable(tmp_path):
    path, first = _write(tmp_path)
    _, second = _write(tmp_path)
    assert first == second
    assert b"\r\n" not in path.read_bytes()


def test_embed_output_root_rebases_the_report(tmp_path):
    input_file = tmp_path / "input.yml"
    input_file.write_text(INPUT_YML, encoding="utf-8")
    root = tmp_path / "embed"
    with output_root(str(root)):
        path = write_html_report("rel/report.html", title="t", screening_status="PASS",
                                 tables={}, input_file=str(input_file), details={})
    assert path == root / "rel" / "report.html" and path.is_file()
