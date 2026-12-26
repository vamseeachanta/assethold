"""Offline tests for the World Bank Pink Sheet provider (issue #43).

The fixture ``fixtures/wb_pink_sheet_monthly_prices_excerpt.csv`` is NOT
synthetic. It holds unedited cells of the ``Monthly Prices`` sheet of
``CMO-Historical-Data-Monthly.xlsx`` ("Updated on December 02, 2026"),
retrieved 26 Dec 2026 from the link "Monthly prices" on
``https://www.worldbank.org/en/research/commodity-markets``:

* the six title, header and unit rows, and the first three and last three
  data rows (1960M01 to 1960M03, 2026M09 to 2026M11);
* four of the 89 columns: the period column (A), ``Crude oil, Brent`` (C),
  ``Crude oil, WTI`` (E) and ``Gold`` (BR).

The repository's leak scan refuses office documents, so each test rebuilds a
small workbook from the excerpt in memory, with the same layout: numbers as
numbers, ``…`` and period labels as text. No test reaches the network.
"""

from __future__ import annotations

import csv
import io
import math
from pathlib import Path

import openpyxl
import pytest

from assethold.modules.public_data import (
    PINK_SHEET_MONTHLY_URL,
    SeriesProvider,
    WorldBankPinkSheetSeriesProvider,
    parse_pink_sheet_monthly_xlsx,
)

FIXTURE = Path(__file__).parent / "fixtures" / "wb_pink_sheet_monthly_prices_excerpt.csv"


def _cell(text: str):
    if text == "":
        return None
    try:
        number = float(text)
    except ValueError:
        return text
    return int(number) if number.is_integer() and "." not in text else number


def _workbook(rows: list[list[str]], sheet: str = "Monthly Prices") -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    for row in rows:
        ws.append([_cell(c) for c in row])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _rows() -> list[list[str]]:
    with FIXTURE.open(encoding="utf-8", newline="") as f:
        return [list(r) for r in csv.reader(f)]


XLSX = _workbook(_rows())


class TestParse:
    def test_gold_spot_values_monthly_dates(self):
        s = parse_pink_sheet_monthly_xlsx(XLSX, "Gold")
        assert s.loc["1960-01-01"] == 35
        assert s.loc["2026-09-01"] == 4319
        assert s.loc["2026-11-01"] == 3821
        assert len(s) == 6
        assert s.index.is_monotonic_increasing
        assert s.name == "Gold"

    def test_unit_and_release_date_kept(self):
        s = parse_pink_sheet_monthly_xlsx(XLSX, "Gold")
        assert s.attrs["unit"] == "$/troy oz"
        assert s.attrs["updated"] == "2026-12-02"
        assert parse_pink_sheet_monthly_xlsx(XLSX, "Crude oil, Brent").attrs["unit"] == "$/bbl"

    def test_ellipsis_is_missing_not_zero(self):
        s = parse_pink_sheet_monthly_xlsx(XLSX, "Crude oil, WTI")
        assert s.loc["1960-01-01":"1960-03-01"].isna().all()
        assert s.loc["2026-10-01"] == 97.7

    def test_unknown_series_refused_with_names(self):
        with pytest.raises(ValueError, match="Crude oil, Brent"):
            parse_pink_sheet_monthly_xlsx(XLSX, "Silver")

    def test_unexpected_text_value_refused(self):
        rows = _rows()
        rows[-1][3] = "n/a"
        with pytest.raises(ValueError, match="2026M11"):
            parse_pink_sheet_monthly_xlsx(_workbook(rows), "Gold")

    def test_missing_sheet_refused(self):
        with pytest.raises(ValueError, match="Monthly Prices"):
            parse_pink_sheet_monthly_xlsx(_workbook(_rows(), sheet="Sheet1"), "Gold")

    def test_layout_without_unit_row_refused(self):
        rows = _rows()
        del rows[5]
        with pytest.raises(ValueError, match="unit"):
            parse_pink_sheet_monthly_xlsx(_workbook(rows), "Gold")

    def test_not_a_workbook_refused(self):
        with pytest.raises(ValueError, match="not an xlsx"):
            parse_pink_sheet_monthly_xlsx(b"<html>moved</html>", "Gold")


class TestProvider:
    def test_one_fetch_of_the_release_url_and_slicing(self):
        calls = []

        def fetch(url):
            calls.append(url)
            return XLSX

        p = WorldBankPinkSheetSeriesProvider(fetch_bytes=fetch)
        s = p.get_series("Gold", start="2026-10-01")
        assert calls == [PINK_SHEET_MONTHLY_URL]
        assert list(s) == [4105, 3821]
        assert s.attrs["unit"] == "$/troy oz"

    def test_url_can_be_given_for_a_later_release(self):
        calls = []
        url = "https://thedocs.worldbank.org/en/doc/x/related/CMO-Historical-Data-Monthly.xlsx"
        p = WorldBankPinkSheetSeriesProvider(fetch_bytes=lambda u: calls.append(u) or XLSX, url=url)
        p.get_series("Gold")
        assert calls == [url]

    def test_non_https_url_refused(self):
        with pytest.raises(ValueError, match="https"):
            WorldBankPinkSheetSeriesProvider(url="http://example.org/a.xlsx")

    def test_invalid_series_id_refused_before_fetch(self):
        p = WorldBankPinkSheetSeriesProvider(fetch_bytes=lambda u: pytest.fail("fetched"))
        with pytest.raises(ValueError, match="invalid"):
            p.get_series("Gold;rm")

    def test_is_a_series_provider(self):
        assert isinstance(WorldBankPinkSheetSeriesProvider(fetch_bytes=lambda u: XLSX), SeriesProvider)

    def test_release_url_is_the_december_2026_file(self):
        assert PINK_SHEET_MONTHLY_URL.startswith("https://thedocs.worldbank.org/")
        assert PINK_SHEET_MONTHLY_URL.endswith("/CMO-Historical-Data-Monthly.xlsx")
        assert "74e8be41ceb20fa0da750cda2f6b9e4e-0050012026" in PINK_SHEET_MONTHLY_URL

    def test_values_are_floats(self):
        s = parse_pink_sheet_monthly_xlsx(XLSX, "Crude oil, Brent")
        assert s.dtype == float
        assert math.isclose(s.loc["2026-11-01"], 95.3)
