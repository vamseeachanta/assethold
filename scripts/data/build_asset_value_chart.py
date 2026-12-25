#!/usr/bin/env python3
# ABOUTME: Build the asset-value projection table (CSV) and bar chart from a cited input file.
# ABOUTME: General education only (issue #44); the default input is the SYNTHETIC fixture.
"""Usage: python scripts/data/build_asset_value_chart.py [--inputs FILE] [--out-dir DIR]"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from assethold.modules.asset_value import chart, projection

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = ROOT / "tests/modules/asset_value/fixtures/synthetic_inputs.yml"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--inputs", type=Path, default=DEFAULT)
    ap.add_argument("--out-dir", type=Path, default=Path("asset-value-out"))
    args = ap.parse_args()
    spec = projection.load_inputs(args.inputs)
    rows = projection.project(spec)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    with (args.out_dir / "asset_value_projection.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    note = spec.get("source_note") or str(args.inputs)
    chart.write_chart(rows, args.out_dir / "asset_value_chart.png", source_note=note)
    print(f"wrote {len(rows)} rows and the chart to {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
