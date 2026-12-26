"""Offline tests for the further H.15 packages (issue #42).

The two fixtures are NOT synthetic. Each is the six header lines and a few
unedited data rows of a Federal Reserve Board Data Download Program reply,
retrieved 26 Dec 2026 with ``lastobs=`` (all observations):

* ``fixtures/h15_monthly_averages_excerpt.csv``: package "Monthly Averages",
  series ``d7e27b7b09a3a7feae95b9c61781fcd8``;
* ``fixtures/h15_weekly_fed_funds_prime_discount_excerpt.csv``: package
  "Weekly Averages (Fed Funds, Prime and Discount rates)", series
  ``8e83f7f17c5cea4d190d85ae6737639f``.

Package ids were read from ``https://www.federalreserve.gov/datadownload/Choose.aspx?rel=H15``.
Board website information is in the public domain unless otherwise indicated
(``https://www.federalreserve.gov/disclaimer.htm``, "Copyright/trademark").
No test reaches the network.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from assethold.modules.public_data import (
    FED_DDP_CSV_URL,
    H15_PACKAGES,
    FedH15SeriesProvider,
    parse_fed_ddp_csv,
)

_FIX = Path(__file__).parent / "fixtures"
MONTHLY = (_FIX / "h15_monthly_averages_excerpt.csv").read_text(encoding="utf-8")
WEEKLY_FF = (_FIX / "h15_weekly_fed_funds_prime_discount_excerpt.csv").read_text(
    encoding="utf-8"
)


def _provider(package, text, seen=None):
    def fetch(url):
        if seen is not None:
            seen.append(url)
        return text

    return FedH15SeriesProvider(fetch_text=fetch, package=package)


class TestPackageIds:
    def test_ids_read_from_the_choose_page(self):
        assert H15_PACKAGES["monthly_averages"] == "d7e27b7b09a3a7feae95b9c61781fcd8"
        assert H15_PACKAGES["weekly_averages"] == "c3ec77dedd37c9aa112f71c9eba34b50"
        assert (
            H15_PACKAGES["weekly_fed_funds_prime_discount"]
            == "8e83f7f17c5cea4d190d85ae6737639f"
        )
        assert (
            H15_PACKAGES["treasury_constant_maturities"]
            == "bf17364827e38702b42a58cf8eaa3f78"
        )

    def test_url_names_the_package(self):
        seen: list[str] = []
        _provider("monthly_averages", MONTHLY, seen).get_series("RIFSPFF_N.M")
        assert seen == [
            FED_DDP_CSV_URL.format(release="H15", package="d7e27b7b09a3a7feae95b9c61781fcd8")
        ]


class TestMonthlyAverages:
    def test_fed_funds_effective(self):
        s = _provider("monthly_averages", MONTHLY).get_series("RIFSPFF_N.M")
        assert s.loc["2026-11-01"] == 3.88
        assert s.loc["1954-07-01"] == 0.80
        assert math.isnan(s.loc["1934-01-01"])  # blank: series starts July 1954

    def test_three_month_bill_discount_basis(self):
        s = _provider("monthly_averages", MONTHLY).get_series("RIFSGFSM03_N.M")
        assert s.loc["1934-01-01"] == 0.72
        assert s.loc["2026-11-01"] == 4.12

    def test_ten_year_inflation_indexed(self):
        s = _provider("monthly_averages", MONTHLY).get_series("RIFLGFCY10_XII_N.M")
        assert s.loc["2026-10-01"] == 2.78
        assert s.loc["2026-11-01"] == 2.77
        assert math.isnan(s.loc["1954-07-01"])

    def test_nd_is_missing(self):
        s = parse_fed_ddp_csv(MONTHLY, "RIFSGFSY01_N.M")  # 1-year bill, Jan 2003
        assert math.isnan(s.loc["2003-01-01"])
        assert s.loc["2026-11-01"] == 4.31

    def test_month_periods_become_month_start_dates(self):
        s = parse_fed_ddp_csv(MONTHLY, "RIFSPFF_N.M")
        assert [d.strftime("%Y-%m-%d") for d in s.index] == [
            "1934-01-01",
            "1954-07-01",
            "2003-01-01",
            "2026-10-01",
            "2026-11-01",
        ]

    def test_slice(self):
        s = _provider("monthly_averages", MONTHLY).get_series(
            "RIFSPFF_N.M", start="2026-01-01"
        )
        assert list(s.values) == [3.88, 3.88]


class TestWeeklyFedFunds:
    def test_week_ending_wednesday_values(self):
        p = _provider("weekly_fed_funds_prime_discount", WEEKLY_FF)
        assert p.get_series("RIFSPFF_N.WW").loc["2026-12-16"] == 4.14
        assert p.get_series("RIFSPBLP_N.WW").loc["2026-12-16"] == 7.25
        assert p.get_series("RIFSRP_F02_N.WW").loc["2026-12-09"] == 4.00

    def test_first_week(self):
        s = _provider("weekly_fed_funds_prime_discount", WEEKLY_FF).get_series(
            "RIFSPFF_N.WW"
        )
        assert s.loc["1954-07-07"] == 1.00


class TestSeriesIdSyntax:
    @pytest.mark.parametrize("sid", ["RIFSPFF_N.WW", "RIFLGFCY10_XII_N.WF", "RIFSPFF_N.M"])
    def test_frequency_suffixes_accepted(self, sid):
        # .B business day, .WW week ending Wednesday, .WF week ending Friday, .M month
        seen: list[str] = []
        p = _provider("monthly_averages", MONTHLY, seen)
        try:
            p.get_series(sid)
        except ValueError as exc:
            assert "invalid H.15 series id" not in str(exc)
        assert len(seen) == 1

    @pytest.mark.parametrize("sid", ["RIFSPFF_N.", "RIFSPFF_N.WWWW", "rifspff_n.m", "X.M&y=1"])
    def test_malformed_ids_refused_before_fetch(self, sid):
        seen: list[str] = []
        with pytest.raises(ValueError, match="invalid H.15 series id"):
            _provider("monthly_averages", MONTHLY, seen).get_series(sid)
        assert seen == []
