from __future__ import annotations

from pathlib import Path

from assethold.modules.workflow_io import (
    output_path,
    record_outputs,
    section,
    write_summary,
)
from assethold.portfolio.allocation import (
    AllocationRow,
    allocation_to_dataframe,
    compute_allocation,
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

    FAIL when the target weights do not sum to 1 or no position is priced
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
        fail_reasons.append("no priced position: allocation is empty")

    drift_reasons = [
        f"{row.symbol} drifts {row.delta_pct} pct points from target (tolerance {tolerance})"
        for row in allocation
        if abs(row.delta_pct) > tolerance
    ]
    details = {
        "max_abs_drift_pct": max((abs(r.delta_pct) for r in allocation), default=None),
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

        prices = {
            symbol: float(price)
            for symbol, price in settings.get("prices", {}).items()
        }
        trim_pct = float(config.get("trim_rules", {}).get("threshold_pct", 5.0))
        allocation = compute_allocation(
            positions,
            config.get("target_allocation", {}),
            prices=prices,
            trim_threshold_pct=trim_pct,
        )

        positions_file = output_path(outputs["positions_csv"])
        allocation_file = output_path(outputs["allocation_csv"])
        # lineterminator is pinned to LF so the emitted bytes are identical on
        # every platform. pandas writes through a text-mode handle, so Windows
        # would otherwise translate \n to \r\n, changing each file's sha256 and
        # size -- and these files feed the workflow_api result_hash, which is
        # contractually a cross-platform determinism value. See assethold#85.
        positions_to_dataframe(positions).to_csv(
            positions_file, index=False, lineterminator="\n"
        )
        allocation_to_dataframe(allocation).to_csv(
            allocation_file, index=False, lineterminator="\n"
        )

        status, details = screen(
            allocation, config.get("target_allocation", {}), settings.get("screening")
        )
        summary_path = outputs.get("summary_json") or str(
            Path(outputs["allocation_csv"]).parent / "summary.json"
        )
        summary_file = write_summary(summary_path, screening_status=status, details=details)

        return record_outputs(
            cfg, "portfolio", [positions_file, allocation_file, summary_file]
        )
