"""Offline tests for the BLS CPI and FHFA house price providers (issue #43).

Both fixtures are NOT synthetic; they are unedited rows of the publishers'
replies, retrieved 26 Dec 2026:

* ``fixtures/bls_cpi_u_cuur0000sa0_excerpt.json``: four of the 120 data items
  of the BLS Public Data API v1 reply to
  ``POST https://api.bls.gov/publicAPI/v1/timeseries/data/`` with
  ``{"seriesid": ["CUUR0000SA0"], "startyear": "1975", "endyear": "1994"}``.
  The reply's message names the 10-year limit; the other 116 items are
  dropped, the rest is as received.
* ``fixtures/fhfa_hpi_at_us_and_census_excerpt.csv``: nine rows of
  ``https://www.fhfa.gov/hpi/download/quarterly_datasets/hpi_at_us_and_census.csv``
  (no header row; place, year, quarter, index). USA 1980 Q1 is 100.00.

No test reaches the network.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from assethold.modules.public_data import (
    BLS_API_V1_URL,
    FHFA_HPI_AT_US_CENSUS_URL,
    BlsSeriesProvider,
    FhfaHpiSeriesProvider,
    SeriesProvider,
    parse_bls_json,
    parse_fhfa_hpi_csv,
)

FIX = Path(__file__).parent / "fixtures"
BLS_TEXT = (FIX / "bls_cpi_u_cuur0000sa0_excerpt.json").read_text(encoding="utf-8")
FHFA_TEXT = (FIX / "fhfa_hpi_at_us_and_census_excerpt.csv").read_text(encoding="utf-8")


class TestParseBls:
    def test_spot_values_monthly_dates(self):
        s = parse_bls_json(BLS_TEXT, "CUUR0000SA0")
        assert s.loc["1975-01-01"] == 52.1
        assert s.loc["1975-02-01"] == 52.5
        assert s.loc["1984-12-01"] == 105.3
        assert s.index.is_monotonic_increasing
        assert s.name == "CUUR0000SA0"

    def test_failed_request_refused(self):
        bad = json.dumps({"status": "REQUEST_NOT_PROCESSED", "message": ["daily threshold"], "Results": {}})
        with pytest.raises(ValueError, match="daily threshold"):
            parse_bls_json(bad, "CUUR0000SA0")

    def test_annual_average_period_is_not_a_month(self):
        d = json.loads(BLS_TEXT)
        d["Results"]["series"][0]["data"].append(
            {"year": "1984", "period": "M13", "periodName": "Annual", "value": "103.9", "footnotes": [{}]}
        )
        s = parse_bls_json(json.dumps(d), "CUUR0000SA0")
        assert len(s) == 4

    def test_missing_value_is_nan(self):
        d = json.loads(BLS_TEXT)
        d["Results"]["series"][0]["data"][0]["value"] = "-"
        s = parse_bls_json(json.dumps(d), "CUUR0000SA0")
        assert s.isna().sum() == 1

    def test_wrong_series_refused(self):
        with pytest.raises(ValueError, match="CUSR0000SA0"):
            parse_bls_json(BLS_TEXT, "CUSR0000SA0")


class TestBlsProvider:
    def test_requests_ten_year_windows(self):
        calls = []

        def post(url, payload):
            calls.append((url, payload))
            return BLS_TEXT

        p = BlsSeriesProvider(post_json=post, first_year=1975, last_year=1996)
        assert isinstance(p, SeriesProvider)
        s = p.get_series("CUUR0000SA0")
        assert [(c[1]["startyear"], c[1]["endyear"]) for c in calls] == [
            ("1975", "1984"),
            ("1985", "1994"),
            ("1995", "1996"),
        ]
        assert all(c[0] == BLS_API_V1_URL for c in calls)
        assert all(c[1]["seriesid"] == ["CUUR0000SA0"] for c in calls)
        assert s.loc["1984-12-01"] == 105.3  # duplicates across windows collapse
        assert not s.index.duplicated().any()

    def test_start_end_slice(self):
        p = BlsSeriesProvider(post_json=lambda u, d: BLS_TEXT, first_year=1975, last_year=1984)
        s = p.get_series("CUUR0000SA0", start="1984-01-01")
        assert list(s.index.year) == [1984, 1984]

    def test_invalid_id_refused(self):
        p = BlsSeriesProvider(post_json=lambda u, d: BLS_TEXT)
        with pytest.raises(ValueError):
            p.get_series("CUUR0000SA0;drop")


class TestParseFhfa:
    def test_spot_values_quarter_start_dates(self):
        s = parse_fhfa_hpi_csv(FHFA_TEXT, "USA")
        assert s.loc["1975-01-01"] == 59.72
        assert s.loc["1975-10-01"] == 61.97
        assert s.loc["1980-01-01"] == 100.0
        assert s.loc["2026-07-01"] == 723.22
        assert len(s) == 7
        assert s.name == "USA"

    def test_other_place(self):
        s = parse_fhfa_hpi_csv(FHFA_TEXT, "DV_ENC")
        assert s.loc["1975-04-01"] == 62.53

    def test_unknown_place_refused(self):
        with pytest.raises(ValueError, match="XX"):
            parse_fhfa_hpi_csv(FHFA_TEXT, "XX")


class TestFhfaProvider:
    def test_fetches_the_us_and_census_file(self):
        urls = []
        p = FhfaHpiSeriesProvider(fetch_text=lambda u: urls.append(u) or FHFA_TEXT)
        assert isinstance(p, SeriesProvider)
        s = p.get_series("USA", start="1976-01-01")
        assert urls == [FHFA_HPI_AT_US_CENSUS_URL]
        assert list(s.index.year) == [1980, 2026, 2026]
