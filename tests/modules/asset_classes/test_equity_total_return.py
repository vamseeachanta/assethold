"""Equity total-return index from a price and an annual dividend rate (issue #43).

Method source: R. J. Shiller, https://shillerdata.com/ (read 27 Dec 2026):
monthly dividends are "computed from the S&P four-quarter totals for the
quarters since 1926, with linear interpolation to monthly figures"; before
1926 they are annual Cowles data "interpolated from annual data"; prices are
"monthly averages of daily closing prices". So ``D`` is an annual rate and a
month earns ``D/12``.

Comparator: ``ie_data.xls`` (file last saved 4 Sep 2024, SHA-256
59532175bd1b95cee294de96fe05856cfb109663e235b5c2e5a496b258ba00c3), sheet
``Data``, column J "Real Total Return Price". Over all 1 841 month pairs with
a dividend (1871-02 to 2024-06), ``J_t / J_(t-1)`` equals
``(P_t + D_t / 12) / P_(t-1) * CPI_(t-1) / CPI_t`` to 5.1e-16; using
``D_(t-1)`` in place of ``D_t`` misses by up to 1.1e-3. That comparison runs
in ``test_whole_sheet_matches_column_j`` (``live_data``); no workbook value is
committed here, because its reuse terms are not established. The offline
cases are SYNTHETIC.
"""

from __future__ import annotations

import math

import pandas as pd
import pytest

from assethold.modules.asset_classes import real_value as rv


def _month(label: str) -> pd.Timestamp:
    year, month = label.split(".")
    return pd.Timestamp(year=int(year), month=int(month), day=1)


def _monthly(values, start="2000-01-01"):
    idx = pd.date_range(start, periods=len(values), freq="MS")
    return pd.Series(values, index=idx, dtype=float)


def test_real_index_uses_the_dividend_of_the_same_month():
    # SYNTHETIC. D changes from 12 to 24, so D_t and D_(t-1) give different ratios:
    # (102 + 24/12) / 100 * 100/101 = 1.04 / 1.01, not (102 + 12/12) / 100 / 1.01.
    idx = [_month("2000.01"), _month("2000.02")]
    price = pd.Series([100.0, 102.0], index=idx)
    dividend = pd.Series([12.0, 24.0], index=idx)
    cpi = pd.Series([100.0, 101.0], index=idx)
    real = rv.deflate(rv.equity_total_return_index(price, dividend), cpi)
    assert real.iloc[1] / real.iloc[0] == pytest.approx(1.04 / 1.01, rel=1e-14)


def test_missing_calendar_month_is_refused():
    # SYNTHETIC. January and March without February would chain two months of
    # price change with one month of dividend.
    idx = pd.to_datetime(["2000-01-01", "2000-03-01"])
    price = pd.Series([100.0, 100.0], index=idx)
    dividend = pd.Series([12.0, 12.0], index=idx)
    with pytest.raises(ValueError, match="month"):
        rv.equity_total_return_index(price, dividend)


def test_hand_case_month_earns_one_twelfth_of_the_annual_rate():
    # SYNTHETIC. Month 2: (102 + 12/12) / 100 = 1.03; month 3: (99 + 24/12) / 102.
    price = _monthly([100.0, 102.0, 99.0])
    dividend = _monthly([6.0, 12.0, 24.0])
    out = rv.equity_total_return_index(price, dividend)
    assert out.iloc[0] == pytest.approx(100.0)
    assert out.iloc[1] == pytest.approx(103.0, abs=1e-12)
    assert out.iloc[2] == pytest.approx(103.0 * 101.0 / 102.0, abs=1e-12)


def test_trailing_months_without_a_dividend_are_dropped_not_priced_alone():
    # SYNTHETIC. The sheet leaves D blank for its last months; Shiller's column J
    # then runs on price alone. Here the index ends at the last dividend month.
    price = _monthly([100.0, 101.0, 102.0, 103.0])
    dividend = _monthly([12.0, 12.0, math.nan, math.nan])
    out = rv.equity_total_return_index(price, dividend)
    assert list(out.index) == list(price.index[:2])
    assert out.iloc[1] == pytest.approx(102.0, abs=1e-12)


def test_interior_dividend_gap_is_refused():
    price = _monthly([100.0, 101.0, 102.0])
    dividend = _monthly([12.0, math.nan, 12.0])
    with pytest.raises(ValueError, match="dividend"):
        rv.equity_total_return_index(price, dividend)


def test_dividend_on_a_date_without_a_price_is_refused():
    price = _monthly([100.0, 101.0])
    dividend = _monthly([12.0, 12.0, 12.0])
    with pytest.raises(ValueError, match="price"):
        rv.equity_total_return_index(price, dividend)


def test_negative_dividend_rate_is_refused():
    price = _monthly([100.0, 101.0])
    dividend = _monthly([12.0, -1.0])
    with pytest.raises(ValueError, match="negative"):
        rv.equity_total_return_index(price, dividend)


def test_no_dividend_at_all_is_refused():
    price = _monthly([100.0, 101.0])
    dividend = _monthly([math.nan, math.nan])
    with pytest.raises(ValueError, match="dividend"):
        rv.equity_total_return_index(price, dividend)


@pytest.mark.live_data
def test_whole_sheet_matches_column_j():  # pragma: no cover - network
    pytest.importorskip("xlrd")
    from assethold.modules.public_data import ShillerIeDataSeriesProvider
    from assethold.modules.public_data.providers import (
        SHILLER_IE_DATA_URL,
        _read_shiller_data_sheet,
        urllib_fetch_bytes,
    )

    content = urllib_fetch_bytes(SHILLER_IE_DATA_URL)
    provider = ShillerIeDataSeriesProvider(fetch_bytes=lambda url: content)
    price, dividend, cpi = (provider.get_series(k) for k in ("P", "D", "CPI"))
    real = rv.deflate(rv.equity_total_return_index(price, dividend), cpi)
    sheet = _read_shiller_data_sheet(content)
    header = next(i for i, v in enumerate(sheet.iloc[:, 0]) if v == "Date")
    col_j = pd.Series(
        sheet.iloc[header + 1 : header + 1 + len(real), 9].astype(float).to_numpy(),
        index=real.index,
    )
    got = real / real.shift(1)
    want = col_j / col_j.shift(1)
    assert (got - want).abs().iloc[1:].max() < 1e-12


# --- build_asset_class with an annual-rate income (issue #43) -----------------


class _FixtureProvider:
    def __init__(self, data):
        self.data = data

    def get_series(self, series_id, start=None, end=None):
        return self.data[series_id]


def _equity_spec():
    return {
        "asset_class": "synthetic_equity",
        "price": {"series_id": "P", "source": "fixture", "url": "https://example.org/p"},
        "income": {
            "series_id": "D",
            "kind": "annual_rate",
            "source": "fixture",
            "url": "https://example.org/d",
        },
        "deflator": {"series_id": "CPI", "source": "fixture", "url": "https://example.org/cpi"},
        "units": "real total-return index, base 100",
        "licence": "synthetic",
    }


def _equity_data(months=36, start="2000-01-01"):
    # SYNTHETIC. Price rises 1 % a month, D is 12 a year, CPI flat for a year then +10 %.
    idx = pd.date_range(start, periods=months, freq="MS")
    price = pd.Series([100.0 * 1.01**i for i in range(months)], index=idx)
    div = pd.Series(12.0, index=idx)
    cpi = pd.Series([100.0 if i < 12 else 110.0 for i in range(months)], index=idx)
    return {"P": price, "D": div, "CPI": cpi}


def test_build_monthly_equity_reinvests_one_twelfth_of_the_rate_each_month():
    data = _equity_data()
    table, sidecar = rv.build_asset_class(
        _equity_spec(), _FixtureProvider(data), retrieval_date="2026-12-27", annual=False
    )
    want = rv.equity_total_return_index(data["P"], data["D"])
    assert table["nominal_index"].tolist() == pytest.approx(want.tolist(), rel=1e-14)
    # Month 2: (101 + 1) / 100.
    assert table["nominal_index"].iloc[1] == pytest.approx(102.0, abs=1e-12)
    assert table["real_index"].iloc[12] == pytest.approx(want.iloc[12] / 1.1, rel=1e-14)
    assert sidecar["income_included"] is True
    assert "D_t/12" in sidecar["method"]
    rv.validate_sidecar(sidecar)


def test_build_annual_equity_takes_december_of_the_monthly_index():
    data = _equity_data()
    table, sidecar = rv.build_asset_class(
        _equity_spec(), _FixtureProvider(data), retrieval_date="2026-12-27"
    )
    monthly = rv.equity_total_return_index(data["P"], data["D"])
    dec = monthly[monthly.index.month == 12]
    assert [d.year for d in table.index] == [2000, 2001, 2002]
    # Annual nominal index is the December level rebased to 100 at the first year.
    assert table["nominal_index"].tolist() == pytest.approx(
        (100.0 * dec / dec.iloc[0]).tolist(), rel=1e-14
    )
    # CPI annual means 100, 110, 110.
    assert table["real_index"].iloc[1] == pytest.approx(
        table["nominal_index"].iloc[1] / 1.1, rel=1e-14
    )
    assert "reinvested monthly" in sidecar["method"]
    rv.validate_sidecar(sidecar)


def test_build_annual_rate_income_refuses_a_non_monthly_price():
    data = _equity_data()
    data["P"] = data["P"].iloc[::3]
    data["D"] = data["D"].iloc[::3]
    with pytest.raises(ValueError, match="monthly"):
        rv.build_asset_class(_equity_spec(), _FixtureProvider(data), retrieval_date="2026-12-27")


def test_build_refuses_unknown_income_kind():
    spec = _equity_spec()
    spec["income"]["kind"] = "quarterly_total"
    with pytest.raises(ValueError, match="income kind"):
        rv.build_asset_class(spec, _FixtureProvider(_equity_data()), retrieval_date="2026-12-27")


def test_committed_spec_routes_us_equities_to_shiller():
    from pathlib import Path

    import yaml

    root = Path(__file__).resolve().parents[3]
    spec = yaml.safe_load((root / "data/derived/asset_classes/spec.yml").read_text())
    eq = {e["asset_class"]: e for e in spec["asset_classes"]}["us_equities_shiller"]
    assert (eq["price"]["provider"], eq["price"]["series_id"]) == ("shiller", "P")
    assert (eq["income"]["provider"], eq["income"]["series_id"]) == ("shiller", "D")
    assert eq["income"]["kind"] == "annual_rate"
    assert (eq["deflator"]["provider"], eq["deflator"]["series_id"]) == ("shiller", "CPI")


def test_build_aligns_month_start_dividends_to_month_end_prices():
    # SYNTHETIC. Price dated at month end, D and CPI at month start: same months.
    data = _equity_data()
    data["P"].index = data["P"].index + pd.offsets.MonthEnd(0)
    table, _ = rv.build_asset_class(
        _equity_spec(), _FixtureProvider(data), retrieval_date="2026-12-27", annual=False
    )
    assert table["nominal_index"].iloc[1] == pytest.approx(102.0, abs=1e-12)
    assert len(table) == 36
