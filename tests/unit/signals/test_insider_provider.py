# SYNTHETIC test fixtures.
"""ABOUTME: Unit tests for the insider-flags provider adapter (#43).
ABOUTME: yfinance-schema rows map to the insider_tracker schema; all values synthetic."""

import json
import os
import time

import pandas as pd

from assethold.analysis.daily_strategy import insider as insider_mod
from assethold.signals.insider_provider import (
    make_insider_flags_provider,
    to_tracker_frame,
)


def _row(owner, shares, start, text="", transaction="", ownership="D"):
    return {
        "Shares": shares,
        "Value": 0,
        "URL": "",
        "Text": text,
        "Insider": owner,
        "Position": "Officer",
        "Transaction": transaction,
        "Start Date": start,
        "Ownership": ownership,
    }


def _write_cache(cache_dir, ticker, rows):
    path = cache_dir / f"{ticker}_insider.json"
    path.write_text(json.dumps(rows))
    now = time.time()
    os.utime(path, (now, now))
    return path


def _no_network(monkeypatch):
    monkeypatch.setattr(
        insider_mod.InsiderFetcher, "_fetch_from_yfinance", lambda self, t: None
    )


def test_large_outlier_is_flagged(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    rows = [
        _row(f"OWNER {i}", 1_000 + i, f"2026-03-{i + 1:02d}T00:00:00.000", text="Sale at price 10.00")
        for i in range(15)
    ]
    rows.append(_row("OWNER X", 500_000, "2026-03-28T00:00:00.000", text="Sale at price 10.00"))
    _write_cache(tmp_path, "TSTA", rows)

    flags = make_insider_flags_provider(cache_dir=tmp_path)("TSTA")

    assert len(flags) == 1
    flag = flags[0]
    assert flag["type"] == "unusual_insider_activity"
    assert flag["owner_name"] == "OWNER X"
    assert flag["shares"] == 500_000
    assert str(flag["transaction_date"]) == "2026-03-28"
    assert "large transaction" in flag["reason"]


def test_ownership_column_is_not_acquired_or_disposed():
    # Ownership D (direct) on a purchase must classify as acquired, not disposed.
    df = pd.DataFrame([
        _row("OWNER A", 100, "2026-03-02T00:00:00.000", text="Purchase at price 5.00", ownership="D"),
        _row("OWNER B", 100, "2026-03-02T00:00:00.000", text="Sale at price 5.00", ownership="I"),
        _row("OWNER C", 100, "2026-03-02T00:00:00.000", transaction="Buy", ownership="D"),
    ])
    out = to_tracker_frame(df)
    assert list(out["acquired_or_disposed"]) == ["A", "D", "A"]
    assert list(out.columns) == ["owner_name", "shares", "transaction_date", "acquired_or_disposed"]


def test_cluster_buying_is_flagged_and_neutral_rows_are_not(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    same_day = "2026-03-05T00:00:00.000"
    buys = [_row(f"BUYER {i}", 200, same_day, text="Purchase at price 5.00") for i in range(3)]
    grants = [_row(f"GRANTEE {i}", 200, "2026-03-06T00:00:00.000",
                   text="Stock Award(Grant) at price 0.00 per share.") for i in range(3)]
    _write_cache(tmp_path, "TSTB", buys + grants)

    flags = make_insider_flags_provider(cache_dir=tmp_path)("TSTB")

    assert [f["owner_name"] for f in flags] == ["multiple"]
    assert "3 insiders" in flags[0]["reason"]
    assert str(flags[0]["transaction_date"]) == "2026-03-05"


def test_no_data_returns_empty_list(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    assert make_insider_flags_provider(cache_dir=tmp_path)("NONE") == []


def test_unrecognised_schema_returns_empty_list(tmp_path, monkeypatch):
    _no_network(monkeypatch)
    path = tmp_path / "TSTC_insider.json"
    path.write_text(json.dumps([{"foo": 1, "bar": 2}]))
    assert make_insider_flags_provider(cache_dir=tmp_path)("TSTC") == []
