"""factor_model workflow: Fama-French regression from offline CSVs (issue #6).

All data here are SYNTHETIC: factor and return series built from stated
coefficients, so the fitted coefficients are known in advance.
"""

import json

import numpy as np
import pandas as pd
import pytest

from assethold.engine import _dispatch
from assethold.factor_model import fit_fama_french
from assethold.modules.factor_model.factor_model import FactorModelWorkflow

N = 24
DATES = pd.period_range("2020-01", periods=N, freq="M").strftime("%Y-%m")


def _factors():
    rng = np.random.default_rng(7)
    return pd.DataFrame(
        {
            "date": DATES,
            "Mkt-RF": rng.normal(0.006, 0.04, N).round(6),
            "SMB": rng.normal(0.001, 0.02, N).round(6),
            "HML": rng.normal(0.0, 0.02, N).round(6),
            "RF": np.full(N, 0.002),
        }
    )


def _returns(factors, noise=0.0):
    rng = np.random.default_rng(11)
    excess = 0.001 + 1.1 * factors["Mkt-RF"] + 0.4 * factors["SMB"] - 0.3 * factors["HML"]
    return pd.DataFrame(
        {
            "date": factors["date"],
            # Exact construction: alpha 0.001, betas 1.1 / 0.4 / -0.3.
            "EXACT": excess + factors["RF"],
            "NOISY": excess + factors["RF"] + rng.normal(0.0, 0.01, N),
        }
    )


def _cfg(tmp_path, **overrides):
    factors = _factors()
    factors.to_csv(tmp_path / "factors.csv", index=False)
    _returns(factors).to_csv(tmp_path / "returns.csv", index=False)
    settings = {
        "factors_csv": str(tmp_path / "factors.csv"),
        "returns_csv": str(tmp_path / "returns.csv"),
        "model": "3",
        "returns_are_excess": False,
        "periods_per_year": 12,
        "outputs": {
            "coefficients_csv": str(tmp_path / "out" / "coefficients.csv"),
            "summary_json": str(tmp_path / "out" / "summary.json"),
        },
    }
    settings.update(overrides)
    return {"basename": "factor_model", "factor_model": settings}


def test_exact_series_recovers_the_construction_coefficients(tmp_path):
    FactorModelWorkflow().router(_cfg(tmp_path))
    table = pd.read_csv(tmp_path / "out" / "coefficients.csv").set_index("asset")
    exact = table.loc["EXACT"]
    assert exact["alpha"] == pytest.approx(0.001, abs=1e-12)
    assert exact["beta_Mkt-RF"] == pytest.approx(1.1, abs=1e-10)
    assert exact["beta_SMB"] == pytest.approx(0.4, abs=1e-10)
    assert exact["beta_HML"] == pytest.approx(-0.3, abs=1e-10)
    assert exact["r_squared"] == pytest.approx(1.0, abs=1e-12)
    assert exact["n_obs"] == N
    # (1 + 0.001)^12 - 1
    assert exact["alpha_annualised"] == pytest.approx(1.001**12 - 1.0, rel=1e-9)


def test_rows_match_the_library_fit_with_hac_errors(tmp_path):
    cfg = _cfg(tmp_path, cov_type="hac", hac_lags=2, assets=["NOISY"])
    FactorModelWorkflow().router(cfg)
    table = pd.read_csv(tmp_path / "out" / "coefficients.csv")
    assert list(table["asset"]) == ["NOISY"]
    factors = _factors()
    direct = fit_fama_french(
        _returns(factors)["NOISY"], factors, model="3", returns_are_excess=False,
        cov_type="hac", hac_lags=2,
    )
    row = table.iloc[0]
    assert row["cov_type"] == "hac" and row["hac_lags"] == 2
    assert row["alpha"] == pytest.approx(direct.alpha, rel=1e-9)
    for name in ("Mkt-RF", "SMB", "HML"):
        assert row[f"beta_{name}"] == pytest.approx(direct.betas[name], rel=1e-9)
        assert row[f"se_{name}"] == pytest.approx(direct.std_errors[name], rel=1e-9)
        assert row[f"contribution_{name}"] == pytest.approx(direct.contributions[name], rel=1e-9)
    summary = json.loads((tmp_path / "out" / "summary.json").read_text(encoding="utf-8"))
    assert summary["model"] == "3"
    assert summary["period"] == {"first": "2020-01", "last": "2021-12", "n_obs": N}
    assert summary["assets"]["NOISY"]["betas"]["SMB"] == pytest.approx(direct.betas["SMB"], rel=1e-9)
    assert cfg["outputs"]["factor_model"][0].endswith("coefficients.csv")


def test_engine_dispatches_the_factor_model_basename(tmp_path):
    cfg = _dispatch("factor_model", _cfg(tmp_path))
    assert (tmp_path / "out" / "coefficients.csv").is_file()
    assert len(cfg["outputs"]["factor_model"]) == 2


def test_french_format_factor_file_is_read_as_percent(tmp_path):
    factors = _factors()
    lines = ["Synthetic factor file in the French Data Library layout", "", ",Mkt-RF,SMB,HML,RF"]
    for _, r in factors.iterrows():
        key = r["date"].replace("-", "")
        lines.append(",".join([key] + [f"{100 * r[c]:.4f}" for c in ("Mkt-RF", "SMB", "HML", "RF")]))
    lines += ["", "Annual Factors: January-December", "", "Synthetic"]
    (tmp_path / "french.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    cfg = _cfg(tmp_path, factors_format="french", assets=["EXACT"])
    cfg["factor_model"]["factors_csv"] = str(tmp_path / "french.csv")
    FactorModelWorkflow().router(cfg)
    row = pd.read_csv(tmp_path / "out" / "coefficients.csv").iloc[0]
    assert row["beta_Mkt-RF"] == pytest.approx(1.1, abs=1e-8)


def test_a_return_date_without_a_factor_row_is_refused(tmp_path):
    cfg = _cfg(tmp_path)
    returns = pd.read_csv(tmp_path / "returns.csv")
    returns.loc[len(returns)] = ["2022-01", 0.01, 0.01]
    returns.to_csv(tmp_path / "returns.csv", index=False)
    with pytest.raises(ValueError, match="2022-01"):
        FactorModelWorkflow().router(cfg)


def test_unknown_asset_and_bad_format_are_refused(tmp_path):
    with pytest.raises(ValueError, match="MISSING"):
        FactorModelWorkflow().router(_cfg(tmp_path, assets=["MISSING"]))
    with pytest.raises(ValueError, match="factors_format"):
        FactorModelWorkflow().router(_cfg(tmp_path, factors_format="xlsx"))


def _write_returns(tmp_path, frame):
    frame.to_csv(tmp_path / "returns.csv", index=False)


def test_shuffled_return_rows_are_refused(tmp_path):
    # Newey-West lags pair adjacent rows, so rows out of date order give wrong HAC errors.
    cfg = _cfg(tmp_path, cov_type="hac", hac_lags=2)
    returns = _returns(_factors())
    order = list(range(N))
    order[3], order[4] = order[4], order[3]
    _write_returns(tmp_path, returns.iloc[order])
    with pytest.raises(ValueError, match=r"strictly increasing.*2020-05.*2020-04"):
        FactorModelWorkflow().router(cfg)
    assert not (tmp_path / "out" / "coefficients.csv").exists()


def test_repeated_return_date_is_refused(tmp_path):
    cfg = _cfg(tmp_path)
    returns = _returns(_factors())
    _write_returns(tmp_path, pd.concat([returns.iloc[:6], returns.iloc[5:]], ignore_index=True))
    with pytest.raises(ValueError, match=r"strictly increasing.*2020-06.*2020-06"):
        FactorModelWorkflow().router(cfg)
