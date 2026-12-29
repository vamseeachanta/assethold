from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from assethold.modules.workflow_io import (
    current_input_file,
    output_path,
    record_outputs,
    section,
    write_summary,
)
from assethold.modules.workflow_report import write_html_report
from assethold.options.covered_call import (
    build_covered_call_table,
    filter_option_chain,
    has_shares,
)


def screen(table: pd.DataFrame) -> tuple[str, dict]:
    """Return the screening verdict and its details for an opportunity table.

    With complete inputs, FLAG when no row clears the filters and PASS
    otherwise. An incomplete screen has no reliable opportunity count.
    """
    if "reason" in table.attrs:
        return "NOT_AVAILABLE", {"opportunity_count": None, "reasons": [table.attrs["reason"]]}
    count = int(len(table))
    reasons = [] if count else ["no opportunities found"]
    return ("FLAG" if reasons else "PASS"), {"opportunity_count": count, "reasons": reasons}


class OptionsWorkflow:
    """Run an offline covered-call opportunity table from cfg."""

    def router(self, cfg: dict) -> dict:
        settings = section(cfg, "options")
        filters = settings.get("filters", {})
        outputs = settings["outputs"]

        calls = pd.read_csv(settings["chain_csv"])
        today = date.fromisoformat(str(settings["today"]))
        expiry = date.fromisoformat(str(settings["expiry"]))
        days_to_expiry = (expiry - today).days
        filtered = filter_option_chain(
            calls,
            days_to_expiry=days_to_expiry,
            min_days_to_expiry=int(filters.get("min_days_to_expiry", 0)),
            min_premium=float(filters.get("min_premium_per_share", filters.get("min_premium", 0.0))),
            max_delta=filters.get("max_delta"),
        )
        if not has_shares(settings.get("shares")):
            filtered = filtered.iloc[:0].copy()
            filtered.attrs["reason"] = "not available: missing or nonpositive shares"
        price = settings.get("current_price")
        table = build_covered_call_table(
            ticker=str(settings["ticker"]),
            current_price=float(price) if price is not None else None,
            calls_df=filtered,
            expiry_date=expiry,
            today=today,
        )
        if not table.empty:
            table = table.sort_values(
                "premium_yield_annual", ascending=False
            ).reset_index(drop=True)

        output_file = output_path(outputs["opportunities_csv"])
        table.to_csv(output_file, index=False, lineterminator="\n")

        status, details = screen(table)
        out_dir = Path(outputs["opportunities_csv"]).parent
        summary_path = outputs.get("summary_json") or str(out_dir / "summary.json")
        summary_file = write_summary(summary_path, screening_status=status, details=details)
        written = [output_file, summary_file]
        source = current_input_file()
        if source is not None:  # no input file on the embed path: no report
            html_path = outputs.get("report_html") or str(out_dir / "report.html")
            written.append(write_html_report(
                html_path,
                title="Covered-call opportunities",
                screening_status=status,
                tables={"Opportunities": table},
                input_file=source,
                details=details,
                data_as_of=settings.get("data_as_of"),
            ))
        return record_outputs(cfg, "options", written)
