"""Offline tests for the USDA ERS farm income and wealth provider (issue #43).

The fixture is NOT synthetic: ``fixtures/usda_ers_farm_income_wealth_excerpt.csv``
holds the header and six unedited rows (ISO-8859-1 bytes as received) of
``December-2-2026-release.csv``, the only member of
``https://www.ers.usda.gov/media/30472/december-2-2026-release.zip``
(retrieved 27 Dec 2026). The tests zip it again in memory; no test reaches the
network.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from assethold.modules.public_data import (
    USDA_ERS_FARM_INCOME_WEALTH_URL,
    SeriesProvider,
    UsdaErsFarmIncomeWealthProvider,
    parse_ers_farm_income_wealth_csv,
)

FIX = Path(__file__).parent / "fixtures"
CSV_BYTES = (FIX / "usda_ers_farm_income_wealth_excerpt.csv").read_bytes()


def _zip(member: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("December-2-2026-release.csv", member)
    return buf.getvalue()


def test_parse_us_farm_real_estate_value_dated_at_year_end():
    s = parse_ers_farm_income_wealth_csv(CSV_BYTES, "FAAUSRE--EXP")
    assert list(s.index) == [pd.Timestamp(f"{y}-12-31") for y in (1910, 1911, 2024, 2025, 2026)]
    # Amounts as printed, in $1,000 (unit_desc "$1,000" padded with no-break spaces).
    assert s.loc["1910-12-31"] == 31_770_000
    assert s.loc["2025-12-31"] == 3_602_101_581
    assert s.name == "FAAUSRE--EXP"
    assert s.attrs["unit"] == "$1,000"


def test_parse_keeps_one_key_only_and_refuses_unknown_key():
    assert len(parse_ers_farm_income_wealth_csv(CSV_BYTES, "CRAUSAC--VAP")) == 1
    with pytest.raises(ValueError, match="no artificialKey"):
        parse_ers_farm_income_wealth_csv(CSV_BYTES, "FAAUSXX--EXP")


def test_provider_unzips_the_release_and_slices():
    calls = []

    def fetch(url: str) -> bytes:
        calls.append(url)
        return _zip(CSV_BYTES)

    p = UsdaErsFarmIncomeWealthProvider(fetch_bytes=fetch)
    assert isinstance(p, SeriesProvider)
    s = p.get_series("FAAUSRE--EXP", start="2024-01-01", end="2025-12-31")
    assert calls == [USDA_ERS_FARM_INCOME_WEALTH_URL]
    assert list(s.values) == [3_488_705_202, 3_602_101_581]


def test_provider_refuses_malformed_key_before_fetching():
    p = UsdaErsFarmIncomeWealthProvider(fetch_bytes=lambda url: pytest.fail("fetched"))
    with pytest.raises(ValueError, match="invalid ERS"):
        p.get_series("FAA US; drop")
