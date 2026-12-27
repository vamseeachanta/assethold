"""Unit tests for the public-data parsers and providers (issue #14, coverage).

Every reply below is SYNTHETIC text in the layout each parser documents; no
network access. Fetchers and posters are injected, so the tests also check the
URL or payload each provider sends.

Comparators are the values written into the synthetic replies.
"""

import json
import math

import pandas as pd
import pytest

from assethold.modules.public_data import providers as p


# --- FRED -------------------------------------------------------------------


def test_fred_csv_current_layout_missing_dot_is_nan_and_sorted():
    text = "observation_date,DGS10\n2024-01-03,4.00\n2024-01-02,.\n2024-01-04,4.10\n"
    s = p.parse_fred_csv(text, "DGS10")
    assert list(s.index) == list(pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"]))
    assert math.isnan(s.iloc[0])
    assert s.iloc[1:].tolist() == [4.00, 4.10]
    assert s.name == "DGS10" and s.index.name == "date"


def test_fred_csv_older_date_column():
    s = p.parse_fred_csv("DATE,CPIAUCSL\n2020-01-01,258.0\n", "CPIAUCSL")
    assert s.tolist() == [258.0]


def test_fred_csv_without_the_series_column_is_refused():
    with pytest.raises(ValueError, match="no date column or no DGS10"):
        p.parse_fred_csv("observation_date,OTHER\n2024-01-02,1\n", "DGS10")


def test_fred_provider_fetches_the_series_url_and_slices():
    seen = []

    def fetch(url):
        seen.append(url)
        return "observation_date,DGS10\n2024-01-02,4.0\n2024-01-03,4.1\n2024-01-04,4.2\n"

    s = p.FredSeriesProvider(fetch_text=fetch).get_series("DGS10", "2024-01-03", "2024-01-03")
    assert seen == [p.FRED_CSV_URL.format(series_id="DGS10")]
    assert s.tolist() == [4.1]


def test_fred_provider_refuses_a_bad_series_id():
    with pytest.raises(ValueError, match="invalid FRED series id"):
        p.FredSeriesProvider(fetch_text=lambda url: "").get_series("DGS10&x=1")


# --- Stooq ------------------------------------------------------------------


STOOQ = (
    "Date,Open,High,Low,Close,Volume\n"
    "2024-01-03,11,12,10,11.5,200\n"
    "2024-01-02,10,11,9,10.5,100\n"
)


def test_stooq_csv_sorted_by_date():
    df = p.parse_stooq_csv(STOOQ)
    assert list(df.columns) == p.OHLCV_COLUMNS
    assert df["Close"].tolist() == [10.5, 11.5]


def test_stooq_no_data_and_missing_columns_are_refused():
    with pytest.raises(ValueError, match="no data"):
        p.parse_stooq_csv("No data")
    with pytest.raises(ValueError, match="lacks columns"):
        p.parse_stooq_csv("Date,Close\n2024-01-02,1\n")


def test_stooq_provider_lowercases_the_symbol_and_slices():
    seen = []

    def fetch(url):
        seen.append(url)
        return STOOQ

    df = p.StooqPriceProvider(fetch_text=fetch).get_daily_prices("SPY.US", start="2024-01-03")
    assert seen == [p.STOOQ_CSV_URL.format(symbol="spy.us")]
    assert df["Close"].tolist() == [11.5]
    assert list(df.index) == [0]
    with pytest.raises(ValueError, match="invalid Stooq symbol"):
        p.StooqPriceProvider(fetch_text=fetch).get_daily_prices("spy us")


# --- Fed Data Download Program (H.15) ---------------------------------------


def _ddp(multiplier="1"):
    return "\n".join([
        '"Series Description","10-year"',
        '"Unit:","Percent:_Per_Year"',
        f'"Multiplier:","{multiplier}"',
        '"Currency:","NA"',
        '"Unique Identifier:","H15/H15/RIFLGFCY10_N.B"',
        '"Time Period","RIFLGFCY10_N.B"',
        "2024-01-03,3.91",
        "2024-01-02,ND",
        "2024-01-04,3.99",
    ])


def test_fed_ddp_csv_nd_is_nan_and_sorted():
    s = p.parse_fed_ddp_csv(_ddp(), "RIFLGFCY10_N.B")
    assert math.isnan(s.iloc[0])
    assert s.iloc[1:].tolist() == [3.91, 3.99]


def test_fed_ddp_csv_refuses_a_multiplier_other_than_one():
    with pytest.raises(ValueError, match="multiplier"):
        p.parse_fed_ddp_csv(_ddp("1000"), "RIFLGFCY10_N.B")


def test_fed_ddp_csv_refuses_missing_header_or_column():
    with pytest.raises(ValueError, match="Time Period"):
        p.parse_fed_ddp_csv("a,b\n1,2\n", "X.B")
    with pytest.raises(ValueError, match="no RIFLGFCY30_N.B column"):
        p.parse_fed_ddp_csv(_ddp(), "RIFLGFCY30_N.B")


def test_fed_h15_provider_builds_the_package_url():
    seen = []

    def fetch(url):
        seen.append(url)
        return _ddp()

    prov = p.FedH15SeriesProvider(fetch_text=fetch)
    s = prov.get_series("RIFLGFCY10_N.B", end="2024-01-03")
    assert seen == [p.FED_DDP_CSV_URL.format(
        release="H15", package=p.H15_PACKAGES["treasury_constant_maturities"])]
    assert len(s) == 2
    with pytest.raises(ValueError, match="invalid H.15 series id"):
        prov.get_series("DGS10")
    with pytest.raises(ValueError, match="unknown H.15 package"):
        p.FedH15SeriesProvider(fetch_text=fetch, package="nope")


# --- BLS ----------------------------------------------------------------------


def _bls(series_id, rows, status="REQUEST_SUCCEEDED"):
    data = [{"year": str(y), "period": per, "value": v} for y, per, v in rows]
    return json.dumps({"status": status, "message": ["synthetic"],
                       "Results": {"series": [{"seriesID": series_id, "data": data}]}})


def test_bls_json_keeps_monthly_periods_and_dash_is_nan():
    text = _bls("CUUR0000SA0", [(2020, "M02", "259.0"), (2020, "M13", "258.8"),
                                (2020, "M01", "-")])
    s = p.parse_bls_json(text, "CUUR0000SA0")
    assert list(s.index) == list(pd.to_datetime(["2020-01-01", "2020-02-01"]))
    assert math.isnan(s.iloc[0]) and s.iloc[1] == 259.0


def test_bls_json_refusals():
    with pytest.raises(ValueError, match="not JSON"):
        p.parse_bls_json("<html>", "X")
    with pytest.raises(ValueError, match="BLS request failed"):
        p.parse_bls_json(_bls("X", [], status="REQUEST_NOT_PROCESSED"), "X")
    with pytest.raises(ValueError, match="no series Y"):
        p.parse_bls_json(_bls("X", []), "Y")


def test_bls_provider_asks_in_ten_year_windows_and_drops_duplicates():
    payloads = []

    def post(url, payload):
        assert url == p.BLS_API_V1_URL
        payloads.append(payload)
        y0 = int(payload["startyear"])
        # Each window repeats the January of its first year once more.
        return _bls("CUUR0000SA0", [(y0, "M01", str(float(y0))), (y0, "M01", "0")])

    prov = p.BlsSeriesProvider(post_json=post, first_year=2000, last_year=2021)
    s = prov.get_series("CUUR0000SA0")
    assert [(q["startyear"], q["endyear"]) for q in payloads] == [
        ("2000", "2009"), ("2010", "2019"), ("2020", "2021")]
    assert s.tolist() == [2000.0, 2010.0, 2020.0]
    assert s.name == "CUUR0000SA0"


def test_bls_provider_clips_years_to_start_and_end():
    payloads = []

    def post(url, payload):
        payloads.append(payload)
        return _bls("CUUR0000SA0", [(2015, "M06", "1.0")])

    prov = p.BlsSeriesProvider(post_json=post, first_year=2000, last_year=2021)
    s = prov.get_series("CUUR0000SA0", start="2015-01-01", end="2016-12-31")
    assert [(q["startyear"], q["endyear"]) for q in payloads] == [("2015", "2016")]
    assert s.tolist() == [1.0]
    with pytest.raises(ValueError, match="invalid BLS series id"):
        prov.get_series("cuur0000sa0")


# --- FHFA ---------------------------------------------------------------------


FHFA = "USA,1980,2,101.5\nUSA,1980,1,100.0\nDV_ENC,1980,1,99.0\n"


def test_fhfa_csv_dates_each_quarter_at_its_first_day():
    s = p.parse_fhfa_hpi_csv(FHFA, "USA")
    assert list(s.index) == list(pd.to_datetime(["1980-01-01", "1980-04-01"]))
    assert s.tolist() == [100.0, 101.5]
    with pytest.raises(ValueError, match="no place XYZ"):
        p.parse_fhfa_hpi_csv(FHFA, "XYZ")


def test_fhfa_provider_fetches_the_census_file():
    seen = []

    def fetch(url):
        seen.append(url)
        return FHFA

    s = p.FhfaHpiSeriesProvider(fetch_text=fetch).get_series("DV_ENC")
    assert seen == [p.FHFA_HPI_AT_US_CENSUS_URL]
    assert s.tolist() == [99.0]
    with pytest.raises(ValueError, match="invalid FHFA place code"):
        p.FhfaHpiSeriesProvider(fetch_text=fetch).get_series("usa")


# --- Fixture providers --------------------------------------------------------


def test_fixture_series_provider_sorts_slices_and_refuses_unknown():
    idx = pd.to_datetime(["2024-01-03", "2024-01-01", "2024-01-02"])
    prov = p.FixtureSeriesProvider({"S": pd.Series([3.0, 1.0, 2.0], index=idx)})
    assert prov.get_series("S", start="2024-01-02").tolist() == [2.0, 3.0]
    assert isinstance(prov, p.SeriesProvider)
    with pytest.raises(KeyError):
        prov.get_series("T")


def test_fixture_price_provider_is_case_insensitive():
    prov = p.FixturePriceProvider({"spy": p.parse_stooq_csv(STOOQ)})
    assert prov.get_daily_prices("SPY", end="2024-01-02")["Close"].tolist() == [10.5]
    assert isinstance(prov, p.PriceProvider)
    with pytest.raises(KeyError):
        prov.get_daily_prices("QQQ")
