from __future__ import annotations

from datetime import date
from pathlib import Path

from assethold.modules.workflow_io import (
    current_input_file,
    output_path,
    record_outputs,
    section,
    write_summary,
)
from assethold.modules.workflow_report import write_html_report
from assethold.portfolio.allocation import (
    AllocationRow,
    allocation_to_dataframe,
    compute_allocation,
    quote_issue,
)
from assethold.portfolio.ingest import load_all_csvs, load_config
from assethold.portfolio.positions import compute_positions, positions_to_dataframe


# Lenient default of the optional ``screening:`` block (plan in issue #29).
DEFAULT_ALLOCATION_TOLERANCE_PCT = 5.0
# Target weights are fractions; a sum off 1 by more than this is invalid input.
TARGET_SUM_TOLERANCE = 1e-6


def screen(
    allocation: list[AllocationRow],
    target_allocation: dict[str, float],
    screening: dict | None = None,
) -> tuple[str, dict]:
    """Return the screening verdict and its details for an allocation.

    FAIL when the target weights do not sum to 1 or a holding is unpriced
    (invalid input). FLAG when any symbol's current weight differs from its
    target by more than ``allocation_tolerance_pct`` percentage points in either
    direction; otherwise PASS. The drift is the allocation's ``delta_pct``.
    """
    screening = screening or {}
    tolerance = float(
        screening.get("allocation_tolerance_pct", DEFAULT_ALLOCATION_TOLERANCE_PCT)
    )
    target_sum = sum(float(w) for w in target_allocation.values())
    fail_reasons = []
    if abs(target_sum - 1.0) > TARGET_SUM_TOLERANCE:
        fail_reasons.append(f"target weights sum to {round(target_sum, 6)}, not 1")
    if not allocation:
        fail_reasons.append("not available: no priced position")

    unavailable = list(dict.fromkeys(row.signal for row in allocation if row.delta_pct is None))
    if unavailable:
        return "FAIL", {
            "max_abs_drift_pct": None,
            "drift_pct": {},
            "thresholds": {"allocation_tolerance_pct": tolerance},
            "reasons": fail_reasons + unavailable,
        }

    drift_reasons = [
        f"{row.symbol} drifts {row.delta_pct} pct points from target (tolerance {tolerance})"
        for row in allocation
        if row.delta_pct is not None and abs(row.delta_pct) > tolerance
    ]
    details = {
        "max_abs_drift_pct": max((abs(r.delta_pct) for r in allocation if r.delta_pct is not None), default=None),
        "drift_pct": {row.symbol: row.delta_pct for row in allocation},
        "thresholds": {"allocation_tolerance_pct": tolerance},
        "reasons": fail_reasons or drift_reasons,
    }
    if fail_reasons:
        return "FAIL", details
    return ("FLAG" if drift_reasons else "PASS"), details


class PortfolioWorkflow:
    """Run portfolio position and allocation reports from cfg."""

    def router(self, cfg: dict) -> dict:
        settings = section(cfg, "portfolio")
        outputs = settings["outputs"]

        config = load_config(Path(settings["targets"]))
        transactions = load_all_csvs(Path(settings["data_dir"]), config=config)
        positions = compute_positions(transactions)

        prices = {}
        for symbol, price in (settings.get("prices") or {}).items():
            try:
                prices[symbol] = float(price)
            except (TypeError, ValueError):
                continue  # compute_allocation reports every missing holding.
        # Historical runs use the requested valuation date, never the wall clock.
        price_issue = None
        if settings.get("as_of") is not None:
            try:
                price_issue = quote_issue(date.fromisoformat(str(settings.get("prices_as_of"))),
                                          date.fromisoformat(str(settings["as_of"])))
            except ValueError:
                price_issue = "missing or invalid quote date"
        trim_pct = float(config.get("trim_rules", {}).get("threshold_pct", 5.0))
        allocation = compute_allocation(
            positions,
            config.get("target_allocation", {}),
            prices=prices,
            trim_threshold_pct=trim_pct,
            price_issue=price_issue,
        )

        positions_file = output_path(outputs["positions_csv"])
        allocation_file = output_path(outputs["allocation_csv"])
        # lineterminator is pinned to LF so the emitted bytes are identical on
        # every platform. pandas writes through a text-mode handle, so Windows
        # would otherwise translate \n to \r\n, changing each file's sha256 and
        # size -- and these files feed the workflow_api result_hash, which is
        # contractually a cross-platform determinism value. See assethold#85.
        positions_table = positions_to_dataframe(positions)
        allocation_table = allocation_to_dataframe(allocation)
        positions_table.to_csv(positions_file, index=False, lineterminator="\n")
        allocation_table.to_csv(allocation_file, index=False, lineterminator="\n")

        status, details = screen(
            allocation, config.get("target_allocation", {}), settings.get("screening")
        )
        out_dir = Path(outputs["allocation_csv"]).parent
        summary_path = outputs.get("summary_json") or str(out_dir / "summary.json")
        summary_file = write_summary(summary_path, screening_status=status, details=details)
        written = [positions_file, allocation_file, summary_file]
        source = current_input_file()
        if source is not None:  # no input file on the embed path: no report
            html_path = outputs.get("report_html") or str(out_dir / "report.html")
            written.append(write_html_report(
                html_path,
                title="Portfolio positions and allocation",
                screening_status=status,
                tables={"Allocation": allocation_table, "Positions": positions_table},
                input_file=source,
                details=details,
                data_as_of=settings.get("prices_as_of"),
            ))
        return record_outputs(cfg, "portfolio", written)
