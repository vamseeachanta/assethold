"""Held-unchanged caveat with cash flows, and the Plotly fan chart (issue #13).

Results are built by hand from SYNTHETIC values.
"""
import numpy as np
import pytest

from assethold.projection import (
    OUTLOOK_CAVEATS,
    ProjectionResult,
    fan_chart_figure,
    fan_chart_spec,
    format_outlook_table,
    write_fan_chart,
)

pytestmark = pytest.mark.unit

HELD = "Projection assumes current positions held unchanged"


@pytest.fixture
def real_plotly():
    """The real plotly package in place of the conftest mocks, for one test."""
    import sys

    def ours(name):
        return name == "plotly" or name.startswith("plotly.")

    saved = {k: v for k, v in sys.modules.items() if ours(k)}
    for name in saved:
        del sys.modules[name]
    try:
        yield pytest.importorskip("plotly.graph_objects")
    finally:
        for name in [k for k in sys.modules if ours(k)]:
            del sys.modules[name]
        sys.modules.update(saved)


def _result(days=4, meta=None, start=100.0):
    steps = np.arange(days + 1)
    terminal = {10.0: 90.0, 50.0: 110.0, 90.0: 130.0}
    bands = {p: np.linspace(start, v, days + 1) for p, v in terminal.items()}
    return ProjectionResult(
        start_value=start, horizon_days=days, percentiles=(10.0, 50.0, 90.0),
        terminal=terminal, bands=bands, steps=steps,
        sample_paths=np.vstack([np.linspace(start, 120.0, days + 1)]),
        model="gbm", seed=7, meta=dict(meta or {}),
    )


def test_held_unchanged_caveat_without_cash_flows():
    text = format_outlook_table({"1-year": _result()})
    assert f"- {HELD}" in text.splitlines()


def test_held_unchanged_caveat_names_the_cash_flows():
    meta = {"contribution": 50.0, "contribution_every_days": 2}
    lines = format_outlook_table({"1-year": _result(meta=meta)}).splitlines()
    assert f"- {HELD}" not in lines
    assert f"- {HELD} apart from the cash flows stated above" in lines
    # the other caveats are unchanged and keep their order
    others = [c for c in OUTLOOK_CAVEATS if c != HELD]
    assert [line[2:] for line in lines if line[2:] in others] == others


def test_fan_chart_figure_traces(real_plotly):
    spec = fan_chart_spec(_result(), historical_values=[95.0, 98.0], milestones=[125.0])
    fig = fan_chart_figure(spec)
    names = [t.name for t in fig.data]
    assert names[:2] == ["P10-P90", "P10-P90"]
    assert "P50 (median)" in names and "Current value" in names and "History" in names
    median = next(t for t in fig.data if t.name == "P50 (median)")
    assert list(median.y) == pytest.approx(spec["median"]["values"])
    assert list(median.x) == spec["x"]["steps"]
    band_upper = fig.data[1]
    assert band_upper.fill == "tonexty"
    assert list(band_upper.y) == pytest.approx(spec["bands"][0]["upper"])
    assert [s.y0 for s in fig.layout.shapes] == [125.0]
    assert fig.layout.title.text == "Portfolio Future Outlook"


def test_write_fan_chart_html(tmp_path, real_plotly):
    out = write_fan_chart(fan_chart_spec(_result()), tmp_path / "fan.html")
    assert out == [tmp_path / "fan.html"]
    text = out[0].read_text(encoding="utf-8")
    assert "P50 (median)" in text and "plotly" in text.lower()


def test_write_fan_chart_rejects_unknown_suffix(tmp_path):
    with pytest.raises(ValueError, match=".html or .png"):
        write_fan_chart(fan_chart_spec(_result()), tmp_path / "fan.svg")
