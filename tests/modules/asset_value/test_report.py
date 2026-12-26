"""Asset-class contrast report on the SYNTHETIC fixture (issue #45).

Expected values are worked by hand from docs/asset_value_method.md on
fixtures/synthetic_inputs.yml; no market value is asserted.

Hand values (percent per year unless marked):
- price vs anchor: equities 30/18 - 1 = +66.667 %, gold 100/60 - 1 = +66.667 %,
  housing 0.05/0.04 - 1 = +25.000 %, commodities 50/50 - 1 = 0, bonds
  -8 x (1.045/1.025 - 1 - 0.01) = -7.610 %, cash none.
- best base: cash 1.04/1.02 - 1 = 1.961 against bonds 1.045/1.025 - 1 = 1.951.
- best higher_inflation: housing 1.028 x 1.005 x 1.25^-0.1 - 1 = 1.034
  (bonds 1.045/1.055 - 1 = -0.948, cash 1.04/1.05 - 1 = -0.952).
- best policy_normalised: bonds 1.035/1.025 - 1 = 0.976
  (cash 1.025/1.02 - 1 = 0.490, housing 1.028 x 1.25^-0.1 - 1 = 0.531).
- lowest of all: gold (5/3)^-0.1 - 1 = -4.980 in every scenario.
"""

from __future__ import annotations

from pathlib import Path

from assethold.modules.asset_value import projection, report

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_inputs.yml"
EDUCATION = "General education only, not personalised financial advice"


def _build(**kw):
    spec = projection.load_inputs(FIXTURE)
    return report.build_report(spec, projection.project(spec), **kw)


def test_education_line_near_the_top_and_synthetic_banner():
    md = _build().markdown
    head = md.splitlines()[:6]
    assert any(EDUCATION in line for line in head)
    assert any("SYNTHETIC" in line for line in head)


def test_summary_opens_with_rich_and_cheap_against_anchors():
    rep = _build()
    assert rep.above_anchor == ["equities", "gold", "housing"]
    assert rep.below_anchor == ["bonds"]
    assert rep.at_anchor == ["commodities"]
    assert rep.no_anchor == ["cash"]
    summary = rep.markdown.split("## Executive summary", 1)[1].split("\n## ", 1)[0]
    assert "Above their anchors: equities (+66.667 %), gold (+66.667 %), housing (+25.000 %)" in summary
    assert "Below its anchor: bonds (-7.610 %)" in summary


def test_best_class_in_each_scenario():
    rep = _build()
    assert rep.best_by_scenario == {
        "base": "cash",
        "higher_inflation": "housing",
        "policy_normalised": "bonds",
    }
    assert rep.lowest == ("gold", "base")


def test_real_return_table_rows_and_caption_below():
    md = _build().markdown
    assert "| housing | 1.034 | 1.034 | 0.531 | 0.531 | 1.034 | +25.000 |" in md
    assert "| cash | 1.961 | -0.952 | 0.490 | -0.952 | 1.961 | no anchor |" in md
    table_end = md.index("| cash |")
    assert md.index("Table 1.", table_end) > table_end


def test_practice_section_ties_every_point_to_evidence():
    md = _build().markdown
    section = md.split("## Good practice for any holder", 1)[1].split("\n## ", 1)[0]
    points = [line for line in section.splitlines() if line.startswith("- ")]
    assert len(points) == 7
    assert all("Evidence:" in p for p in points)
    # gold over 10 years: (1 - 0.04980)^10 = 0.6000; half borrowed at no real cost, no
    # rebalancing: equity 2 x 0.6 - 1 = 0.200 of the start, 0.2^(1/10) - 1 = -14.866 %/yr.
    assert "-4.980 %/yr (gold, base)" in section
    assert "leaves equity of 0.200 of the start, -14.866 %/yr" in section
    assert "## Continual improvement" in md


def test_chart_link_when_given():
    md = _build(chart_path="asset_value_chart.png").markdown
    assert "![" in md and "(asset_value_chart.png)" in md


def test_html_is_built_from_the_markdown():
    rep = _build()
    html = rep.html
    assert html.startswith("<!DOCTYPE html>")
    assert "<h1>" in html and "<table>" in html and "<li>" in html
    assert EDUCATION in html
    assert "<td>housing</td>" in html


def test_html_escapes_text():
    assert "&lt;b&gt;" in report.markdown_to_html("a <b> tag")


def test_negative_real_income_is_not_called_price_alone():
    spec = projection.load_inputs(FIXTURE)
    spec["classes"]["cash"]["inputs"]["expected_inflation"] = 0.05  # 1.04/1.05 - 1 = -0.952
    md = report.build_report(spec, projection.project(spec)).markdown
    section = md.split("## Good practice for any holder", 1)[1].split("\n## ", 1)[0]
    income = next(line for line in section.splitlines() if "real income" in line and line.startswith("- "))
    assert "rest on the price alone: gold" in income and "cash" not in income.split("price alone")[1].split(".")[0]
    assert "Real income below zero (inflation above the yield): cash (-0.952 %/yr)" in income


def test_leverage_that_wipes_out_the_equity_is_stated():
    spec = projection.load_inputs(FIXTURE)
    spec["classes"]["gold"]["inputs"]["nominal_price"] = 600.0  # real 200 vs 60: (1/3.333)^0.1 - 1
    md = report.build_report(spec, projection.project(spec)).markdown
    # asset ends at 0.3 of the start; 2 x 0.3 - 1 < 0: the loan exceeds the asset
    assert "the loan is larger than the asset at the end" in md
