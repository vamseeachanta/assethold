from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import yaml

from assethold.modules.portfolio.keep_or_sell_report import write_comparison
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
from assethold.portfolio.ingest import load_config
from assethold.portfolio.ledger import Ledger
from assethold.portfolio.positions import positions_to_dataframe
from assethold.portfolio.sector_tracker import SectorTracker
from assethold.returns import amount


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


def _evaluate(settings: dict) -> tuple[pd.DataFrame, pd.DataFrame, str, dict]:
    """Evaluate a portfolio mapping with ledger paths and dated, offline quotes.

    Dates are calendar dates or ISO date strings. Weights and thresholds are
    finite reals. A holding without a positive finite real quote fails screening.
    """
    if not isinstance(settings, dict):
        raise ValueError("not available: invalid portfolio settings")
    config = load_config(Path(settings["targets"]))
    targets = config.get("target_allocation") if isinstance(config, dict) else None
    if not isinstance(targets, dict) or not targets:
        raise ValueError("not available: missing or invalid target weights")
    as_of = settings.get("as_of", date.today())
    if isinstance(as_of, str):
        as_of = date.fromisoformat(as_of)
    if type(as_of) is not date:
        raise ValueError("not available: invalid valuation date")
    ledger = Ledger.load(Path(settings["data_dir"]), config, as_of=as_of)
    positions = ledger.positions()
    if any(p.shares and p.symbol != "CASH" for p in positions.values()):
        stamp = settings.get("prices_as_of")
        if stamp is None:
            raise ValueError("not available: missing price date")
        if isinstance(stamp, str):
            stamp = date.fromisoformat(stamp)
        issue = quote_issue(stamp, as_of)
        if issue:
            raise ValueError(f"not available: {issue}")
    quotes = settings.get("prices", {})
    if not isinstance(quotes, dict):
        raise ValueError("not available: missing or invalid market prices")
    # Keep the original scalar types for compute_allocation's validation.
    trim_rules = section(config, "trim_rules") if "trim_rules" in config else {}
    trim_pct = trim_rules.get("threshold_pct", 5.0)
    allocation = compute_allocation(positions, targets, prices=quotes, trim_threshold_pct=trim_pct)
    if not allocation:
        raise ValueError("not available: no priced positions")
    screening = section(settings, "screening") if "screening" in settings else {}
    if "allocation_tolerance_pct" in screening:
        amount(screening["allocation_tolerance_pct"], "allocation tolerance")
    status, details = screen(allocation, targets, screening)
    values = {r.symbol: r.market_value for r in allocation if r.market_value is not None}
    if len(values) != len(allocation):
        unavailable = pd.DataFrame({"status": details["reasons"]})
        return unavailable, unavailable, status, details
    if "sectors" in settings:
        if not isinstance(settings["sectors"], dict):
            raise ValueError("not available: missing sector classifications")
        # A supplied map keeps the workflow entirely offline.
        breakdown = SectorTracker().build_breakdown(values, sectors=settings["sectors"])
        details["sector_values"] = breakdown.sector_values
    return positions_to_dataframe(positions), allocation_to_dataframe(allocation), status, details


class PortfolioWorkflow:
    """Run portfolio position and allocation reports from cfg."""

    def router(self, cfg: dict) -> dict:
        settings = section(cfg, "portfolio")
        outputs = section(settings, "outputs")
        if "keep_or_sell" in settings:
            return write_comparison(cfg, section(settings, "keep_or_sell"), outputs)

        try:
            positions_table, allocation_table, status, details = _evaluate(settings)
        except (OSError, KeyError, ValueError, TypeError, yaml.YAMLError) as exc:
            reason = str(exc)
            if not reason.startswith("not available"):
                reason = "not available: missing or invalid portfolio input"
            status, details = "FAIL", {"reasons": [reason]}
            # Replace any earlier successful outputs, including on repeat runs.
            positions_table = allocation_table = pd.DataFrame({"status": [reason]})

        positions_file = output_path(outputs["positions_csv"])
        allocation_file = output_path(outputs["allocation_csv"])
        # lineterminator is pinned to LF so the emitted bytes are identical on
        # every platform. pandas writes through a text-mode handle, so Windows
        # would otherwise translate \n to \r\n, changing each file's sha256 and
        # size -- and these files feed the workflow_api result_hash, which is
        # contractually a cross-platform determinism value. See assethold#85.
        positions_table.to_csv(positions_file, index=False, lineterminator="\n")
        allocation_table.to_csv(allocation_file, index=False, lineterminator="\n")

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
