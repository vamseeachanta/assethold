"""DCA contributions and dividend reinvestment in the projection paths (issue #13).

All inputs are SYNTHETIC. Zero-return histories make the expected values exact.
"""

import numpy as np
import pytest

from assethold.projection import (
    format_outlook_table,
    project_horizons,
    project_value,
    simulate_paths,
)

FLAT = np.zeros(50)  # zero daily return: growth comes only from the cash flows


def test_contributions_add_cash_at_each_interval():
    paths = simulate_paths(FLAT, horizon_days=10, n_paths=3, model="bootstrap", seed=1,
                           start_value=100.0, contribution=5.0, contribution_every_days=4)
    # Cash arrives at the end of steps 4 and 8.
    expected = [100, 100, 100, 100, 105, 105, 105, 105, 110, 110, 110]
    np.testing.assert_allclose(paths, np.tile(expected, (3, 1)))


def test_contributions_grow_with_the_path():
    r = np.full(20, 0.01)  # every bootstrap draw is +1 %
    paths = simulate_paths(r, horizon_days=4, n_paths=1, model="bootstrap", seed=0,
                           start_value=100.0, contribution=10.0, contribution_every_days=2)
    v = 100.0
    expected = [v]
    for step in range(1, 5):
        v = v * 1.01 + (10.0 if step % 2 == 0 else 0.0)
        expected.append(v)
    np.testing.assert_allclose(paths[0], expected)


def test_dividends_compound_at_each_payment():
    paths = simulate_paths(FLAT, horizon_days=252, n_paths=2, model="bootstrap", seed=3,
                           start_value=1000.0, dividend_yield=0.04, dividend_every_days=63,
                           return_basis='price_only')
    # Four quarterly payments of 4 % / 4 = 1 %, each reinvested.
    assert paths[0, 62] == pytest.approx(1000.0)
    assert paths[0, 63] == pytest.approx(1010.0)
    assert paths[0, -1] == pytest.approx(1000.0 * 1.01 ** 4)


def test_no_cash_flows_leave_paths_unchanged():
    r = np.random.default_rng(5).normal(0.0004, 0.01, 300)
    for model, kwargs in (("gbm", {}), ("bootstrap", {}), ("block_bootstrap", {"block_length": 20})):
        base = simulate_paths(r, 100, n_paths=20, model=model, seed=9, start_value=50.0, **kwargs)
        same = simulate_paths(r, 100, n_paths=20, model=model, seed=9, start_value=50.0,
                              contribution=0.0, dividend_yield=0.0, **kwargs)
        np.testing.assert_array_equal(base, same)


def test_project_value_reports_cash_contributed():
    res = project_value(FLAT, horizon_days=10, start_value=100.0, n_paths=5, model="bootstrap",
                        seed=2, contribution=5.0, contribution_every_days=4)
    assert res.terminal[50.0] == pytest.approx(110.0)
    assert res.meta["contribution"] == 5.0
    assert res.meta["contribution_every_days"] == 4
    assert res.meta["total_contributed"] == pytest.approx(10.0)
    assert res.meta["dividend_yield"] == 0.0


def test_project_horizons_passes_the_cash_flows():
    out = project_horizons(FLAT, start_value=100.0, horizons={"a": 8, "b": 12}, n_paths=4,
                           model="bootstrap", seed=4, contribution=1.0, contribution_every_days=4)
    assert out["a"].terminal[50.0] == pytest.approx(102.0)
    assert out["b"].terminal[50.0] == pytest.approx(103.0)


@pytest.mark.parametrize("kwargs, match", [
    ({"contribution": 5.0}, "contribution_every_days"),
    ({"contribution": -1.0, "contribution_every_days": 5}, "contribution"),
    ({"contribution": float("nan"), "contribution_every_days": 5}, "contribution"),
    ({"contribution": 5.0, "contribution_every_days": 0}, "contribution_every_days"),
    ({"dividend_yield": -0.01}, "dividend_yield"),
    ({"dividend_yield": 1.5}, "dividend_yield"),
    ({"dividend_yield": 0.02, "dividend_every_days": 0}, "dividend_every_days"),
])
def test_invalid_cash_flow_inputs_are_refused(kwargs, match):
    with pytest.raises(ValueError, match=match):
        simulate_paths(FLAT, 10, n_paths=1, model="bootstrap", seed=0, **kwargs)


def test_outlook_table_names_the_cash_flows():
    out = project_horizons(FLAT, start_value=100.0, horizons={"1-year": 252}, n_paths=4,
                           model="bootstrap", seed=4, contribution=50.0,
                           contribution_every_days=21, dividend_yield=0.03,
                           return_basis='price_only')
    # 3% / 4 = 0.75% per quarter on the price-only history.
    assert out['1-year'].meta['return_basis'] == 'price_only'
    text = format_outlook_table(out)
    assert ("Cash flows (values above include them): contribution $50 every 21 trading days; "
            "dividends 3 % a year reinvested every 63 trading days") in text


def test_outlook_table_without_cash_flows_has_no_cash_flow_line():
    out = project_horizons(FLAT, start_value=100.0, horizons={"1-year": 252}, n_paths=4,
                           model="bootstrap", seed=4)
    assert "Cash flows" not in format_outlook_table(out)


@pytest.mark.parametrize("basis", [{}, {"return_basis": "total_return"}])
def test_dividends_require_explicit_price_only_returns(basis):
    # 100 × 1.01 = 101 already includes income. Adding 0.01 / 252 again gives 101.004.
    with pytest.raises(ValueError, match="not available.*price_only"):
        project_value([0.01], 1, 100, model="bootstrap", dividend_every_days=1,
                      dividend_yield=0.01, **basis)


def test_incomplete_history_is_unavailable():
    # 100 × 1.01 × unknown does not establish the return distribution.
    with pytest.raises(ValueError, match="not available.*historical_returns"):
        simulate_paths([0.01, np.nan], 1, model="bootstrap")
