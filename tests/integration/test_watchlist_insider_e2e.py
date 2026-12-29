# SYNTHETIC test fixtures.
"""ABOUTME: Offline in-process smoke for insider flags through WatchlistRunner (#43).
ABOUTME: Synthetic yfinance-schema cache files in tmp_path; no network."""

import json
import logging
import os
import time
from datetime import date

import pandas as pd

from assethold.analysis.daily_strategy import insider as insider_mod
from assethold.signals.alert_engine import Severity
from assethold.signals.insider_provider import make_insider_flags_provider
from assethold.signals.watchlist import Watchlist
from assethold.signals.watchlist_runner import WatchlistRunner


def _ohlcv_df(rows: int = 60) -> pd.DataFrame:
    dates = pd.date_range("2026-01-01", periods=rows)
    close = [100.0 + i * 0.5 for i in range(rows)]
    return pd.DataFrame({
        "date": dates, "open": [c - 0.5 for c in close], "high": [c + 1.0 for c in close],
        "low": [c - 1.0 for c in close], "close": close, "volume": [1_000_000] * rows,
    })


def _rows(outlier: bool):
    rows = [{"Shares": 1_000 + i, "Insider": f"OWNER {i}", "Text": "Sale at price 10.00",
             "Transaction": "", "Start Date": f"2026-03-{i + 1:02d}T00:00:00.000", "Ownership": "D"}
            for i in range(15)]
    if outlier:
        rows.append({"Shares": 400_000, "Insider": "OWNER X", "Text": "Sale at price 10.00",
                     "Transaction": "", "Start Date": "2026-03-28T00:00:00.000", "Ownership": "D"})
    return rows


def test_two_ticker_run_emits_critical_insider_alert(tmp_path, monkeypatch, caplog):
    cache = tmp_path / "insider"
    cache.mkdir()
    for ticker, outlier in (("TSTA", True), ("TSTB", False)):
        p = cache / f"{ticker}_insider.json"
        p.write_text(json.dumps(_rows(outlier)))
        now = time.time()
        os.utime(p, (now, now))
    yaml_path = tmp_path / "watchlist.yml"
    yaml_path.write_text(
        "stocks:\n"
        "  - {ticker: TSTA, monitoring_frequency: daily}\n"
        "  - {ticker: TSTB, monitoring_frequency: daily}\n"
        "settings: {cache_ttl_hours: 24}\n"
    )
    monkeypatch.setattr(
        "assethold.signals.data_sources.StockDataSource.fetch",
        lambda self, ticker, start_date, end_date, use_cache=True: _ohlcv_df(60),
    )
    monkeypatch.setattr(
        insider_mod.InsiderFetcher, "_fetch_from_yfinance", lambda self, t: None
    )

    with caplog.at_level(logging.WARNING):
        runner = WatchlistRunner(
            watchlist=Watchlist(config_path=yaml_path),
            now=lambda: date(2026, 4, 17),
            cache_dir=tmp_path / "ohlcv",
            insider_flags_provider=make_insider_flags_provider(cache_dir=cache),
        )
        results = runner.run()

    assert not any("insider_flags_provider not set" in r.message for r in caplog.records)
    insider = [a for a in results["TSTA"] if a.event_type == "unusual_insider_activity"]
    assert len(insider) == 1
    assert insider[0].severity == Severity.CRITICAL
    assert not [a for a in results["TSTB"] if a.event_type == "unusual_insider_activity"]
