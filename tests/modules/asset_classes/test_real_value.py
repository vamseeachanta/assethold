"""Tests for the asset-class real-value builder (issue #43).

All inputs are synthetic fixtures. No value here is a market observation.
"""

from __future__ import annotations

import json

import pandas as pd
import pytest

from assethold.modules.asset_classes import real_value as rv


def _annual(values, start=2000):
    idx = pd.to_datetime([f"{start + i}-12-31" for i in range(len(values))])
    return pd.Series(values, index=idx, dtype=float)


# --- CPI deflation -----------------------------------------------------------


def test_deflate_rebases_to_last_cpi_by_default():
    nominal = _annual([100.0, 110.0, 121.0])
    cpi = _annual([200.0, 210.0, 220.0])
    real = rv.deflate(nominal, cpi)
    # real_t = nominal_t * CPI_base / CPI_t, base = last date (220)
    assert real.iloc[0] == pytest.approx(100.0 * 220.0 / 200.0)
    assert real.iloc[1] == pytest.approx(110.0 * 220.0 / 210.0)
    assert real.iloc[2] == pytest.approx(121.0)


def test_deflate_with_named_base_date():
    nominal = _annual([100.0, 110.0])
    cpi = _annual([200.0, 250.0])
    real = rv.deflate(nominal, cpi, base_date="2000-12-31")
    assert real.iloc[0] == pytest.approx(100.0)
    assert real.iloc[1] == pytest.approx(110.0 * 200.0 / 250.0)


def test_deflate_refuses_missing_cpi_date():
    nominal = _annual([100.0, 110.0, 121.0])
    cpi = _annual([200.0, 210.0])  # no CPI for 2002
    with pytest.raises(ValueError, match="CPI"):
        rv.deflate(nominal, cpi)


def test_deflate_refuses_non_positive_cpi():
    with pytest.raises(ValueError, match="positive"):
        rv.deflate(_annual([1.0, 2.0]), _annual([100.0, 0.0]))


def test_to_annual_last_and_mean():
    idx = pd.to_datetime(["2000-06-30", "2000-12-31", "2001-06-30", "2001-12-31"])
    s = pd.Series([1.0, 3.0, 5.0, 7.0], index=idx)
    assert rv.to_annual(s, how="last").tolist() == [3.0, 7.0]
    assert rv.to_annual(s, how="mean").tolist() == [2.0, 6.0]
    assert rv.to_annual(s, how="sum").tolist() == [4.0, 12.0]
    with pytest.raises(ValueError):
        rv.to_annual(s, how="median")


# --- Index chaining ----------------------------------------------------------


def test_chain_price_only_index():
    price = _annual([50.0, 55.0, 49.5])
    idx = rv.chain_total_return_index(price, base=100.0)
    assert idx.tolist() == pytest.approx([100.0, 110.0, 99.0])


def test_chain_includes_income_paid_in_period():
    price = _annual([100.0, 100.0, 105.0])
    income = _annual([0.0, 5.0, 2.0])  # income paid during each year
    idx = rv.chain_total_return_index(price, income=income, base=100.0)
    # r_1 = (100 + 5)/100 - 1 = 5 %; r_2 = (105 + 2)/100 - 1 = 7 %
    assert idx.tolist() == pytest.approx([100.0, 105.0, 105.0 * 1.07])


def test_chain_from_returns():
    returns = _annual([0.10, -0.05], start=2001)
    idx = rv.chain_returns(returns, base=100.0, base_date="2000-12-31")
    assert idx.index[0] == pd.Timestamp("2000-12-31")
    assert idx.tolist() == pytest.approx([100.0, 110.0, 104.5])


def test_chain_refuses_gap_in_price():
    price = _annual([100.0, float("nan"), 120.0])
    with pytest.raises(ValueError, match="missing"):
        rv.chain_total_return_index(price)


def test_chain_refuses_return_at_or_below_minus_one():
    with pytest.raises(ValueError, match="-100"):
        rv.chain_returns(_annual([0.1, -1.0]), base_date="1999-12-31")


def test_real_total_return_index_combines_chain_and_deflation():
    price = _annual([100.0, 100.0])
    income = _annual([0.0, 10.0])
    cpi = _annual([100.0, 110.0])
    real = rv.real_total_return_index(price, cpi, income=income, base=100.0)
    # nominal TR index 100 -> 110; CPI rose 10 %, so real is flat after
    # rebasing to the first date of the index.
    assert real.tolist() == pytest.approx([100.0, 100.0])


# --- Sidecar schema ----------------------------------------------------------


def _sidecar(**overrides):
    d = {
        "asset_class": "synthetic_equity",
        "description": "SYNTHETIC fixture",
        "frequency": "annual",
        "units": "real total-return index, base 100 at 2000-12-31, CPI-U dollars of 2002",
        "method": "chain_total_return_index then deflate",
        "income_included": True,
        "income_note": "dividends paid in the year",
        "deflator": {"series_id": "CPIAUCNS", "source": "FRED"},
        "series": [
            {
                "role": "price",
                "series_id": "SYNTH",
                "source": "fixture",
                "url": "https://example.org/synthetic.csv",
                "retrieval_date": "2026-12-25",
                "licence": "synthetic",
            }
        ],
        "short_history": False,
    }
    d.update(overrides)
    return d


def test_sidecar_valid_passes():
    rv.validate_sidecar(_sidecar())


@pytest.mark.parametrize(
    "key", ["asset_class", "units", "method", "income_included", "series", "deflator"]
)
def test_sidecar_missing_key_fails(key):
    d = _sidecar()
    del d[key]
    with pytest.raises(ValueError, match=key):
        rv.validate_sidecar(d)


def test_sidecar_income_excluded_needs_note():
    with pytest.raises(ValueError, match="income_note"):
        rv.validate_sidecar(_sidecar(income_included=False, income_note=""))


def test_sidecar_series_entry_needs_url_and_date():
    bad = _sidecar()
    bad["series"][0]["retrieval_date"] = "25 Dec 2026"
    with pytest.raises(ValueError, match="retrieval_date"):
        rv.validate_sidecar(bad)
    bad = _sidecar()
    bad["series"][0]["url"] = "ftp://x"
    with pytest.raises(ValueError, match="url"):
        rv.validate_sidecar(bad)


def test_write_table_writes_csv_and_sidecar(tmp_path):
    table = pd.DataFrame(
        {"nominal_index": [100.0, 110.0], "real_index": [100.0, 104.0]},
        index=pd.to_datetime(["2000-12-31", "2001-12-31"]),
    )
    csv_path, json_path = rv.write_table(
        table, _sidecar(), tmp_path, "synthetic_equity"
    )
    back = pd.read_csv(csv_path)
    assert list(back.columns) == ["date", "nominal_index", "real_index"]
    assert back["date"].tolist() == ["2000-12-31", "2001-12-31"]
    meta = json.loads(json_path.read_text())
    assert meta["asset_class"] == "synthetic_equity"
    assert meta["rows"] == 2
    assert meta["first_date"] == "2000-12-31" and meta["last_date"] == "2001-12-31"


def test_write_table_refuses_invalid_sidecar(tmp_path):
    table = pd.DataFrame({"real_index": [1.0]}, index=pd.to_datetime(["2000-12-31"]))
    with pytest.raises(ValueError):
        rv.write_table(table, {"asset_class": "x"}, tmp_path, "x")
    assert list(tmp_path.iterdir()) == []


# --- Build from a provider ---------------------------------------------------


class _FixtureProvider:
    def __init__(self, data):
        self.data = data
        self.calls = []

    def get_series(self, series_id, start=None, end=None):
        self.calls.append(series_id)
        return self.data[series_id]


def test_build_asset_class_from_provider():
    provider = _FixtureProvider(
        {
            "PX": _annual([100.0, 120.0]),
            "CPI": _annual([100.0, 120.0]),
        }
    )
    spec = {
        "asset_class": "synthetic_equity",
        "price": {
            "series_id": "PX",
            "source": "fixture",
            "url": "https://example.org/px",
        },
        "income": None,
        "income_note": "price only; the source gives no income",
        "deflator": {
            "series_id": "CPI",
            "source": "fixture",
            "url": "https://example.org/cpi",
        },
        "units": "real price index, base 100",
        "licence": "synthetic",
    }
    table, sidecar = rv.build_asset_class(spec, provider, retrieval_date="2026-12-25")
    assert table["nominal_index"].tolist() == pytest.approx([100.0, 120.0])
    assert table["real_index"].tolist() == pytest.approx([100.0, 100.0])
    assert sidecar["income_included"] is False
    rv.validate_sidecar(sidecar)
    assert provider.calls == ["PX", "CPI"]


def test_committed_spec_builds_with_fixture_provider():
    from pathlib import Path

    import yaml

    root = Path(__file__).resolve().parents[3]
    spec = yaml.safe_load((root / "data/derived/asset_classes/spec.yml").read_text())
    for entry in spec["asset_classes"]:
        ids = [entry["price"]["series_id"], entry["deflator"]["series_id"]]
        if entry.get("income"):
            ids.append(entry["income"]["series_id"])
        data = {i: _annual([1.0, 2.0, 3.0]) for i in ids}
        kind = entry["price"].get("kind")
        if kind in ("yield", "par_bond_yield"):
            # A bill index starts at the first month end (December 2000, not a
            # complete year); a bond index at the first year end.
            first = "2000-12-01" if kind == "yield" else "2001-12-03"
            data[entry["price"]["series_id"]] = _daily(first, "2004-01-30", 5.0)
            data[entry["deflator"]["series_id"]] = pd.Series(
                1.0, index=pd.date_range("2000-01-31", periods=48, freq="ME")
            )
        if (entry.get("income") or {}).get("kind") == "annual_rate":
            # A dividend at an annual rate needs monthly inputs.
            monthly = pd.date_range("2000-01-01", periods=36, freq="MS")
            data = {i: pd.Series(1.0, index=monthly) for i in ids}
        provider = _FixtureProvider(data)
        table, sidecar = rv.build_asset_class(
            entry, provider, retrieval_date="2026-12-25"
        )
        assert len(table) == 3
        rv.validate_sidecar(sidecar)


# --- Route each spec series to its publisher's provider (issue #43) ----------


def test_routed_provider_sends_each_series_to_its_provider():
    bls = _FixtureProvider({"CUUR0000SA0": _annual([1.0, 2.0])})
    fhfa = _FixtureProvider({"USA": _annual([3.0, 4.0])})
    spec = {
        "price": {"series_id": "USA", "provider": "fhfa"},
        "income": None,
        "deflator": {"series_id": "CUUR0000SA0", "provider": "bls"},
    }
    routed = rv.SpecRoutedProvider(spec, {"bls": bls, "fhfa": fhfa})
    assert routed.get_series("USA").tolist() == [3.0, 4.0]
    assert routed.get_series("CUUR0000SA0").tolist() == [1.0, 2.0]
    assert fhfa.calls == ["USA"] and bls.calls == ["CUUR0000SA0"]
    with pytest.raises(KeyError):
        routed.get_series("OTHER")


def test_routed_provider_refuses_unknown_provider_name():
    spec = {"price": {"series_id": "X", "provider": "fred"}, "deflator": {"series_id": "C", "provider": "bls"}}
    with pytest.raises(ValueError, match="fred"):
        rv.SpecRoutedProvider(spec, {"bls": _FixtureProvider({})})


def test_committed_tables_match_their_sidecars_and_publishers():
    """Every committed table agrees with its sidecar and none is built from FRED."""
    import json
    from pathlib import Path

    import yaml

    root = Path(__file__).resolve().parents[3]
    d = root / "data/derived/asset_classes"
    spec = yaml.safe_load((d / "spec.yml").read_text())
    for entry in spec["asset_classes"]:
        name = entry["asset_class"]
        if not (d / f"{name}.csv").exists():
            continue  # not committed until the rebuild has run (see spec retrieval_note)
        table = pd.read_csv(d / f"{name}.csv", index_col="date")
        meta = json.loads((d / f"{name}.json").read_text())
        rv.validate_sidecar(meta)
        assert meta["rows"] == len(table)
        assert meta["first_date"] == table.index[0] and meta["last_date"] == table.index[-1]
        assert table.iloc[0]["nominal_index"] == pytest.approx(100.0)
        assert table.iloc[0]["real_index"] == pytest.approx(100.0)
        for s in meta["series"]:
            assert "fred.stlouisfed.org" not in s["url"], "FRED output is not redistributable"


# --- Short-term cash from a quoted bill yield (issue #43) ---------------------


def _daily(start, end, value):
    idx = pd.bdate_range(start, end)
    return pd.Series(value, index=idx, dtype=float)


def test_bill_index_from_constant_yield_compounds_monthly():
    idx = rv.bill_index_from_yields(_daily("2000-01-03", "2001-12-31", 6.0))
    assert idx.index[0] == pd.Timestamp("2000-01-31")
    assert idx.iloc[0] == pytest.approx(100.0)
    # 22 monthly returns of 6 %/12 from February to November 2001; December,
    # the last month of yields, is not known to have ended and has no point.
    assert idx.index[-1] == pd.Timestamp("2001-11-30")
    assert idx.iloc[-1] == pytest.approx(100.0 * 1.005**22, rel=1e-12)
    assert len(idx) == 23


def test_bill_index_drops_month_in_progress():
    # Yields up to 22 Dec 2026: December has not ended, so the index stops at
    # the end of November.
    idx = rv.bill_index_from_yields(_daily("2026-10-01", "2026-12-22", 4.0))
    assert list(idx.index) == [pd.Timestamp("2026-10-31"), pd.Timestamp("2026-11-30")]


def test_bill_return_uses_last_yield_of_previous_month():
    y = pd.Series(
        [12.0, float("nan"), 24.0, 0.0],
        index=pd.to_datetime(["2001-01-10", "2001-01-31", "2001-01-30", "2001-02-27"]),
    )
    y["2001-03-01"] = 3.0
    idx = rv.bill_index_from_yields(y)
    # January's last valid yield is 24 % (30 Jan; the 31 Jan value is missing),
    # so February earns 2 %.
    assert idx.tolist() == pytest.approx([100.0, 102.0])
    assert list(idx.index) == [pd.Timestamp("2001-01-31"), pd.Timestamp("2001-02-28")]


def test_bill_index_refuses_month_without_yield():
    y = pd.Series([5.0, 5.0], index=pd.to_datetime(["2001-01-31", "2001-03-30"]))
    with pytest.raises(ValueError, match="2001-02"):
        rv.bill_index_from_yields(y)


def _bill_spec(**extra):
    spec = {
        "asset_class": "synthetic_cash",
        "price": {
            "series_id": "BILL",
            "kind": "yield",
            "source": "fixture",
            "url": "https://example.org/bill",
        },
        "income": None,
        "deflator": {
            "series_id": "CPI",
            "source": "fixture",
            "url": "https://example.org/cpi",
        },
        "units": "real total-return index, base 100",
        "licence": "synthetic",
    }
    spec.update(extra)
    return spec


def test_build_asset_class_from_bill_yield():
    provider = _FixtureProvider(
        {
            "BILL": _daily("1999-12-01", "2002-03-29", 12.0),
            "CPI": pd.Series(
                [100.0] * 12 + [110.0] * 12 + [121.0] * 12 + [130.0] * 3,
                index=pd.date_range("1999-01-31", periods=39, freq="ME"),
            ),
        }
    )
    table, sidecar = rv.build_asset_class(_bill_spec(), provider, retrieval_date="2026-12-26")
    # Complete years 2000 and 2001; 1999 has one month and 2002 three.
    assert [d.year for d in table.index] == [2000, 2001]
    assert table["nominal_index"].tolist() == pytest.approx([100.0, 100.0 * 1.01**12])
    assert table["real_index"].tolist() == pytest.approx([100.0, 100.0 * 1.01**12 / 1.1])
    assert sidecar["income_included"] is True
    assert "yield" in sidecar["method"]
    rv.validate_sidecar(sidecar)


def test_build_asset_class_refuses_income_with_bill_yield():
    spec = _bill_spec(income={"series_id": "INC", "source": "f", "url": "https://example.org/i"})
    provider = _FixtureProvider({"BILL": _daily("2000-01-03", "2000-03-31", 5.0)})
    with pytest.raises(ValueError, match="income"):
        rv.build_asset_class(spec, provider, retrieval_date="2026-12-26")


def test_build_asset_class_refuses_unknown_price_kind():
    spec = _bill_spec()
    spec["price"]["kind"] = "spread"
    with pytest.raises(ValueError, match="kind"):
        rv.build_asset_class(spec, _FixtureProvider({}), retrieval_date="2026-12-26")


def test_committed_spec_lists_h15_three_month_bill():
    from pathlib import Path

    import yaml

    root = Path(__file__).resolve().parents[3]
    spec = yaml.safe_load((root / "data/derived/asset_classes/spec.yml").read_text())
    cash = {e["asset_class"]: e for e in spec["asset_classes"]}["us_cash_tbills"]
    assert cash["price"]["provider"] == "fedh15"
    assert cash["price"]["series_id"] == "RIFLGFCM03_N.B"
    assert cash["price"]["kind"] == "yield"
    assert cash["price"]["url"].startswith("https://www.federalreserve.gov/datadownload/")


def test_build_asset_class_monthly_bill_with_first_of_month_cpi():
    # A monthly CPI dated on the 1st (as BlsSeriesProvider dates it) against a
    # bill index dated at month end: each month pairs with that month's CPI.
    provider = _FixtureProvider(
        {
            "BILL": _daily("1999-12-01", "2000-04-28", 12.0),
            "CPI": pd.Series(
                [100.0, 100.0, 101.0, 102.0],
                index=pd.date_range("1999-12-01", periods=4, freq="MS"),
            ),
        }
    )
    table, sidecar = rv.build_asset_class(
        _bill_spec(), provider, retrieval_date="2026-12-26", annual=False
    )
    assert [d.date().isoformat() for d in table.index] == [
        "1999-12-31", "2000-01-31", "2000-02-29", "2000-03-31",
    ]
    nominal = [100.0 * 1.01**k for k in range(4)]
    assert table["nominal_index"].tolist() == pytest.approx(nominal)
    assert table["real_index"].tolist() == pytest.approx(
        [n * 100.0 / c for n, c in zip(nominal, [100.0, 100.0, 101.0, 102.0])]
    )
    assert sidecar["frequency"] == "monthly"
    rv.validate_sidecar(sidecar)


def test_build_asset_class_monthly_stops_at_last_cpi_month():
    # CPI is published after the month; the table ends at the last month that
    # has both a bill level and a CPI value.
    provider = _FixtureProvider(
        {
            "BILL": _daily("1999-12-01", "2000-04-28", 12.0),
            "CPI": pd.Series(
                [100.0, 100.0, 101.0],
                index=pd.date_range("1999-12-01", periods=3, freq="MS"),
            ),
        }
    )
    table, _ = rv.build_asset_class(
        _bill_spec(), provider, retrieval_date="2026-12-26", annual=False
    )
    assert table.index[-1] == pd.Timestamp("2000-02-29")


def test_build_asset_class_monthly_refuses_two_cpi_values_in_a_month():
    provider = _FixtureProvider(
        {
            "BILL": _daily("1999-12-01", "2000-03-31", 12.0),
            "CPI": pd.Series(
                [100.0, 100.0, 100.5, 101.0],
                index=pd.to_datetime(
                    ["1999-12-01", "2000-01-01", "2000-01-15", "2000-02-01"]
                ),
            ),
        }
    )
    with pytest.raises(ValueError, match="one value per month"):
        rv.build_asset_class(
            _bill_spec(), provider, retrieval_date="2026-12-26", annual=False
        )


def test_build_asset_class_monthly_refuses_missing_price_month():
    # A gap in a monthly level price is an error, as in the annual build,
    # never a silent chain across the month (which would also drop its income).
    idx = pd.date_range("2000-01-01", periods=3, freq="MS")
    provider = _FixtureProvider(
        {
            "PX": pd.Series([100.0, float("nan"), 100.0], index=idx),
            "INC": pd.Series([1.0, 1.0, 1.0], index=idx),
            "CPI": pd.Series([100.0, 100.0, 100.0], index=idx),
        }
    )
    spec = {
        "asset_class": "synthetic_equity",
        "price": {"series_id": "PX", "source": "fixture", "url": "https://example.org/px"},
        "income": {"series_id": "INC", "source": "fixture", "url": "https://example.org/inc"},
        "deflator": {"series_id": "CPI", "source": "fixture", "url": "https://example.org/cpi"},
        "units": "real total-return index, base 100",
        "licence": "synthetic",
    }
    with pytest.raises(ValueError, match="price has missing values"):
        rv.build_asset_class(spec, provider, retrieval_date="2026-12-26", annual=False)


# --- Long government bonds from a constant-maturity yield (issue #43) --------
# Method and check values: A. Damodaran, "Historical Returns on Stocks, Bonds
# and Bills" (histretSP.xls, January 2026 update), sheet "T. Bond yield &
# return", columns "T.Bond rate" and "Return on bond", and the sheet
# "Explanations and FAQ", row "US T.Bond". Year-end 10-year yields in
# percent: 1927 3.17, 1928 3.45; 2021 1.51, 2022 3.88; 2023 3.88, 2024 4.58,
# 2025 4.18.


@pytest.mark.parametrize(
    "prev, new, printed",
    [
        (3.17, 3.45, 0.008354708589799302),  # 1928
        (1.51, 3.88, -0.1782817153825067),  # 2022
        (3.88, 3.88, 0.0388),  # 2023: unchanged yield earns the coupon
        (3.88, 4.58, -0.016371801436629807),  # 2024
        (4.58, 4.18, 0.07795480870767396),  # 2025
    ],
)
def test_par_bond_return_matches_damodaran_rows(prev, new, printed):
    assert rv.par_bond_return(prev, new) == pytest.approx(printed, abs=1e-12)


def test_par_bond_return_by_hand_two_year_bond():
    # A 2-year 10 % annual-coupon bond at par, repriced at 20 %:
    # P = 10/1.2 + 110/1.44 = 84.722...; return = 0.10 + (84.722 - 100)/100.
    assert rv.par_bond_return(10.0, 20.0, maturity_years=2) == pytest.approx(
        0.10 + (10 / 1.2 + 110 / 1.44 - 100) / 100, abs=1e-15
    )


def test_par_bond_return_refuses_bad_maturity():
    with pytest.raises(ValueError, match="maturity"):
        rv.par_bond_return(4.0, 4.0, maturity_years=0)


def test_bond_index_from_year_end_yields():
    y = pd.Series(
        [3.0, 3.88, 9.9, 3.88, 4.58, 4.18, 4.0],
        index=pd.to_datetime(
            [
                "2022-06-30",
                "2022-12-30",
                "2023-06-30",
                "2023-12-29",
                "2024-12-31",
                "2025-12-31",
                "2026-03-31",
            ]
        ),
    )
    idx = rv.bond_index_from_yields(y)
    # The last quote of each year sets its year-end yield; 2026 is in progress
    # and gets no point.
    assert list(idx.index) == pd.to_datetime(
        ["2022-12-31", "2023-12-31", "2024-12-31", "2025-12-31"]
    ).tolist()
    expected = 100.0 * (1 + 0.0388) * (1 - 0.016371801436629807)
    expected *= 1 + 0.07795480870767396
    assert idx.iloc[-1] == pytest.approx(expected, rel=1e-12)
    assert idx.iloc[0] == pytest.approx(100.0)


def test_bond_index_refuses_year_without_yield():
    y = pd.Series([4.0, 4.0, 4.0], index=pd.to_datetime(["2000-12-29", "2002-12-31", "2003-01-02"]))
    with pytest.raises(ValueError, match="2001"):
        rv.bond_index_from_yields(y)


def _bond_spec():
    spec = _bill_spec(asset_class="synthetic_bond")
    spec["price"]["kind"] = "par_bond_yield"
    return spec


def test_build_asset_class_from_bond_yield():
    provider = _FixtureProvider(
        {
            "BILL": _daily("1999-01-04", "2002-03-29", 5.0),
            "CPI": pd.Series(
                [100.0] * 12 + [110.0] * 12 + [121.0] * 12 + [130.0] * 12,
                index=pd.date_range("1999-01-31", periods=48, freq="ME"),
            ),
        }
    )
    table, sidecar = rv.build_asset_class(_bond_spec(), provider, retrieval_date="2026-12-27")
    # Year-end points 1999, 2000, 2001; 2002 is in progress. A constant 5 %
    # yield earns the 5 % coupon each year.
    assert [d.year for d in table.index] == [1999, 2000, 2001]
    assert table["nominal_index"].tolist() == pytest.approx([100.0, 105.0, 110.25])
    assert table["real_index"].tolist() == pytest.approx([100.0, 105.0 / 1.1, 110.25 / 1.21])
    assert sidecar["income_included"] is True
    assert "Damodaran" in sidecar["method"]
    rv.validate_sidecar(sidecar)


def test_build_asset_class_refuses_monthly_bond_yield():
    with pytest.raises(ValueError, match="annual"):
        rv.build_asset_class(
            _bond_spec(), _FixtureProvider({}), retrieval_date="2026-12-27", annual=False
        )


def test_committed_spec_lists_h15_ten_year_bond():
    from pathlib import Path

    import yaml

    root = Path(__file__).resolve().parents[3]
    spec = yaml.safe_load((root / "data/derived/asset_classes/spec.yml").read_text())
    bond = {e["asset_class"]: e for e in spec["asset_classes"]}["us_long_government_bonds"]
    assert bond["price"]["provider"] == "fedh15"
    assert bond["price"]["series_id"] == "RIFLGFCY10_N.B"
    assert bond["price"]["kind"] == "par_bond_yield"
    assert bond["income"] is None


def test_build_asset_class_starts_at_first_year_every_input_has():
    # The bond index starts in 1999 but CPI only in 2000 (as the rebuild's
    # CPI fetch can start after a long yield history): the table starts in
    # 2000, rebased to 100 there, instead of failing on a missing CPI year.
    provider = _FixtureProvider(
        {
            "BILL": _daily("1999-01-04", "2003-03-31", 5.0),
            "CPI": pd.Series(
                [110.0] * 12 + [121.0] * 12 + [133.1] * 12,
                index=pd.date_range("2000-01-31", periods=36, freq="ME"),
            ),
        }
    )
    table, sidecar = rv.build_asset_class(_bond_spec(), provider, retrieval_date="2026-12-27")
    assert [d.year for d in table.index] == [2000, 2001, 2002]
    assert table["nominal_index"].tolist() == pytest.approx([100.0, 105.0, 110.25])
    assert table["real_index"].tolist() == pytest.approx([100.0, 105.0 / 1.1, 110.25 / 1.21])
    assert "first year every input" in sidecar["method"]
