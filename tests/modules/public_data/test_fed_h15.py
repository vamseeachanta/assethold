"""Offline tests for the Federal Reserve Board H.15 provider (issue #42).

The fixture ``fixtures/h15_treasury_constant_maturities_excerpt.csv`` is NOT
synthetic: it is the six header lines and three data rows of the Board's Data
Download Program reply for the H.15 "Treasury Constant Maturities" package,
retrieved 26 Dec 2026 from
``https://www.federalreserve.gov/datadownload/Output.aspx?rel=H15&series=bf17364827e38702b42a58cf8eaa3f78&lastobs=&from=&to=&filetype=csv&label=include&layout=seriescolumn``.
Board website information is in the public domain unless otherwise indicated
(``https://www.federalreserve.gov/disclaimer.htm``, "Copyright/trademark").
The 22 Dec 2026 row equals the H.15 release page
(``https://www.federalreserve.gov/releases/h15/``, 10-year nominal 5.02).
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
    SeriesProvider,
    parse_fed_ddp_csv,
)

FIXTURE = (
    Path(__file__).parent / "fixtures" / "h15_treasury_constant_maturities_excerpt.csv"
).read_text(encoding="utf-8")

TEN_YEAR = "RIFLGFCY10_N.B"


class TestParseFedDdp:
    def test_spot_values(self):
        s = parse_fed_ddp_csv(FIXTURE, TEN_YEAR)
        assert s.loc["1962-01-02"] == 4.06
        assert s.loc["2026-12-22"] == 5.02
        assert s.name == TEN_YEAR

    def test_nd_is_missing(self):
        s = parse_fed_ddp_csv(FIXTURE, TEN_YEAR)
        assert math.isnan(s.loc["1962-02-12"])  # "ND": no data that day

    def test_blank_is_missing(self):
        s = parse_fed_ddp_csv(FIXTURE, "RIFLGFCM01_N.B")  # 1-month starts in 2001
        assert math.isnan(s.loc["1962-01-02"])
        assert s.loc["2026-12-22"] == 4.34

    def test_index_sorted_dates(self):
        s = parse_fed_ddp_csv(FIXTURE, TEN_YEAR)
        assert s.index.is_monotonic_increasing
        assert s.index.name == "date"

    def test_unknown_series_refused(self):
        with pytest.raises(ValueError, match="RIFLGFCY99_N.B"):
            parse_fed_ddp_csv(FIXTURE, "RIFLGFCY99_N.B")

    def test_not_a_ddp_reply_refused(self):
        with pytest.raises(ValueError, match="Time Period"):
            parse_fed_ddp_csv("<html>maintenance</html>", TEN_YEAR)

    def test_multiplier_other_than_one_refused(self):
        text = FIXTURE.replace('"Multiplier:","1"', '"Multiplier:","1000"', 1)
        with pytest.raises(ValueError, match="multiplier"):
            parse_fed_ddp_csv(text, "RIFLGFCM01_N.B")


class TestFedH15Provider:
    def _provider(self, seen):
        def fetch(url):
            seen.append(url)
            return FIXTURE

        return FedH15SeriesProvider(fetch_text=fetch)

    def test_is_series_provider(self):
        assert isinstance(FedH15SeriesProvider(fetch_text=lambda u: FIXTURE), SeriesProvider)

    def test_url_names_the_package(self):
        seen: list[str] = []
        self._provider(seen).get_series(TEN_YEAR)
        assert seen == [
            FED_DDP_CSV_URL.format(
                release="H15", package=H15_PACKAGES["treasury_constant_maturities"]
            )
        ]
        assert seen[0].startswith("https://www.federalreserve.gov/datadownload/Output.aspx?")

    def test_slice(self):
        s = self._provider([]).get_series(TEN_YEAR, start="2000-01-01")
        assert list(s.values) == [5.02]

    def test_invalid_series_id_refused_before_fetch(self):
        seen: list[str] = []
        with pytest.raises(ValueError, match="invalid H.15 series id"):
            self._provider(seen).get_series("DGS10&x=1")
        assert seen == []

    def test_unknown_package_refused(self):
        with pytest.raises(ValueError, match="unknown H.15 package"):
            FedH15SeriesProvider(fetch_text=lambda u: FIXTURE, package="swaps")
