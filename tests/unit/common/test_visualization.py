"""Direct tests for ``assethold.common.visualization`` (part of #14).

``tests/conftest.py`` replaces plotly with a mock for the whole session; the
JSON test loads the installed plotly through the ``real_plotly`` fixture and
restores the mock afterwards. All data are SYNTHETIC.
"""

import importlib
import json
import sys

import pandas as pd
import pytest

from assethold.common.visualization import Visualization


@pytest.fixture
def real_plotly():
    saved = dict(sys.modules)
    reloaded = ("plotly", "_plotly_utils")
    for name in list(sys.modules):
        if name.startswith(reloaded):
            del sys.modules[name]
    try:
        plotly = importlib.import_module("plotly")
        importlib.import_module("plotly.utils")
        if not hasattr(plotly.utils, "PlotlyJSONEncoder"):
            pytest.skip("plotly is not installed")
        yield plotly
    finally:
        for name in list(sys.modules):
            if name.startswith(reloaded):
                del sys.modules[name]
        sys.modules.update({k: v for k, v in saved.items() if k.startswith(reloaded)})


@pytest.fixture
def df():
    return pd.DataFrame(
        {
            "t": [0, 1, 2],
            "a": [1.0, 2.0, 3.0],
            "b": [3.0, 2.0, 1.0],
            "size": [5.0, 10.0, 20.0],
            "label": ["p", "q", "r"],
        }
    )


def test_default_layout_and_colors():
    viz = Visualization()
    assert viz.plot_data == {"data": [], "layout": {}}
    assert viz.default_layout["title"] == "Title"
    # Default palette is the 20-colour Tableau set as hex strings.
    assert len(viz.colors) == 20
    assert viz.colors[0] == "#1f77b4"
    assert viz.get_colors(n=8)[0] == "#75968f"


def test_custom_size_ref_formula():
    # sizeref = 2 * max / sizemax**2
    assert Visualization().get_custom_size_ref(20.0, sizemax=40) == pytest.approx(
        2 * 20.0 / 1600
    )
    assert Visualization().get_custom_size_ref(8.0) == pytest.approx(0.01)


def test_one_trace_per_y_column_with_palette_colours(df):
    cfg = {
        "data_source": df,
        "type": "scatter",
        "mode": "lines",
        "x": ["t"],
        "y": ["a", "b"],
        "name": ["A", "B"],
        "line": {"color": None},
    }
    viz = Visualization(cfg)
    out = viz.get_plotly_data(cfg)
    traces = out["data"]
    assert [t["name"] for t in traces] == ["A", "B"]
    assert list(traces[0]["x"]) == [0, 1, 2]
    assert list(traces[1]["y"]) == [3.0, 2.0, 1.0]
    assert "data_source" not in traces[0]
    assert traces[0]["line"]["color"] == viz.colors[0]
    assert traces[1]["line"]["color"] == viz.colors[1]
    assert out["layout"] == viz.default_layout


def test_index_as_x_and_given_layout(df):
    layout = {"title": "Synthetic"}
    cfg = {
        "data_source": df,
        "x": ["index"],
        "y": ["a"],
        "name": ["A"],
        "line": {"color": "#000000"},
        "layout": layout,
    }
    out = Visualization(cfg).get_plotly_data(cfg)
    assert out["data"][0]["x"] == [0, 1, 2]
    assert out["data"][0]["line"]["color"] == "#000000"
    assert out["layout"] == layout


def test_json_format_returns_a_string(real_plotly, df):
    cfg = {
        "data_source": df,
        "x": ["t"],
        "y": ["a"],
        "name": ["A"],
        "line": {"color": "#111111"},
        "format": "json",
    }
    out = Visualization(cfg).get_plotly_data(cfg)
    parsed = json.loads(out)
    assert parsed["data"][0]["y"] == [1.0, 2.0, 3.0]


def test_text_and_marker_size_ref_from_columns(df):
    cfg = {
        "data_source": df,
        "type": "scatter",
        "mode": "markers",
        "x": ["t"],
        "y": ["a"],
        "name": ["A"],
        "text": ["label"],
        "marker": {"sizecolumn": "size", "sizerefcolumn": "size", "sizemax": 40},
    }
    out = Visualization(cfg).get_plotly_data(cfg)
    trace = out["data"][0]
    assert list(trace["text"]) == ["p", "q", "r"]
    assert list(trace["marker"]["size"]) == [5.0, 10.0, 20.0]
    assert trace["marker"]["sizeref"] == pytest.approx(2 * 20.0 / 40**2)


def test_grouped_traces_by_legend_column():
    df = pd.DataFrame(
        {"t": [0, 1, 0, 1], "v": [1.0, 2.0, 3.0, 4.0], "g": ["u", "u", "w", "w"]}
    )
    cfg = {
        "data_source": df,
        "type": "bar",
        "x": ["t"],
        "y": ["v"],
        "name_column_legend_groups": "g",
    }
    out = Visualization(cfg).get_plotly_data(cfg)
    assert [t["name"] for t in out["data"]] == ["u", "w"]
    assert all(t["type"] == "bar" for t in out["data"])
    assert list(out["data"][1]["y"]) == [3.0, 4.0]


def test_missing_y_column_gives_no_traces(df):
    # Current behaviour: a missing column is logged at debug level and the
    # traces built so far are returned (none here).
    cfg = {
        "data_source": df,
        "x": ["t"],
        "y": ["missing"],
        "name": ["M"],
        "line": {"color": "#000000"},
    }
    out = Visualization(cfg).get_plotly_data(cfg)
    assert out["data"] == []
