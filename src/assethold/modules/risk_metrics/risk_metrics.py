from __future__ import annotations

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
from assethold.risk_metrics import PortfolioRisk

# Lenient defaults of the optional ``screening:`` block (plan in issue #29).
DEFAULT_MIN_SHARPE = 0.0
DEFAULT_MAX_DRAWDOWN = -0.5


def screen(metrics: dict, screening: dict | None = None) -> tuple[str, dict]:
    """Return the screening verdict and its details for computed risk metrics.

    FLAG when the Sharpe ratio is below ``min_sharpe`` or the maximum drawdown
    (non-positive) is below ``max_drawdown``; otherwise PASS. Invalid weights
    never reach this point: ``PortfolioRisk`` refuses them.
    """
    screening = screening or {}
    min_sharpe = float(screening.get("min_sharpe", DEFAULT_MIN_SHARPE))
    max_dd = float(screening.get("max_drawdown", DEFAULT_MAX_DRAWDOWN))
    missing = [key for key in ("sharpe", "max_drawdown")
               if metrics.get(key) is None or not math.isfinite(metrics[key])]
    if missing:
        return "FAIL", {
            **{key: None if key in missing else metrics[key] for key in ("sharpe", "max_drawdown")},
            "reasons": [f"not available: missing or undefined {key}" for key in missing],
        }
    reasons = []
    if metrics["sharpe"] < min_sharpe:
        reasons.append(f"sharpe below {min_sharpe}")
    if metrics["max_drawdown"] < max_dd:
        reasons.append(f"max_drawdown below {max_dd}")
    details = {
        "sharpe": float(metrics["sharpe"]),
        "max_drawdown": float(metrics["max_drawdown"]),
        "thresholds": {"min_sharpe": min_sharpe, "max_drawdown": max_dd},
        "reasons": reasons,
    }
    return ("FLAG" if reasons else "PASS"), details


class RiskMetricsWorkflow:
    """Run portfolio risk metrics from an offline returns CSV."""

    def router(self, cfg: dict) -> dict:
        settings = section(cfg, "risk_metrics")
        outputs = settings["outputs"]
        date_column = settings.get("date_column", "date")

        weights = {
            symbol: float(weight)
            for symbol, weight in settings["weights"].items()
        }
        risk_free_rate = float(settings.get("risk_free_rate", 0.04))

        try:
            returns = pd.read_csv(settings["returns_csv"])
            if date_column in returns.columns:
                returns = returns.set_index(pd.to_datetime(returns[date_column]))
            if settings.get("as_of") is not None:
                as_of = pd.Timestamp(settings["as_of"])
                if not isinstance(returns.index, pd.DatetimeIndex) or as_of not in returns.index:
                    raise ValueError("missing or stale returns on the requested date")
                returns = returns.loc[returns.index <= as_of]
            missing = sorted(set(weights) - set(returns.columns))
            if missing:
                raise ValueError(f"missing returns for {', '.join(missing)}")
            risk = PortfolioRisk(returns[list(weights)], weights)
            metrics = risk.compute(risk_free_rate)
            report = risk.report(risk_free_rate)
        except (ValueError, FileNotFoundError) as exc:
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
