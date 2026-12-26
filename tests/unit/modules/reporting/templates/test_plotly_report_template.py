"""Direct tests for the Plotly HTML report template (part of #14).

``tests/conftest.py`` replaces plotly with a mock for the whole session, so the
``tpl`` fixture loads the installed plotly and a fresh copy of the template
module for each test, then restores the mocked modules. All data are SYNTHETIC.
"""

import importlib
import json
import re
import sys

import pandas as pd
import pytest

_RELOADED = (
    "plotly",
    "_plotly_utils",
    "assethold.modules.reporting.templates.plotly_report_template",
)


@pytest.fixture
def tpl():
    saved = dict(sys.modules)
    for name in list(sys.modules):
        if name.startswith(_RELOADED):
            del sys.modules[name]
    try:
        go = importlib.import_module("plotly.graph_objects")
        if not hasattr(go.Figure, "to_plotly_json"):
            pytest.skip("plotly is not installed")
        mod = importlib.import_module(_RELOADED[2])
        yield mod.PlotlyReportGenerator, go
    finally:
        for name in list(sys.modules):
            if name.startswith(_RELOADED):
                del sys.modules[name]
        sys.modules.update({k: v for k, v in saved.items() if k.startswith(_RELOADED)})


@pytest.fixture
def df():
    return pd.DataFrame(
        {
            "x": [1, 2, 3, 4],
            "y": [10.0, 12.5, 11.0, 13.0],
            "z": [4.0, 3.0, 2.0, 1.0],
            "group": ["A", "A", "B", "B"],
        }
    )


@pytest.fixture
def report(tpl):
    PlotlyReportGenerator, _ = tpl
    return PlotlyReportGenerator(
        title="Synthetic report", module_name="unit-test", repository_name="assethold"
    )


def _plot_payloads(html_text):
    """Return the JSON objects assigned to the plotNData variables."""
    return [
        json.loads(m)
        for m in re.findall(r"var plot\d+Data = (\{.*?\});\n", html_text, re.S)
    ]


def test_summary_stat_is_stored_with_unit(report):
    report.add_summary_stat("Records", "4", "rows")
    report.add_summary_stat("Mean", "11.6")
    assert report.summary_stats == {
        "Records": {"value": "4", "unit": "rows"},
        "Mean": {"value": "11.6", "unit": ""},
    }


def test_each_add_method_appends_one_figure(tpl, report, df):
    _, go = tpl
    report.add_line_plot(df, x="x", y="y", title="Line", color="group")
    report.add_scatter_plot(df, x="x", y="y", title="Scatter", size="z")
    report.add_bar_chart(df, x="group", y="y", title="Bar")
    report.add_histogram(df, column="y", title="Histogram", nbins=5)
    report.add_heatmap(df, title="Heatmap")
    report.add_custom_figure(go.Figure(go.Scatter(x=[0, 1], y=[1, 0])))
    assert len(report.figures) == 6
    assert all(isinstance(f, go.Figure) for f in report.figures)
    assert report.figures[0].layout.title.text == "Line"
    assert report.figures[3].data[0].nbinsx == 5


def test_heatmap_uses_numeric_columns_only(report, df):
    report.add_heatmap(df, title="Correlation")
    heat = report.figures[0].data[0]
    assert list(heat.x) == ["x", "y", "z"]
    # x and z are perfectly anti-correlated in the fixture.
    assert heat.z[0][2] == pytest.approx(-1.0)
    assert heat.z[1][1] == pytest.approx(1.0)


def test_generate_html_writes_one_container_and_payload_per_figure(
    report, df, tmp_path
):
    report.add_summary_stat("Records", "4", "rows")
    report.add_line_plot(df, x="x", y="y", title="Line")
    report.add_histogram(df, column="y", title="Histogram")
    out = tmp_path / "nested" / "report.html"

    report.generate_html(str(out))

    text = out.read_text(encoding="utf-8")
    assert text.startswith("<!DOCTYPE html>")
    assert text.count('class="plot-container"') == 2
    assert 'id="plot1"' in text and 'id="plot2"' in text
    assert '<div class="stat-label">Records</div>' in text
    payloads = _plot_payloads(text)
    assert len(payloads) == 2
    assert payloads[0]["layout"]["title"]["text"] == "Line"
    assert payloads[0]["data"][0]["x"] == [1, 2, 3, 4]


def test_generate_html_without_stats_has_no_stat_block(report, tmp_path):
    out = tmp_path / "empty.html"
    report.generate_html(str(out))
    text = out.read_text(encoding="utf-8")
    assert 'class="summary-stats"' not in text
    assert "plot-container" not in text.split("<style>")[0]
    assert _plot_payloads(text) == []


def test_header_and_stat_text_are_html_escaped(tpl, tmp_path):
    PlotlyReportGenerator, _ = tpl
    report = PlotlyReportGenerator(
        title="Returns <real> & fees", module_name="a&b", repository_name="<repo>"
    )
    report.add_summary_stat("P<50>", "<b>3</b>", "&%")
    out = tmp_path / "escaped.html"
    report.generate_html(str(out))
    text = out.read_text(encoding="utf-8")
    assert "<title>Returns &lt;real&gt; &amp; fees</title>" in text
    assert "<h1>Returns &lt;real&gt; &amp; fees</h1>" in text
    assert "a&amp;b" in text and "&lt;repo&gt;" in text
    assert '<div class="stat-label">P&lt;50&gt;</div>' in text
    assert "&lt;b&gt;3&lt;/b&gt;" in text
    assert "<b>3</b>" not in text


def test_figure_text_cannot_close_the_script_block(tpl, report, tmp_path):
    _, go = tpl
    fig = go.Figure(go.Scatter(x=[0], y=[0], name="</script><p>x</p>"))
    fig.update_layout(title="</script>")
    report.add_custom_figure(fig)
    out = tmp_path / "script.html"
    report.generate_html(str(out))
    text = out.read_text(encoding="utf-8")
    script = text.split("<script>\n", 1)[1]
    assert script.count("</script>") == 1
    payload = _plot_payloads(text)[0]
    assert payload["data"][0]["name"] == "</script><p>x</p>"
    assert payload["layout"]["title"]["text"] == "</script>"
