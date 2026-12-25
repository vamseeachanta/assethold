"""ABOUTME: Insider tracker wired into WatchlistRunner as its insider_flags_provider (#22).
ABOUTME: SYNTHETIC Form 4 filings on disk; no network, synthetic tickers and owners."""

import logging
from datetime import date
from typing import ClassVar

import pandas as pd
import pytest

from assethold.signals.alert_engine import Severity
from assethold.signals.watchlist import Watchlist
from assethold.signals.watchlist_runner import (
    WatchlistRunner,
    form4_directory_source,
    insider_flags_provider,
    main,
)


def _form4(ticker: str, owner: str, day: str, shares: int, code: str = "A") -> str:
    """One SYNTHETIC Form 4 filing with a single non-derivative transaction."""
    return f"""<?xml version="1.0"?>
<ownershipDocument>
  <issuer><issuerTradingSymbol>{ticker}</issuerTradingSymbol></issuer>
  <reportingOwner>
    <reportingOwnerId><rptOwnerName>{owner}</rptOwnerName></reportingOwnerId>
    <reportingOwnerRelationship><isDirector>1</isDirector></reportingOwnerRelationship>
  </reportingOwner>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <transactionDate><value>{day}</value></transactionDate>
      <transactionAmounts>
        <transactionShares><value>{shares}</value></transactionShares>
        <transactionPricePerShare><value>10.00</value></transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>{code}</value></transactionAcquiredDisposedCode>
      </transactionAmounts>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
</ownershipDocument>"""


@pytest.fixture
def form4_dir(tmp_path):
    """SYNA: three insiders buy on one day (a cluster). SYNB: one sale only."""
    root = tmp_path / "form4"
    syna = root / "SYNA"
    syna.mkdir(parents=True)
    for index, owner in enumerate(["Owner One", "Owner Two", "Owner Three"]):
        (syna / f"{index}.xml").write_text(_form4("SYNA", owner, "2026-04-10", 1000))
    synb = root / "SYNB"
    synb.mkdir()
    (synb / "0.xml").write_text(_form4("SYNB", "Owner Four", "2026-04-10", 500, "D"))
    return root


@pytest.fixture
def watchlist_yaml(tmp_path):
    path = tmp_path / "watchlist.yml"
    path.write_text(
        """
stocks:
  - ticker: SYNA
    monitoring_frequency: daily
  - ticker: SYNB
    monitoring_frequency: daily

settings:
  cache_ttl_hours: 24
  market_hours_aware: false
  lookback_days: 90
""".strip()
    )
    return path


def _ohlcv(rows: int = 60) -> pd.DataFrame:
    close = [100.0 + i * 0.5 for i in range(rows)]
    return pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=rows),
            "open": [c - 0.5 for c in close],
            "high": [c + 1.0 for c in close],
            "low": [c - 1.0 for c in close],
            "close": close,
            "volume": [1_000_000] * rows,
        }
    )


def test_directory_source_reads_each_ticker_folder(form4_dir):
    source = form4_directory_source(form4_dir)
    syna = source("SYNA")
    assert len(syna) == 3
    assert {t["owner_name"] for t in syna} == {"Owner One", "Owner Two", "Owner Three"}
    assert {t["transaction_date"] for t in syna} == {date(2026, 4, 10)}
    assert source("NOPE") == []


def test_provider_flags_cluster_buying(form4_dir):
    provider = insider_flags_provider(form4_directory_source(form4_dir))
    flags = provider("SYNA")
    assert [f["type"] for f in flags] == ["unusual_insider_activity"]
    assert flags[0]["shares"] == 3000
    assert "3 insiders" in flags[0]["reason"]
    assert provider("SYNB") == []


def test_runner_raises_critical_insider_alert_end_to_end(
    watchlist_yaml, form4_dir, tmp_path, monkeypatch, caplog
):
    monkeypatch.setattr(
        "assethold.signals.data_sources.StockDataSource.fetch",
        lambda self, ticker, start_date, end_date, use_cache=True: _ohlcv(),
    )
    with caplog.at_level(logging.WARNING, logger="assethold.signals.watchlist_runner"):
        runner = WatchlistRunner(
            watchlist=Watchlist(config_path=watchlist_yaml),
            cache_dir=tmp_path / "cache",
            insider_flags_provider=insider_flags_provider(form4_directory_source(form4_dir)),
            now=lambda: date(2026, 4, 17),
        )
    assert "insider_flags_provider not set" not in caplog.text
    results = runner.run()
    syna = [a for a in results["SYNA"] if a.event_type == "unusual_insider_activity"]
    assert len(syna) == 1
    assert syna[0].severity is Severity.CRITICAL
    assert not [a for a in results["SYNB"] if a.event_type == "unusual_insider_activity"]


class _StubRunner:
    captured: ClassVar[dict] = {}

    def __init__(self, **kwargs):
        type(self).captured = kwargs

    def run(self):
        return {}


@pytest.fixture
def cli(watchlist_yaml, monkeypatch):
    def fake_init(self, config_path=None):
        self.config_path = watchlist_yaml
        self._data = None

    monkeypatch.setattr(Watchlist, "__init__", fake_init)
    monkeypatch.setattr("assethold.signals.watchlist_runner.WatchlistRunner", _StubRunner)
    _StubRunner.captured = {}
    return watchlist_yaml


def _enable_in_config(path, form4_dir):
    path.write_text(
        path.read_text()
        + f"\n  insider_tracking: true\n  insider_form4_dir: {form4_dir}\n"
    )


def test_cli_default_leaves_provider_unset(cli):
    assert main([]) == 0
    assert _StubRunner.captured["insider_flags_provider"] is None


def test_cli_flag_with_directory_sets_provider(cli, form4_dir):
    assert main(["--insider-tracking", "--form4-dir", str(form4_dir)]) == 0
    provider = _StubRunner.captured["insider_flags_provider"]
    assert provider is not None
    assert len(provider("SYNA")) == 1


def test_cli_config_enables_provider(cli, form4_dir):
    _enable_in_config(cli, form4_dir)
    assert main([]) == 0
    assert _StubRunner.captured["insider_flags_provider"] is not None


def test_cli_no_insider_tracking_overrides_config(cli, form4_dir):
    _enable_in_config(cli, form4_dir)
    assert main(["--no-insider-tracking"]) == 0
    assert _StubRunner.captured["insider_flags_provider"] is None


def test_cli_insider_tracking_without_directory_exits_2(cli, capsys):
    assert main(["--insider-tracking"]) == 2
    assert "--form4-dir" in capsys.readouterr().err
