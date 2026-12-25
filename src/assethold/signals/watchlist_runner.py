"""ABOUTME: Thin orchestrator that drives market-hours-aware signals across a watchlist.
ABOUTME: Owns a single StockDataSource, runs TrendDetector+AlertEngine per ticker, and
exposes a --intraday/--no-intraday/--lookback-days/--render-charts/--insider-tracking CLI."""

import argparse
import logging
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

from assethold.signals import dashboard
from assethold.signals.alert_engine import AlertEngine, AlertEvent
from assethold.signals.data_sources import StockDataSource
from assethold.signals.insider_tracker import InsiderTracker, parse_form4_xml
from assethold.signals.trend_detector import TrendDetector
from assethold.signals.watchlist import Watchlist

logger = logging.getLogger(__name__)

TransactionsSource = Callable[[str], list[dict[str, Any]]]


def form4_directory_source(directory: Path | str) -> TransactionsSource:
    """Transactions per ticker from Form 4 XML files held on disk.

    Reads ``<directory>/<TICKER>/*.xml`` in name order with
    :func:`parse_form4_xml`. A ticker without a folder has no transactions.
    Fetching filings from SEC EDGAR is outside this function (#22).
    """
    root = Path(directory)

    def source(ticker: str) -> list[dict[str, Any]]:
        folder = root / ticker
        if not folder.is_dir():
            return []
        transactions: list[dict[str, Any]] = []
        for path in sorted(folder.glob("*.xml")):
            transactions.extend(parse_form4_xml(path.read_text(encoding="utf-8")))
        return transactions

    return source


def insider_flags_provider(
    transactions_source: TransactionsSource,
    *,
    tracker: InsiderTracker | None = None,
    std_threshold: float = 3.0,
    cluster_threshold: int = 3,
) -> Callable[[str], list[dict]]:
    """Adapt :class:`InsiderTracker` to ``WatchlistRunner.insider_flags_provider``.

    For a ticker the provider takes its transactions from ``transactions_source``,
    builds the tracker DataFrame and returns the ``flags`` of
    :meth:`InsiderTracker.analyze` (large transactions above
    ``mean + std_threshold * std`` and days with at least ``cluster_threshold``
    distinct buyers).
    """
    tracker = tracker or InsiderTracker()

    def provider(ticker: str) -> list[dict]:
        df = tracker.transactions_to_dataframe(transactions_source(ticker))
        flags: list[dict] = tracker.analyze(
            df, std_threshold=std_threshold, cluster_threshold=cluster_threshold
        )["flags"]
        return flags

    return provider


class WatchlistRunner:
    """Drive market-hours-aware signals analysis across a configured watchlist.

    Plumbs Phase 1's market_hours_aware / intraday_ttl_minutes kwargs through a
    single StockDataSource and runs the trend-detector + alert-engine pipeline
    per ticker. See docs/reports/2026-04-17-issue-39-market-hours-signals-
    consumers-plan.md for the design rationale and adversarial review history.
    """

    def __init__(
        self,
        watchlist: Watchlist,
        market_hours_aware: bool = False,
        intraday_ttl_minutes: int = 15,
        lookback_days: int = 90,
        cache_ttl_hours: int = 24,
        cache_dir: Optional[Path] = None,
        insider_flags_provider: Optional[Callable[[str], list[dict]]] = None,
        render_charts: bool = False,
        charts_output_dir: Optional[Path] = None,
        now: Callable[[], date] = date.today,
    ):
        if render_charts and charts_output_dir is None:
            raise ValueError(
                "render_charts=True requires charts_output_dir to be set"
            )

        self._watchlist = watchlist
        self._lookback_days = lookback_days
        self._render_charts = render_charts
        self._charts_output_dir = charts_output_dir
        self._insider_flags_provider = insider_flags_provider
        self._now = now

        self._source = StockDataSource(
            cache_dir=cache_dir,
            cache_ttl_hours=cache_ttl_hours,
            market_hours_aware=market_hours_aware,
            intraday_ttl_minutes=intraday_ttl_minutes,
        )
        self._detector = TrendDetector()
        self._engine = AlertEngine()

        if insider_flags_provider is None:
            logger.warning(
                "WatchlistRunner: insider_flags_provider not set; "
                "CRITICAL-severity unusual_insider_activity alerts will "
                "not fire for any ticker this run."
            )

    def _date_range(self) -> tuple[str, str]:
        end = self._now()
        start = end - timedelta(days=self._lookback_days)
        return start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")

    def run(self) -> dict[str, list[AlertEvent]]:
        start_date, end_date = self._date_range()
        charts_dir = self._charts_output_dir if self._render_charts else None
        if charts_dir is not None:
            charts_dir.mkdir(parents=True, exist_ok=True)

        results: dict[str, list[AlertEvent]] = {}
        for ticker in self._watchlist.get_tickers():
            df = self._source.fetch(ticker, start_date, end_date)
            if df is None or df.empty:
                results[ticker] = []
                continue

            trend_events = self._detector.analyze(df)
            insider_flags = (
                self._insider_flags_provider(ticker)
                if self._insider_flags_provider is not None
                else []
            )
            alerts = self._engine.build_alerts(ticker, trend_events, insider_flags)
            results[ticker] = alerts

            if charts_dir is not None:
                fig = dashboard.build_price_chart(df, ticker)
                dashboard.save_chart(fig, charts_dir / f"{ticker}.html")

        return results


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="watchlist_runner",
        description=(
            "Run trend detection + alert generation across the configured "
            "watchlist with optional market-hours-aware intraday freshness."
        ),
    )
    parser.add_argument(
        "--intraday",
        action=argparse.BooleanOptionalAction,
        default=None,
        help=(
            "Enable market-hours-aware intraday freshness (sub-15-min TTL "
            "during NYSE regular session). --no-intraday forces off even if "
            "the config enables it."
        ),
    )
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=None,
        help="Days of OHLCV history to fetch per ticker (overrides config).",
    )
    parser.add_argument(
        "--render-charts",
        action="store_true",
        help="Render a per-ticker price chart as HTML. Requires --charts-dir.",
    )
    parser.add_argument(
        "--charts-dir",
        type=str,
        default=None,
        help="Output directory for rendered charts (required with --render-charts).",
    )
    parser.add_argument(
        "--insider-tracking",
        action=argparse.BooleanOptionalAction,
        default=None,
        help=(
            "Flag unusual insider activity from Form 4 filings held under "
            "--form4-dir. --no-insider-tracking forces off even if the config "
            "enables it (settings.insider_tracking)."
        ),
    )
    parser.add_argument(
        "--form4-dir",
        type=str,
        default=None,
        help=(
            "Folder of Form 4 XML files, one sub-folder per ticker "
            "(overrides settings.insider_form4_dir)."
        ),
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = _build_arg_parser().parse_args(argv)

    watchlist = Watchlist()
    config: dict[str, Any] = watchlist.load()
    settings: dict[str, Any] = config.get("settings", {}) or {}

    if args.intraday is not None:
        market_hours_aware = bool(args.intraday)
    else:
        market_hours_aware = bool(settings.get("market_hours_aware", False))

    if market_hours_aware:
        from assethold.utils.market_hours import is_market_open, next_open

        if not is_market_open():
            print(
                f"--intraday requires NYSE regular session open. "
                f"Next open: {next_open()}",
                file=sys.stderr,
            )
            print(
                "Note: --intraday is a wall-clock pre-flight; it is "
                "independent of --lookback-days, which controls the "
                "historical date range.",
                file=sys.stderr,
            )
            return 1

    if args.render_charts and args.charts_dir is None:
        print(
            "--render-charts requires --charts-dir PATH",
            file=sys.stderr,
        )
        return 2

    if args.insider_tracking is not None:
        insider_tracking = bool(args.insider_tracking)
    else:
        insider_tracking = bool(settings.get("insider_tracking", False))
    provider = None
    if insider_tracking:
        form4_dir = args.form4_dir or settings.get("insider_form4_dir")
        if not form4_dir:
            print(
                "--insider-tracking requires --form4-dir PATH "
                "(or settings.insider_form4_dir)",
                file=sys.stderr,
            )
            return 2
        provider = insider_flags_provider(form4_directory_source(form4_dir))

    runner = WatchlistRunner(
        watchlist=watchlist,
        market_hours_aware=market_hours_aware,
        intraday_ttl_minutes=int(settings.get("intraday_ttl_minutes", 15)),
        lookback_days=(
            int(args.lookback_days)
            if args.lookback_days is not None
            else int(settings.get("lookback_days", 90))
        ),
        cache_ttl_hours=int(settings.get("cache_ttl_hours", 24)),
        render_charts=args.render_charts,
        charts_output_dir=(
            Path(args.charts_dir) if args.charts_dir else None
        ),
        insider_flags_provider=provider,
    )
    results = runner.run()
    _print_summary(results)
    return 0


def _print_summary(results: dict[str, list[AlertEvent]]) -> None:
    for ticker, alerts in sorted(results.items()):
        print(f"{ticker}: {len(alerts)} alert(s)")


if __name__ == "__main__":
    sys.exit(main())
