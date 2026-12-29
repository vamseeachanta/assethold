from __future__ import annotations

from datetime import date
import math
from pathlib import Path

import pandas as pd

from assethold.modules.workflow_io import (
    current_input_file,
    output_path,
    record_outputs,
    section,
    write_summary,
    write_text,
)
from assethold.modules.workflow_report import write_html_report
from assethold.returns import amount
from assethold.risk_metrics import PortfolioRisk

# Lenient defaults of the optional ``screening:`` block (plan in issue #29).
DEFAULT_MIN_SHARPE = 0.0
DEFAULT_MAX_DRAWDOWN = -0.5


def screen(metrics: dict, screening: dict | None = None) -> tuple[str, dict]:
    """Screen finite real metrics against optional finite real thresholds.

    A Sharpe ratio or drawdown below its limit gives FLAG. Both limits
    are inclusive. Missing or invalid metrics give FAIL. The router also
    reports invalid weights as FAIL and includes the validation reason.
    """
    if not isinstance(metrics, dict) or (
        screening is not None and not isinstance(screening, dict)
    ):
        return "FAIL", {"reasons": ["not available: invalid risk screening input"]}
    screening = screening or {}
    reasons = []
    values = {}
    for key in ("sharpe", "max_drawdown"):
        try:
            values[key] = amount(metrics.get(key), key)
        except ValueError as exc:
            reasons.append(str(exc))
    try:
        min_sharpe = amount(
            screening.get("min_sharpe", DEFAULT_MIN_SHARPE), "min_sharpe"
        )
        max_dd = amount(
            screening.get("max_drawdown", DEFAULT_MAX_DRAWDOWN), "max_drawdown limit"
        )
    except ValueError as exc:
        reasons.append(str(exc))
    if reasons:
        return "FAIL", {
            "sharpe": values.get("sharpe"),
            "max_drawdown": values.get("max_drawdown"),
            "reasons": reasons,
        }

    sharpe, drawdown = values["sharpe"], values["max_drawdown"]
    if sharpe < min_sharpe:
        reasons.append(f"sharpe below {min_sharpe}")
    # A peak-to-trough calculation on unit wealth can round just below
    # an inclusive limit. Allow one unit of roundoff at that scale.
    if drawdown < max_dd and not math.isclose(
        drawdown, max_dd, rel_tol=0, abs_tol=math.ulp(1.0)
    ):
        reasons.append(f"max_drawdown below {max_dd}")
    details = {
        "sharpe": sharpe,
        "max_drawdown": drawdown,
        "thresholds": {"min_sharpe": min_sharpe, "max_drawdown": max_dd},
        "reasons": reasons,
    }
    return ("FLAG" if reasons else "PASS"), details


class RiskMetricsWorkflow:
    """Run portfolio risk metrics from an offline returns CSV."""

    def router(self, cfg: dict) -> dict:
        """Read numeric return columns, finite weights summing to one and a finite rate.

        An optional as_of calendar date must occur in the CSV. Invalid
        portfolio inputs produce a FAIL summary at the configured output paths.
        """
        settings = section(cfg, "risk_metrics")
        outputs = settings["outputs"]
        date_column = settings.get("date_column", "date")

        try:
            if not isinstance(date_column, str) or not date_column.strip():
                raise ValueError("invalid date column")
            configured = section(settings, "weights")
            if not configured or any(
                not isinstance(k, str) or not k.strip() for k in configured
            ):
                raise ValueError("missing or invalid portfolio weights")
            weights = {k: amount(v, "portfolio weight") for k, v in configured.items()}
            risk_free_rate = amount(
                settings.get("risk_free_rate", 0.04), "risk-free rate"
            )
            returns = pd.read_csv(settings["returns_csv"])
            if date_column in returns.columns:
                returns = returns.set_index(pd.to_datetime(returns[date_column]))
            if "as_of" in settings:
                requested = settings["as_of"]
                if isinstance(requested, str):
                    requested = date.fromisoformat(requested)
                if type(requested) is not date:
                    raise ValueError("invalid as_of date")
                as_of = pd.Timestamp(requested)
                if not isinstance(returns.index, pd.DatetimeIndex) or as_of not in returns.index:
                    raise ValueError("missing or stale returns on the requested date")
                returns = returns.loc[returns.index <= as_of]
            missing = sorted(set(weights) - set(returns.columns))
            if missing:
                raise ValueError(f"missing returns for {', '.join(missing)}")
            selected = returns[list(weights)]
            if any(dtype.kind not in "iuf" for dtype in selected.dtypes):
                raise ValueError("expected numeric portfolio returns")
            risk = PortfolioRisk(selected, weights)
            metrics = risk.compute(risk_free_rate)
            report = risk.report(risk_free_rate)
        except (KeyError, TypeError, ValueError, FileNotFoundError) as exc:
            report = "missing returns file" if isinstance(exc, FileNotFoundError) else str(exc)
            if not report.startswith("not available"):
                report = f"not available: {report}"
            metrics = {"sharpe": None, "max_drawdown": None, "reason": report}
        metrics_file = output_path(outputs["metrics_csv"])
        report_file = write_text(outputs["report_txt"], report)
        pd.DataFrame([metrics]).to_csv(metrics_file, index=False, lineterminator="\n")

        status, details = screen(metrics, settings.get("screening"))
        if "reason" in metrics:
            details["reasons"] = [metrics["reason"]]
        summary_path = outputs.get("summary_json") or str(
            Path(outputs["metrics_csv"]).parent / "summary.json"
        )
        summary_file = write_summary(summary_path, screening_status=status, details=details)

        written = [metrics_file, report_file, summary_file]
        source = current_input_file()
        if source is not None:  # no input file on the embed path: no report
            html_path = outputs.get("report_html") or str(
                Path(outputs["metrics_csv"]).parent / "report.html"
            )
            written.append(write_html_report(
                html_path,
                title="Risk metrics",
                screening_status=status,
                tables={"Risk metrics": pd.DataFrame([metrics])},
                input_file=source,
                details=details,
                data_as_of=settings.get("data_as_of"),
            ))

        return record_outputs(cfg, "risk_metrics", written)
