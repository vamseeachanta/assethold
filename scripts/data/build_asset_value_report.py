#!/usr/bin/env python3
# ABOUTME: Build the asset-class contrast report (Markdown + HTML), its chart and table from a cited input file.
# ABOUTME: General education only (issue #45); the default input is the SYNTHETIC fixture.
"""Usage: python scripts/data/build_asset_value_report.py [--inputs FILE] [--out-dir DIR]"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from assethold.modules.asset_value import chart, projection, report

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = ROOT / "tests/modules/asset_value/fixtures/synthetic_inputs.yml"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--inputs", type=Path, default=DEFAULT)
    ap.add_argument("--out-dir", type=Path, default=Path("asset-value-report"))
    args = ap.parse_args()
    spec = projection.load_inputs(args.inputs)
    rows = projection.project(spec)
    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)
    with (out / "asset_value_projection.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    chart.write_chart(rows, out / "asset_value_chart.png", source_note=spec.get("source_note") or str(args.inputs))
    rep = report.build_report(spec, rows, chart_path="asset_value_chart.png")
    (out / "asset_value_report.md").write_text(rep.markdown)
    (out / "asset_value_report.html").write_text(rep.html)
    print(f"wrote the report, chart and {len(rows)} table rows to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
