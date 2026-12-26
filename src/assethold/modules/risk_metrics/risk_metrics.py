from __future__ import annotations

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

        returns = pd.read_csv(settings["returns_csv"])
        if date_column in returns.columns:
            returns[date_column] = pd.to_datetime(returns[date_column])
            returns = returns.set_index(date_column)

        weights = {
            symbol: float(weight)
            for symbol, weight in settings["weights"].items()
        }
        risk = PortfolioRisk(returns[list(weights.keys())], weights)
        risk_free_rate = float(settings.get("risk_free_rate", 0.04))

        metrics = risk.compute(risk_free_rate)
        metrics_file = output_path(outputs["metrics_csv"])
        report_file = write_text(outputs["report_txt"], risk.report(risk_free_rate))
        pd.DataFrame([metrics]).to_csv(metrics_file, index=False, lineterminator="\n")

        status, details = screen(metrics, settings.get("screening"))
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
