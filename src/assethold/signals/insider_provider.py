"""ABOUTME: Insider-flags provider for WatchlistRunner (#43).
ABOUTME: ticker -> cached/yfinance insider rows -> insider_tracker flags.

``WatchlistRunner.insider_flags_provider`` expects ``Callable[[str], list[dict]]``.
``insider_tracker.flag_unusual_activity`` takes a DataFrame with the columns
``owner_name``, ``shares``, ``transaction_date`` and ``acquired_or_disposed``,
so this module adapts the yfinance insider schema to it:

* ``Insider`` -> ``owner_name``; ``Shares`` -> ``shares`` (numeric, NaN rows dropped);
* ``Start Date`` -> ``transaction_date`` (a ``datetime.date``);
* ``acquired_or_disposed`` from the ``Transaction`` text, falling back to ``Text``:
  buy/purchase -> ``"A"``, sell/sale -> ``"D"``; anything else (grants, awards,
  option exercises, gifts) -> ``""``. Neutral rows stay in the large-transaction
  statistics, which run over all rows, but never count as cluster buys.

The yfinance ``Ownership`` column is direct/indirect (D/I) ownership, not
acquired/disposed, and is deliberately ignored.

Any acquisition failure (no cache, yfinance absent or failing, unrecognised
schema) returns ``[]`` for that ticker: a provider error never stops the run.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable, Optional

import pandas as pd

from assethold.analysis.daily_strategy.insider import (
    _BUY_TYPES,
    _SELL_TYPES,
    InsiderFetcher,
)
from assethold.signals.insider_tracker import flag_unusual_activity

logger = logging.getLogger(__name__)

_DEFAULT_CACHE_DIR = Path(__file__).parents[3] / "data" / "stocks" / "cache"
_TRACKER_COLUMNS = ["owner_name", "shares", "transaction_date", "acquired_or_disposed"]


def _classify(transaction: Any, text: Any) -> str:
    for raw in (transaction, text):
        value = "" if raw is None or (isinstance(raw, float) and pd.isna(raw)) else str(raw)
        lowered = value.lower().strip()
        if not lowered:
            continue
        if any(k in lowered for k in _BUY_TYPES):
            return "A"
        if any(k in lowered for k in _SELL_TYPES):
            return "D"
        return ""
    return ""


def to_tracker_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Map a yfinance insider-transactions frame to the insider_tracker schema.

    Raises KeyError when ``Insider``, ``Shares`` or ``Start Date`` is missing.
    """
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    for col in ("Insider", "Shares", "Start Date"):
        if col not in df.columns:
            raise KeyError(f"insider frame has no {col!r} column")
    transaction = df["Transaction"] if "Transaction" in df.columns else pd.Series("", index=df.index)
    text = df["Text"] if "Text" in df.columns else pd.Series("", index=df.index)
    out = pd.DataFrame({
        "owner_name": df["Insider"].astype(str),
        "shares": pd.to_numeric(df["Shares"], errors="coerce"),
        "transaction_date": pd.to_datetime(df["Start Date"], errors="coerce"),
        "acquired_or_disposed": [_classify(t, x) for t, x in zip(transaction, text)],
    })
    out = out.dropna(subset=["shares", "transaction_date"]).reset_index(drop=True)
    out["transaction_date"] = out["transaction_date"].dt.date
    return out[_TRACKER_COLUMNS]


def make_insider_flags_provider(
    cache_dir: Optional[Path] = None,
    cache_ttl_hours: int = 24,
    std_threshold: float = 3.0,
    cluster_threshold: int = 3,
) -> Callable[[str], list[dict]]:
    """Return a ``ticker -> list[flag dict]`` provider for WatchlistRunner."""
    fetcher = InsiderFetcher(
        cache_dir=cache_dir if cache_dir is not None else _DEFAULT_CACHE_DIR,
        cache_ttl_hours=cache_ttl_hours,
    )

    def provider(ticker: str) -> list[dict]:
        try:
            raw = fetcher.get_transactions(ticker)
            if raw is None or raw.empty:
                logger.info("insider provider: no insider data for %s", ticker)
                return []
            frame = to_tracker_frame(raw)
            if frame.empty:
                return []
            return flag_unusual_activity(
                frame, std_threshold=std_threshold, cluster_threshold=cluster_threshold
            )
        except Exception as exc:  # a provider failure must not stop the run
            logger.info("insider provider: %s skipped (%s)", ticker, exc)
            return []

    return provider
