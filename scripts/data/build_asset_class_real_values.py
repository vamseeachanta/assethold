#!/usr/bin/env python3
"""Rebuild the asset-class real-value tables in data/derived/asset_classes/ (issue #43).

Reads ``spec.yml`` there, fetches each series through the provider its
``provider`` key names (``bls``, ``fhfa`` or ``fedh15``, the original publishers, from
``assethold.modules.public_data``, issue #42), and writes ``<asset_class>.csv``
and ``<asset_class>.json`` beside it. This makes network calls; tests do not
run it.

    python scripts/data/build_asset_class_real_values.py [--spec PATH] [--out DIR]
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from assethold.modules.asset_classes import SpecRoutedProvider, build_asset_class, write_table

DEFAULT_DIR = ROOT / "data" / "derived" / "asset_classes"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--spec", type=Path, default=DEFAULT_DIR / "spec.yml")
    ap.add_argument("--out", type=Path, default=DEFAULT_DIR)
    args = ap.parse_args(argv)
    try:
        from assethold.modules.public_data import (
            BlsSeriesProvider,
            FedH15SeriesProvider,
            FhfaHpiSeriesProvider,
        )
    except ImportError:
        print("assethold.modules.public_data is missing (issue #42)", file=sys.stderr)
        return 2
    spec = yaml.safe_load(args.spec.read_text())
    # FHFA's all-transactions index starts in 1975; CPI-U is fetched from then.
    providers = {
        "bls": BlsSeriesProvider(first_year=1975),
        "fhfa": FhfaHpiSeriesProvider(),
        "fedh15": FedH15SeriesProvider(),
    }
    today = dt.datetime.now(dt.UTC).date().isoformat()
    for entry in spec["asset_classes"]:
        provider = SpecRoutedProvider(entry, providers)
        table, sidecar = build_asset_class(entry, provider, retrieval_date=today)
        csv_path, _ = write_table(table, sidecar, args.out, entry["asset_class"])
        print(f"{entry['asset_class']}: {len(table)} rows -> {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
