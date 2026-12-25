"""Tests for the terminal outlook table and its caveats (issue #13).

Results are built by hand from SYNTHETIC values, so every cell is exact.
"""
import numpy as np
import pytest

from assethold.projection import (
    OUTLOOK_CAVEATS,
    ProjectionResult,
    format_outlook_table,
)


def _result(days, p10, p50, p90, start=100_000.0):
    steps = np.arange(days + 1)
    terminal = {10.0: p10, 50.0: p50, 90.0: p90}
    bands = {p: np.linspace(start, v, days + 1) for p, v in terminal.items()}
    return ProjectionResult(
        start_value=start,
        horizon_days=days,
        percentiles=(10.0, 50.0, 90.0),
        terminal=terminal,
        bands=bands,
        steps=steps,
        sample_paths=np.empty((0, days + 1)),
        model="gbm",
        seed=1,
    )


@pytest.fixture
def results():
    # SYNTHETIC figures copied from the issue's illustrative table.
    return {
        "3-month": _result(63, 92_000.0, 98_000.0, 106_000.0),
        "10-year": _result(2520, 59_000.0, 291_000.0, 891_000.0),
    }


def test_rows_columns_and_values(results):
    text = format_outlook_table(results, as_of="2026-04-14")
    lines = text.splitlines()
    assert lines[0] == "Portfolio Future Outlook (as of 2026-04-14)"
    assert lines[1] == "Current value: $100,000"
    header = next(line for line in lines if "P50" in line)
    assert header.split() == ["P10", "(bear)", "P50", "(median)", "P90", "(bull)"]
    row3 = next(line for line in lines if line.startswith("3-month:"))
    assert row3.split() == ["3-month:", "$92,000", "$98,000", "$106,000"]
    row10 = next(line for line in lines if line.startswith("10-year:"))
    assert row10.split() == ["10-year:", "$59,000", "$291,000", "$891,000"]
    # Rows keep the order of the mapping.
    assert lines.index(row3) < lines.index(row10)


def test_caveats_printed_after_table(results):
    text = format_outlook_table(results)
    assert "as of" not in text.splitlines()[0]
    for caveat in OUTLOOK_CAVEATS:
        assert f"- {caveat}" in text
    assert text.index("10-year:") < text.index(OUTLOOK_CAVEATS[0])


def test_caveats_match_issue():
    assert OUTLOOK_CAVEATS[0] == "Past performance does not predict future results"
    assert len(OUTLOOK_CAVEATS) == 5


def test_model_line(results):
    text = format_outlook_table(results)
    assert "Model: gbm, seed 1" in text


def test_rejects_empty_and_mixed_start():
    with pytest.raises(ValueError):
        format_outlook_table({})
    mixed = {"a": _result(5, 1.0, 2.0, 3.0), "b": _result(5, 1.0, 2.0, 3.0, start=5.0)}
    with pytest.raises(ValueError):
        format_outlook_table(mixed)


def test_rejects_missing_percentile(results):
    with pytest.raises(ValueError):
        format_outlook_table(results, percentiles=(5.0, 50.0, 95.0))
