from __future__ import annotations

from math import isfinite
from pathlib import Path

import pandas as pd

from assethold.dividend_forecast import (
    NO_DIVIDEND,
    dividend_coverage,
    forecast_dividends,
    gordon_growth_model,
    payout_ratio,
    yield_on_cost,
)

from assethold.modules.workflow_io import (
    current_input_file,
    output_path,
    record_outputs,
    section,
    write_json,
    write_summary,
)
from assethold.modules.workflow_report import write_html_report


def screen(current_dividend: float | None, dividends: list[float]) -> tuple[str, dict]:
    """Return the screening verdict and its details for a dividend forecast.

    FLAG when any forecast dividend is below the one before it (year 1 is
    compared with ``current_dividend``), that is negative growth; otherwise
    PASS (plan on issue #29). Years are counted from 1.
    """
    if current_dividend is None or not isfinite(current_dividend):
        return "NOT_AVAILABLE", {"reasons": ["not available: missing current_dividend"]}
    if current_dividend == 0:
        return "NOT_AVAILABLE", {"reasons": [NO_DIVIDEND]}
    previous = [float(current_dividend), *map(float, dividends[:-1])]
    falling = [year for year, (before, value) in enumerate(zip(previous, dividends), start=1)
               if float(value) < before]
    reasons = ([f"forecast dividend falls in {len(falling)} of {len(dividends)} years"]
               if falling else [])
    details = {"current_dividend": float(current_dividend), "years": len(dividends),
               "falling_years": falling, "reasons": reasons}
    return ("FLAG" if falling else "PASS"), details


class DividendForecastWorkflow:
    """Run dividend valuation, forecast, and safety metrics from cfg."""

    def router(self, cfg: dict) -> dict:
        settings = section(cfg, "dividend_forecast")
        outputs = settings["outputs"]

        raw = settings.get("current_dividend")
        current = float(raw) if raw is not None else None
        growth = gordon_growth_model(
            current_dividend=current,
            growth_rate=float(settings["growth_rate"]),
            required_return=float(settings["required_return"]),
        )
        summary: dict = {
            "gordon_growth": growth,
            "forecast": None,
            "yield_on_cost": None,
            "payout_ratio": None,
            "dividend_coverage": None,
        }
        forecast_table = pd.DataFrame(columns=["year", "dividend"])
        if current is not None and isfinite(current):
            forecast = forecast_dividends(current, growth.growth_rate, int(settings["years"]))
            earnings = float(settings["earnings_per_share"])
            summary.update({
                "forecast": forecast,
                "yield_on_cost": yield_on_cost(current, float(settings["purchase_price"])),
                "payout_ratio": payout_ratio(current, earnings),
                "dividend_coverage": dividend_coverage(earnings, current) if current else None,
            })
            forecast_table = pd.DataFrame({
                "year": range(1, forecast.years + 1), "dividend": forecast.dividends,
            })

        forecast_file = output_path(outputs["forecast_csv"])
        forecast_table.to_csv(forecast_file, index=False, lineterminator="\n")
        summary_file = write_json(outputs["summary_json"], summary)

        # The metrics keep summary.json; the verdict goes to its own file (#29).
        status, details = screen(current, forecast_table["dividend"].tolist())
        out_dir = Path(outputs["forecast_csv"]).parent
        screening_path = outputs.get("screening_json") or str(out_dir / "screening.json")
        screening_file = write_summary(screening_path, screening_status=status, details=details)

        written = [forecast_file, summary_file, screening_file]
        source = current_input_file()
        if source is not None:  # no input file on the embed path: no report
            metrics = pd.DataFrame([{
                "gordon_fair_value": growth.fair_value,
                "forward_yield": growth.forward_yield,
                "yield_on_cost": summary["yield_on_cost"],
                "payout_ratio": summary["payout_ratio"],
                "dividend_coverage": summary["dividend_coverage"],
            }])
            written.append(write_html_report(
                outputs.get("report_html") or str(out_dir / "report.html"),
                title="Dividend forecast",
                screening_status=status,
                tables={"Forecast": forecast_table, "Metrics": metrics},
                input_file=source,
                details=details,
                data_as_of=settings.get("data_as_of"),
            ))

        return record_outputs(cfg, "dividend_forecast", written)
