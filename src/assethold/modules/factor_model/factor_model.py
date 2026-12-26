"""Fama-French factor regression run as a YAML workflow (``basename: factor_model``).

Reads a factor file and a returns file that the caller has already saved;
nothing is downloaded. The fit is :func:`assethold.factor_model.fit_fama_french`.

``factors_format`` is ``"decimal"`` (default: a CSV with a date column and the
French-library column names in decimal returns) or ``"french"`` (an unzipped
Kenneth R. French Data Library CSV in percent, read by
:func:`assethold.factor_model.read_french_factors`). Each return date must have
a factor row; factor rows outside the return dates are not used. Return dates
must be strictly increasing (the HAC lags pair adjacent rows); rows out of
order or a repeated date are refused, not sorted. No value is filled or
dropped.
"""
from __future__ import annotations

import pandas as pd

from assethold.factor_model import FactorModelResult, fit_fama_french, read_french_factors
from assethold.modules.workflow_io import output_path, record_outputs, section, write_json

FACTORS_FORMATS = ("decimal", "french")


def _key_index(values, like: pd.Index) -> pd.Index:
    """Parse return-date strings onto the type of the factor index."""
    if isinstance(like, pd.PeriodIndex):
        return pd.PeriodIndex(pd.to_datetime(pd.Index(values).astype(str)), freq=like.freq)
    return pd.DatetimeIndex(pd.to_datetime(pd.Index(values).astype(str)))


def _check_increasing(index: pd.Index) -> None:
    """Refuse return dates that are not strictly increasing.

    The Newey-West (HAC) lags pair adjacent rows, so rows out of date order
    or a repeated date would give wrong standard errors and t statistics.
    Nothing is sorted or dropped for the caller.
    """
    for i in range(1, len(index)):
        if not index[i] > index[i - 1]:
            raise ValueError(
                "return dates must be strictly increasing: data row "
                f"{i} ({index[i - 1]}) is followed by data row {i + 1} ({index[i]})"
            )


def _read_factors(path: str, fmt: str, date_column: str) -> pd.DataFrame:
    if fmt == "french":
        return read_french_factors(path)
    frame = pd.read_csv(path)
    if date_column not in frame.columns:
        raise ValueError(f"factor file has no {date_column!r} column")
    dates = frame.pop(date_column).astype(str)
    monthly = dates.str.fullmatch(r"\d{4}-\d{2}").all()
    frame.index = (
        pd.PeriodIndex(dates, freq="M") if monthly else pd.DatetimeIndex(pd.to_datetime(dates))
    )
    return frame


def _row(asset: str, model: str, res: FactorModelResult, periods_per_year: int | None) -> dict:
    row = {
        "asset": asset,
        "model": model,
        "cov_type": res.cov_type,
        "hac_lags": res.hac_lags,
        "n_obs": res.n_obs,
        "alpha": res.alpha,
        "alpha_std_error": res.alpha_std_error,
        "alpha_t_stat": res.alpha_t_stat,
    }
    if periods_per_year is not None:
        row["alpha_annualised"] = res.annualised_alpha(periods_per_year)
    for name in res.factors:
        row[f"beta_{name}"] = res.betas[name]
        row[f"se_{name}"] = res.std_errors[name]
        row[f"t_{name}"] = res.t_stats[name]
    for name in res.factors:
        row[f"contribution_{name}"] = res.contributions[name]
    row.update(
        mean_excess_return=res.mean_excess_return,
        r_squared=res.r_squared,
        adj_r_squared=res.adj_r_squared,
        residual_std=res.residual_std,
    )
    return row


class FactorModelWorkflow:
    """Fit the 3- or 5-factor model to each asset column of an offline returns CSV."""

    def router(self, cfg: dict) -> dict:
        settings = section(cfg, "factor_model")
        outputs = settings["outputs"]
        fmt = str(settings.get("factors_format", "decimal"))
        if fmt not in FACTORS_FORMATS:
            raise ValueError(f"factors_format must be one of {FACTORS_FORMATS}, got {fmt!r}")
        date_column = settings.get("date_column", "date")
        model = str(settings.get("model", "3"))
        returns_are_excess = bool(settings.get("returns_are_excess", True))
        cov_type = settings.get("cov_type", "ols")
        hac_lags = settings.get("hac_lags")
        periods_per_year = settings.get("periods_per_year")
        if periods_per_year is not None:
            periods_per_year = int(periods_per_year)

        factors = _read_factors(settings["factors_csv"], fmt, date_column)
        returns = pd.read_csv(settings["returns_csv"])
        if date_column not in returns.columns:
            raise ValueError(f"returns file has no {date_column!r} column")
        returns.index = _key_index(returns.pop(date_column), factors.index)
        _check_increasing(returns.index)
        missing = returns.index.difference(factors.index)
        if len(missing):
            raise ValueError(f"no factor row for return dates: {[str(d) for d in missing]}")
        window = factors.loc[returns.index]

        assets = list(settings.get("assets") or returns.columns)
        unknown = [a for a in assets if a not in returns.columns]
        if unknown:
            raise ValueError(f"asset columns not in the returns file: {unknown}")

        rows, details = [], {}
        for asset in assets:
            res = fit_fama_french(
                returns[asset].to_numpy(),
                window,
                model=model,
                returns_are_excess=returns_are_excess,
                cov_type=cov_type,
                hac_lags=hac_lags,
            )
            rows.append(_row(asset, model, res, periods_per_year))
            details[asset] = res

        table_file = output_path(outputs["coefficients_csv"])
        pd.DataFrame(rows).to_csv(table_file, index=False, lineterminator="\n")
        summary_file = write_json(
            outputs["summary_json"],
            {
                "model": model,
                "factors_format": fmt,
                "returns_are_excess": returns_are_excess,
                "period": {
                    "first": str(returns.index[0]),
                    "last": str(returns.index[-1]),
                    "n_obs": len(returns),
                },
                "assets": details,
                "generated_by": "assethold",
            },
        )
        return record_outputs(cfg, "factor_model", [table_file, summary_file])
