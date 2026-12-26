"""Offline tests for the Pink Sheet ``Monthly Indices`` parser (issue #43).

The fixture ``fixtures/wb_pink_sheet_monthly_indices_excerpt.csv`` is NOT
synthetic. It holds unedited cells of the ``Monthly Indices`` sheet of
``CMO-Historical-Data-Monthly.xlsx`` ("Updated on December 02, 2026",
SHA-256 d7a05495...4e14), retrieved 26 Dec 2026 from the same release link
as ``PINK_SHEET_MONTHLY_URL``:

* the nine title, blank and grouped-header rows, and the first three and
  last three data rows (1960M01 to 1960M03, 2026M09 to 2026M11);
* eight of the 81 columns: the period column (A), ``Total Index`` (B),
  ``Energy`` (C), ``Non-energy **`` (D), ``Grains`` (I),
  ``Metals  & Minerals`` (O), ``Base Metals (ex. iron ore)`` (P) and
  ``Precious Metals`` (Q). The single-space cells of the fourth header row
  are kept as they are in the workbook.

As in ``test_world_bank_pink_sheet.py``, each test rebuilds a small workbook
from the excerpt in memory. No test reaches the network.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

import openpyxl
import pytest

from assethold.modules.public_data import (
    PINK_SHEET_MONTHLY_URL,
    SeriesProvider,
    WorldBankPinkSheetIndexProvider,
    parse_pink_sheet_indices_xlsx,
)

FIXTURE = Path(__file__).parent / "fixtures" / "wb_pink_sheet_monthly_indices_excerpt.csv"


def _cell(text: str):
    if text == "":
        return None
    try:
        number = float(text)
    except ValueError:
        return text
    return int(number) if number.is_integer() and "." not in text else number


def _workbook(rows: list[list[str]], sheet: str = "Monthly Indices") -> bytes:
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
    def test_total_index_values_monthly_dates(self):
        s = parse_pink_sheet_indices_xlsx(XLSX, "Total Index")
        assert list(s) == [7.6, 7.6, 7.6, 142.9, 149.2, 126.2]
        assert str(s.index[0].date()) == "1960-01-01"
        assert str(s.index[-1].date()) == "2026-11-01"
        assert s.index.is_monotonic_increasing
        assert s.dtype == float
        assert s.name == "Total Index"

    def test_names_from_every_header_row(self):
        # first, second, third and fourth grouped-header rows
        assert parse_pink_sheet_indices_xlsx(XLSX, "Precious Metals").loc["2026-11-01"] == 290.1
        assert parse_pink_sheet_indices_xlsx(XLSX, "Metals & Minerals").loc["2026-11-01"] == 135.4
        assert parse_pink_sheet_indices_xlsx(XLSX, "Base Metals (ex. iron ore)").loc["1960-03-01"] == 13.9
        assert parse_pink_sheet_indices_xlsx(XLSX, "Grains").loc["2026-10-01"] == 118.2

    def test_footnote_marker_dropped_from_name_kept_in_attrs(self):
        s = parse_pink_sheet_indices_xlsx(XLSX, "Non-energy")
        assert s.loc["2026-11-01"] == 123.1
        assert s.attrs["label"] == "Non-energy **"

    def test_base_unit_and_release_date_kept(self):
        s = parse_pink_sheet_indices_xlsx(XLSX, "Energy")
        assert s.attrs["unit"] == "index, 2010=100, nominal US dollars"
        assert s.attrs["base"] == "2010=100"
        assert s.attrs["updated"] == "2026-12-02"

    def test_unknown_index_refused_with_names(self):
        with pytest.raises(ValueError, match="Precious Metals"):
            parse_pink_sheet_indices_xlsx(XLSX, "Gold")

    def test_title_without_base_year_refused(self):
        rows = _rows()
        rows[1][0] = "monthly indices based on nominal US dollars, 1960 to present"
        with pytest.raises(ValueError, match="2010=100"):
            parse_pink_sheet_indices_xlsx(_workbook(rows), "Energy")

    def test_column_with_two_labels_refused(self):
        rows = _rows()
        rows[6][2] = "Energy sub-index"
        with pytest.raises(ValueError, match="two labels"):
            parse_pink_sheet_indices_xlsx(_workbook(rows), "Energy")

    def test_unexpected_text_value_refused(self):
        rows = _rows()
        rows[-1][1] = "n/a"
        with pytest.raises(ValueError, match="2026M11"):
            parse_pink_sheet_indices_xlsx(_workbook(rows), "Total Index")

    def test_missing_sheet_refused(self):
        with pytest.raises(ValueError, match="Monthly Indices"):
            parse_pink_sheet_indices_xlsx(_workbook(_rows(), sheet="Monthly Prices"), "Energy")

    def test_not_a_workbook_refused(self):
        with pytest.raises(ValueError, match="not an xlsx"):
            parse_pink_sheet_indices_xlsx(b"<html>moved</html>", "Energy")


class TestProvider:
    def test_one_fetch_of_the_release_url_and_slicing(self):
        calls = []

        def fetch(url):
            calls.append(url)
            return XLSX

        p = WorldBankPinkSheetIndexProvider(fetch_bytes=fetch)
        s = p.get_series("Precious Metals", start="2026-10-01")
        assert calls == [PINK_SHEET_MONTHLY_URL]
        assert list(s) == [317.6, 290.1]
        assert s.attrs["base"] == "2010=100"

    def test_non_https_url_refused(self):
        with pytest.raises(ValueError, match="https"):
            WorldBankPinkSheetIndexProvider(url="http://example.org/a.xlsx")

    def test_invalid_index_name_refused_before_fetch(self):
        p = WorldBankPinkSheetIndexProvider(fetch_bytes=lambda u: pytest.fail("fetched"))
        with pytest.raises(ValueError, match="invalid"):
            p.get_series("Energy;rm")

    def test_is_a_series_provider(self):
        assert isinstance(WorldBankPinkSheetIndexProvider(fetch_bytes=lambda u: XLSX), SeriesProvider)
