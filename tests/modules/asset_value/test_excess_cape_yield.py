"""Excess CAPE yield against Shiller's published column (issue #44).

Source: R. J. Shiller, ``ie_data.xls``, sheet ``Data``, column Q ("Excess CAPE
Yield", header rows 6-8), read 26 Dec 2026 from the download link on
shillerdata.com (file last saved 4 Sep 2024, SHA-256
59532175bd1b95cee294de96fe05856cfb109663e235b5c2e5a496b258ba00c3). Inputs per
row: column M (CAPE), column G (GS10, % per year) and column E (CPI) at the row
and 120 rows (10 years) earlier. Column Q equals 1/CAPE minus the real bond
yield GS10 less the trailing 10-year annualized CPI inflation, to 1e-15.
"""

from __future__ import annotations

import pytest

from assethold.modules.asset_value import anchors

# (date, sheet row, CAPE col M, GS10 col G in %, CPI col E, CPI col E 120 rows earlier, col Q)
SHILLER_ROWS = [
    ("1990.01", 1437, 17.048843606878272, 8.21, 127.4, 77.8, 0.027110461834883477),
    ("2000.01", 1557, 43.77257814693801, 6.66, 168.8, 127.4, -0.01521674216525139),
    ("2010.01", 1677, 20.527859801454422, 3.73, 216.687, 168.8, 0.03670267875025125),
    ("2020.01", 1797, 30.9852203002307, 1.76, 257.971, 216.687, 0.032265730188327416),
]


@pytest.mark.parametrize("date,row,cape,gs10_pct,cpi,cpi_prior,ecy", SHILLER_ROWS)
def test_excess_cape_yield_matches_shiller_column_q(date, row, cape, gs10_pct, cpi, cpi_prior, ecy):
    real_bond = anchors.trailing_real_bond_yield(
        nominal_yield=gs10_pct / 100.0, cpi=cpi, cpi_prior=cpi_prior, years=10.0
    )
    a = anchors.equity_cape(
        cape=cape,
        cape_long_run_mean=15.3,
        real_bond_yield=real_bond,
        dividend_yield=0.0,
        real_earnings_growth=0.0,
    )
    assert a.diagnostics["excess_earnings_yield"] == pytest.approx(ecy, abs=1e-12)


def test_trailing_real_bond_yield_is_a_difference_not_fisher():
    # 0.05 - ((1.03 ** 10) ** 0.1 - 1) = 0.02; Fisher would give 0.0194175.
    assert anchors.trailing_real_bond_yield(
        nominal_yield=0.05, cpi=1.03**10, cpi_prior=1.0, years=10.0
    ) == pytest.approx(0.02, abs=1e-12)


@pytest.mark.parametrize("kwargs", [
    {"nominal_yield": 0.05, "cpi": 0.0, "cpi_prior": 1.0, "years": 10.0},
    {"nominal_yield": 0.05, "cpi": 1.0, "cpi_prior": -1.0, "years": 10.0},
    {"nominal_yield": 0.05, "cpi": 1.0, "cpi_prior": 1.0, "years": 0.0},
    {"nominal_yield": float("nan"), "cpi": 1.0, "cpi_prior": 1.0, "years": 10.0},
])
def test_trailing_real_bond_yield_rejects_bad_inputs(kwargs):
    with pytest.raises(ValueError):
        anchors.trailing_real_bond_yield(**kwargs)
