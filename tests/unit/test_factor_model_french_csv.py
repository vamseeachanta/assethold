"""Loader for Kenneth R. French Data Library factor CSV files (issue #6).

SYNTHETIC: every number below is made up. Only the layout (text preamble,
a header row starting with a comma, ``yyyymm`` / ``yyyy`` / ``yyyymmdd`` date
keys, percent values, a blank line between tables, a copyright footer, CRLF
line ends) follows the library's files as downloaded on 2026-12-26
(``F-F_Research_Data_Factors_CSV.zip``, ``F-F_Research_Data_5_Factors_2x3_CSV.zip``,
``F-F_Research_Data_Factors_daily_CSV.zip``).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from assethold.factor_model import FF3_FACTORS, fit_fama_french, read_french_factors

FF3_MONTHLY = (
    "This file was created using a SYNTHETIC database.\r\n"
    "The annual TBill return is compounded from the monthly T-bill rates.\r\n"
    "\r\n"
    ",Mkt-RF,SMB,HML,RF\r\n"
    "202001,   1.00,  -0.50,   0.25,   0.10\r\n"
    "202002,  -2.00,   0.40,  -0.30,   0.12\r\n"
    "202003,   3.50,   0.10,   0.05,   0.08\r\n"
    "\r\n"
    " Annual Factors: January-December \r\n"
    ",Mkt-RF,SMB,HML,RF\r\n"
    "  2019,  12.00,  -3.00,   4.00,   2.00\r\n"
    "  2020,  -6.50,   1.50,  -2.25,   0.50\r\n"
    "\r\n"
    "Copyright SYNTHETIC\r\n"
)

FF5_MONTHLY = (
    "SYNTHETIC preamble\n"
    "\n"
    ",Mkt-RF,SMB,HML,RMW,CMA,RF\n"
    "202011,   -0.39,   -0.48,   -0.84,    0.64,   -1.15,    0.27\n"
    "202012,    5.08,   -0.80,    1.72,    0.40,   -0.38,    0.25\n"
)

FF3_DAILY = (
    "SYNTHETIC daily preamble\n"
    "\n"
    ",Mkt-RF,SMB,HML,RF\n"
    "20200102,    0.09,   -0.23,   -0.28,    0.01\n"
    "20200103,    0.45,   -0.34,   -0.03,    0.01\n"
    "\n"
    "Copyright SYNTHETIC\n"
)


def test_monthly_table_is_decimal_with_month_index():
    df = read_french_factors(FF3_MONTHLY)
    assert list(df.columns) == ["Mkt-RF", "SMB", "HML", "RF"]
    assert isinstance(df.index, pd.PeriodIndex)
    assert df.index.freqstr == "M"
    assert list(df.index.astype(str)) == ["2020-01", "2020-02", "2020-03"]
    assert df.loc[pd.Period("2020-02", "M"), "Mkt-RF"] == pytest.approx(-0.02)
    assert df.loc[pd.Period("2020-03", "M"), "RF"] == pytest.approx(0.0008)


def test_annual_table_is_a_separate_section():
    df = read_french_factors(FF3_MONTHLY, table="annual")
    assert isinstance(df.index, pd.PeriodIndex)
    assert list(df.index.astype(str)) == ["2019", "2020"]
    assert df.loc[pd.Period("2020", "Y"), "HML"] == pytest.approx(-0.0225)


def test_annual_request_without_annual_section_raises():
    with pytest.raises(ValueError, match="annual"):
        read_french_factors(FF3_DAILY, table="annual")


def test_unknown_table_raises():
    with pytest.raises(ValueError, match="table"):
        read_french_factors(FF3_MONTHLY, table="weekly")


def test_daily_table_has_date_index():
    df = read_french_factors(FF3_DAILY)
    assert isinstance(df.index, pd.DatetimeIndex)
    assert list(df.index) == [pd.Timestamp("2020-01-02"), pd.Timestamp("2020-01-03")]
    assert df.iloc[1]["Mkt-RF"] == pytest.approx(0.0045)


def test_five_factor_columns():
    df = read_french_factors(FF5_MONTHLY)
    assert list(df.columns) == ["Mkt-RF", "SMB", "HML", "RMW", "CMA", "RF"]
    assert df.iloc[0]["CMA"] == pytest.approx(-0.0115)


def test_reads_a_file_path(tmp_path):
    path = tmp_path / "F-F_Research_Data_Factors.csv"
    path.write_bytes(FF3_MONTHLY.encode("ascii"))
    df = read_french_factors(path)
    assert len(df) == 3


def test_malformed_value_raises_with_line_number():
    bad = FF5_MONTHLY.replace("0.40,", "n/a,")
    with pytest.raises(ValueError, match="line 5"):
        read_french_factors(bad)


def test_no_header_row_raises():
    with pytest.raises(ValueError, match="header"):
        read_french_factors("just text\nno table here\n")


def test_loaded_factors_feed_the_regression():
    rng = np.random.default_rng(6)
    rows = "".join(
        f"2020{m:02d}, {a:7.2f}, {b:7.2f}, {c:7.2f},   0.10\n"
        for m, (a, b, c) in enumerate(rng.normal(0.0, 3.0, size=(12, 3)).round(2), start=1)
    )
    df = read_french_factors("SYNTHETIC\n\n,Mkt-RF,SMB,HML,RF\n" + rows)
    beta = np.array([1.2, 0.3, -0.4])
    excess = df[list(FF3_FACTORS)].to_numpy() @ beta + 0.001
    result = fit_fama_french(excess, df, model="3")
    assert result.alpha == pytest.approx(0.001, abs=1e-9)
    assert result.betas["Mkt-RF"] == pytest.approx(1.2, abs=1e-9)
