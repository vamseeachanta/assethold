from __future__ import annotations

from pathlib import Path

import pandas as pd

from assethold.fundamentals import (
    FundamentalsReport,
    FundamentalsScorer,
    SectorPeerRanker,
)
from assethold.modules.workflow_io import (
    current_input_file,
    output_path,
    record_outputs,
    section,
    write_summary,
    write_text,
)
from assethold.modules.workflow_report import write_html_report

# Ratios the composite score reads; a holding with none of them is not scored.
SCORED_FIELDS = ("pe", "pb", "ev_ebitda")


def _present(value: object) -> bool:
    return value is not None and not pd.isna(value)


def screen(ranked: list[dict]) -> tuple[str, dict]:
    """Return the screening verdict and its details (plan in issue #29).

    PASS with ``deep_value_count`` in the details; FLAG when no holding has
    any of P/E, P/B or EV/EBITDA, so no holding is scored.
    """
    scored = sum(any(_present(row.get(f)) for f in SCORED_FIELDS) for row in ranked)
    details = {
        "holding_count": len(ranked),
        "scored_count": scored,
        "deep_value_count": sum(row.get("deep_value") is True for row in ranked),
    }
    return ("PASS" if scored else "FLAG"), details


class FundamentalsWorkflow:
    """Run offline fundamentals scoring from a holdings CSV."""

    def router(self, cfg: dict) -> dict:
        settings = section(cfg, "fundamentals")
        outputs = settings["outputs"]

        holdings_df = pd.read_csv(settings["holdings_csv"])
        holdings = (
            holdings_df.where(pd.notnull(holdings_df), None)
            .to_dict(orient="records")
        )
        scored = FundamentalsScorer().rank(holdings)
        ranked = SectorPeerRanker().add_sector_percentiles(scored)
        ranked_df = pd.DataFrame(ranked)

        ranked_file = output_path(outputs["ranked_csv"])
        ranked_df.to_csv(ranked_file, index=False, lineterminator="\n")
        report_file = write_text(
            outputs["report_txt"],
            FundamentalsReport().console_table(ranked_df),
        )

        status, details = screen(ranked)
        out_dir = Path(outputs["ranked_csv"]).parent
        summary_path = outputs.get("summary_json") or str(out_dir / "summary.json")
        summary_file = write_summary(summary_path, screening_status=status, details=details)
        written = [ranked_file, report_file, summary_file]
        source = current_input_file()
        if source is not None:  # no input file on the embed path: no report
            html_path = outputs.get("report_html") or str(out_dir / "report.html")
            written.append(write_html_report(
                html_path,
                title="Fundamentals",
                screening_status=status,
                tables={"Ranked holdings": ranked_df},
                input_file=source,
                details=details,
                data_as_of=settings.get("data_as_of"),
            ))

        return record_outputs(cfg, "fundamentals", written)
