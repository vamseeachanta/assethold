"""Offline tests for the Shiller ``ie_data.xls`` reader (issue #43).

The fixture ``fixtures/shiller_ie_data_data_sheet_excerpt.csv`` is NOT
synthetic. It holds unedited cells of sheet ``Data`` of R. J. Shiller's
``ie_data.xls`` (file last saved 4 Sep 2024, SHA-256
59532175bd1b95cee294de96fe05856cfb109663e235b5c2e5a496b258ba00c3, the same
file as ``tests/modules/asset_value/test_excess_cape_yield.py``), retrieved
27 Dec 2026 from the download link on shillerdata.com:

* sheet rows 1 to 8 (titles and the three-row header);
* data rows 1871.01 to 1871.03, 1871.09 to 1871.11, 1990.01 and 2024.06 to
  2024.09, and the closing note row;
* columns A to G (Date, P, D, E, CPI, Date Fraction, Rate GS10).

Excel holds the Date column as a number, so October is ``1871.1``. The
1990.01 row (CPI 127.4, GS10 8.21) is also a row of the #44 test.
The leak scan refuses office documents, so the tests rebuild the sheet as a
``DataFrame`` read with ``header=None``. No test reaches the network.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path

import pandas as pd
import pytest

from assethold.modules.public_data import (
    SHILLER_IE_DATA_URL,
    SeriesProvider,
    ShillerIeDataSeriesProvider,
    parse_shiller_ie_data_sheet,
)
from assethold.modules.public_data import providers

FIXTURE = Path(__file__).parent / "fixtures" / "shiller_ie_data_data_sheet_excerpt.csv"


def _cell(text: str):
    if text == "":
        return math.nan
    try:
        return float(text)
    except ValueError:
        return text


def _sheet(rows: list[list[str]] | None = None) -> pd.DataFrame:
    if rows is None:
        with FIXTURE.open(newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
    return pd.DataFrame([[_cell(c) for c in r] for r in rows], dtype=object)


def test_price_series_dates_and_values():
    s = parse_shiller_ie_data_sheet(_sheet(), "P")
    assert s.name == "P"
    assert s.index[0] == pd.Timestamp("1871-01-01")
    assert s.index[-1] == pd.Timestamp("2024-09-01")
    assert len(s) == 11
    assert s[pd.Timestamp("1990-01-01")] == 339.97
    assert s[pd.Timestamp("2024-09-01")] == 5520.07
    assert s.attrs["label"] == "S&P Comp. P"


def test_october_is_stored_as_point_one():
    # 1871.1 is October 1871, not January; 1871.11 is November.
    s = parse_shiller_ie_data_sheet(_sheet(), "P")
    assert s[pd.Timestamp("1871-10-01")] == 4.59
    assert s[pd.Timestamp("1871-11-01")] == 4.64
    assert s.index.is_monotonic_increasing and s.index.is_unique


def test_dividend_blank_months_are_nan_not_dropped():
    s = parse_shiller_ie_data_sheet(_sheet(), "D")
    assert s[pd.Timestamp("2024-06-01")] == pytest.approx(71.97579960471046, abs=0)
    assert math.isnan(s[pd.Timestamp("2024-07-01")])
    assert len(s) == 11


@pytest.mark.parametrize("series_id,value", [("CPI", 127.4), ("GS10", 8.21), ("E", 22.49)])
def test_other_input_columns(series_id, value):
    s = parse_shiller_ie_data_sheet(_sheet(), series_id)
    assert s[pd.Timestamp("1990-01-01")] == value


def test_unknown_series_refused():
    with pytest.raises(ValueError, match="not an input column"):
        parse_shiller_ie_data_sheet(_sheet(), "CAPE")


def test_moved_header_refused():
    rows = list(csv.reader(FIXTURE.open(newline="", encoding="utf-8")))
    rows[7][3] = "Earnings"
    with pytest.raises(ValueError, match="header"):
        parse_shiller_ie_data_sheet(_sheet(rows), "E")


def test_text_in_a_value_cell_refused():
    rows = list(csv.reader(FIXTURE.open(newline="", encoding="utf-8")))
    rows[8][1] = "n/a"
    with pytest.raises(ValueError, match="not a number"):
        parse_shiller_ie_data_sheet(_sheet(rows), "P")


def test_bad_month_refused():
    rows = list(csv.reader(FIXTURE.open(newline="", encoding="utf-8")))
    rows[8][0] = "1871.13"
    with pytest.raises(ValueError, match="month"):
        parse_shiller_ie_data_sheet(_sheet(rows), "P")


def test_provider_fetches_once_and_slices(monkeypatch):
    calls = []

    def fetch(url: str) -> bytes:
        calls.append(url)
        return b"xls bytes"

    monkeypatch.setattr(providers, "_read_shiller_data_sheet", lambda content: _sheet())
    p = ShillerIeDataSeriesProvider(fetch_bytes=fetch)
    assert isinstance(p, SeriesProvider)
    s = p.get_series("P", start="1990-01-01", end="2024-07-31")
    assert calls == [SHILLER_IE_DATA_URL]
    assert list(s.index) == [pd.Timestamp(d) for d in ("1990-01-01", "2024-06-01", "2024-07-01")]
    assert s.attrs["label"] == "S&P Comp. P"


def test_provider_refuses_http_url():
    with pytest.raises(ValueError, match="https"):
        ShillerIeDataSeriesProvider(url="http://www.econ.yale.edu/~shiller/data/ie_data.xls")
