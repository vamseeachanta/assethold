"""Regenerate the SYNTHETIC OHLCV cache files in this folder.

The prices are a seeded random walk. They are not market data and do not
describe any real holding; the ticker names only match what the offline smoke
tests ask for. Run: python tests/fixtures/data/synthetic_cache/generate.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
SERIES = {"AAPL": (7, 200.0, 0.0006, 0.016), "VOO": (11, 500.0, 0.0004, 0.010)}


def main() -> None:
    dates = pd.bdate_range("2025-01-02", periods=260)
    for ticker, (seed, start, drift, vol) in SERIES.items():
        rng = np.random.default_rng(seed)
        close = start * np.exp(np.cumsum(rng.normal(drift, vol, len(dates))))
        open_ = close * (1 + rng.normal(0, vol / 4, len(dates)))
        high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, vol / 3, len(dates))))
        low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, vol / 3, len(dates))))
        volume = rng.integers(1_000_000, 5_000_000, len(dates))
        df = pd.DataFrame(
            {"date": dates.strftime("%Y-%m-%d"), "open": open_.round(4), "high": high.round(4),
             "low": low.round(4), "close": close.round(4), "volume": volume}
        )
        df.to_csv(HERE / f"{ticker}_ohlcv.csv", index=False)


if __name__ == "__main__":
    main()
