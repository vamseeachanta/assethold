"""
Daily strategy report generator.

Produces a Markdown report with two sections:
  1. Per-account — each Fidelity account on its own table
  2. Combined portfolio — all accounts merged, with final signals

"""

from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path
from typing import NamedTuple, Optional

import pandas as pd

from assethold.analysis.daily_strategy.fetcher import MarketSnapshot
from assethold.analysis.daily_strategy.history import SignalChange
from assethold.analysis.daily_strategy.loader import Position
from assethold.analysis.daily_strategy.signals import (
    DISCLOSURE, METHOD, SIGNAL_ORDER, UNAVAILABLE, PositionSignal, PriceInputs,
    account_signals, portfolio_total, price_inputs,
)
from assethold.portfolio.sector_tracker import SectorBreakdown, RebalancingSuggestion


class ScoredRow(NamedTuple):
    """A report row with the quote and all inputs needed to display a score."""

    position: Position
    snapshot: MarketSnapshot
    inputs: PriceInputs
    score: float
    signal: str
    rationale: list[str]
    weight_status: str


def report_rows(signals: list[PositionSignal]) -> tuple[list[ScoredRow], list[str]]:
    """Separate complete price rows from explanations shared by all three reports."""
    rows = []
    unavailable = []
    for sig in signals:
        snap = sig.snapshot
        weight = sig.weight_status
        if sig.score is None or not sig.position.tradeable:
            reason = ", ".join(sig.rationale) or "missing score"
        elif snap is None:
            reason = "missing price snapshot"
            weight = UNAVAILABLE
        else:
            inputs = price_inputs(snap)
            if isinstance(inputs, PriceInputs):
                rows.append(
                    ScoredRow(
                        sig.position, snap, inputs, sig.score, sig.signal, sig.rationale, weight
                    )
                )
                continue
            reason = inputs
        unavailable.append(
            f"{sig.position.ticker} — not available ({reason}). Weight rule — {weight}"
        )
    return rows, unavailable


def format_total(value: float | None) -> str:
    return f"${value:,.2f}" if value else "not available (missing prices or holdings)"


def format_weight(value: float, total: float | None) -> str:
    return f"{value / total:.1%}" if total else "not available (missing portfolio value)"


class DailyStrategyReport:
    """Render a list of PositionSignals into a Markdown report."""

    def __init__(self, output_dir: Optional[Path] = None):
        """
        Args:
            output_dir: Directory where the report file is written.
                        Defaults to <repo-root>/reports/daily-strategy/.
        """
        if output_dir is None:
            # report.py -> daily_strategy/ -> analysis/ -> assethold-pkg/
            # -> src/ -> repo-root/
            output_dir = Path(__file__).parents[4] / "reports" / "daily-strategy"
        self.output_dir = Path(output_dir)

    def render(
        self,
        signals: list[PositionSignal],
        report_date: Optional[datetime] = None,
        changes: Optional[list[SignalChange]] = None,
        sector_breakdown: Optional[SectorBreakdown] = None,
        sector_suggestions: Optional[list[RebalancingSuggestion]] = None,
        risk_metrics: Optional[dict] = None,
        fundamentals_df: Optional[pd.DataFrame] = None,
        cash: float = 0.0,
    ) -> str:
        """
        Render the full report as a Markdown string.

        Args:
            signals:            Scored positions (all accounts).
            report_date:        Date to stamp on the report (default: today).
            changes:            Signal changes vs prior day from HistoryStore.changes().
                                When provided, a "Changes Today" section is prepended.
            sector_breakdown:   Optional sector exposure breakdown to append.
            sector_suggestions: Legacy argument. Action suggestions are omitted.
            risk_metrics:       Optional dict mapping ticker -> position_risk() output.
                                When provided, a "Risk Metrics" section is appended.
            fundamentals_df:    Optional DataFrame from FundamentalsScorer /
                                SectorPeerRanker.  When provided, a
                                "Fundamentals Scoring" section is appended.

        Returns:
            Markdown string.
        """
        date = report_date or datetime.today()
        date_str = date.strftime("%Y-%m-%d")
        tradeable, unavailable = report_rows(signals)
        total_value = portfolio_total(signals, cash)

        lines: list[str] = []
        lines.append(f"# Daily Portfolio Strategy — {date_str}")
        lines.append("")
        lines.append(DISCLOSURE)
        lines.extend(f"- {note}" for note in unavailable)
        lines.append("")
        lines.append(f"**Combined portfolio value:** {format_total(total_value)}  ")
        if cash:
            lines.append(f"**Cash:** ${cash:,.2f}  ")
        lines.append(f"**Positions analysed:** {len(tradeable)}  ")
        lines.append(f"**Generated:** {date.strftime('%Y-%m-%d %H:%M')}")
        lines.append("")
        lines.append("---")
        lines.append("")

        # -- Signal changes vs prior day ------------------------------------
        if changes is not None:
            lines.append("## Changes Today")
            lines.append("")
            if changes:
                for change in changes:
                    lines.append(f"- {change.format()}")
            elif unavailable:
                lines.append("Changes not available for positions with missing scores.")
            else:
                lines.append("*No signal changes since last run.*")
            lines.append("")
            lines.append("---")
            lines.append("")

        # -- Per-account sections -------------------------------------------
        by_account = account_signals(signals)

        lines.append("## Per-Account View")
        lines.append("")

        for account, acct_signals in sorted(by_account.items()):
            lines.append(f"### {account}")
            lines.append("")
            lines.extend(self._account_table(acct_signals))
            lines.append("")

        # -- Combined portfolio section -------------------------------------
        lines.append("---")
        lines.append("")
        lines.append("## Combined Portfolio")
        lines.append("")
        lines.extend(self._combined_table(tradeable, total_value))
        lines.append("")

        # -- Detailed rationale ---------------------------------------------
        lines.append("---")
        lines.append("")
        lines.append("## Signal Details")
        lines.append("")
        seen_tickers: set[str] = set()
        sorted_tradeable = sorted(tradeable, key=lambda s: SIGNAL_ORDER.get(s.signal, 2))
        for sig in sorted_tradeable:
            if sig.position.ticker in seen_tickers:
                continue
            seen_tickers.add(sig.position.ticker)
            lines.extend(self._signal_detail(sig, total_value))
            lines.append("")

        # -- Sector exposure ------------------------------------------------
        if sector_breakdown is not None:
            from assethold.portfolio.sector_tracker import SectorTracker
            lines.append("---")
            lines.append("")
            st = SectorTracker()
            lines.append(st.render_sector_section(sector_breakdown))

        # -- Risk metrics section -------------------------------------------
        if risk_metrics:
            lines.append("---")
            lines.append("")
            lines.extend(self._risk_metrics_section(risk_metrics))

        # -- Fundamentals scoring section -----------------------------------
        if fundamentals_df is not None and not fundamentals_df.empty:
            lines.append("---")
            lines.append("")
            lines.extend(self._fundamentals_section(fundamentals_df))

        # -- Methodology footer ---------------------------------------------
        lines.append("---")
        lines.append("")
        lines.append("## Methodology")
        lines.append("")
        lines.append(METHOD)
        lines.append("")
        lines.append(
            "*Market data from Yahoo Finance (yfinance). Prices and ratios are delayed. "
            "This report is for informational purposes only, not financial advice.*"
        )
        lines.append("")

        return "\n".join(lines)

    def write(
        self,
        signals: list[PositionSignal],
        report_date: Optional[datetime] = None,
        changes: Optional[list[SignalChange]] = None,
        sector_breakdown: Optional[SectorBreakdown] = None,
        sector_suggestions: Optional[list[RebalancingSuggestion]] = None,
        risk_metrics: Optional[dict] = None,
        fundamentals_df: Optional[pd.DataFrame] = None,
        cash: float = 0.0,
    ) -> Path:
        """
        Render and write the report to disk.

        Returns:
            Path to the written report file.
        """
        date = report_date or datetime.today()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        filename = date.strftime("%Y-%m-%d") + ".md"
        path = self.output_dir / filename
        path.write_text(
            self.render(
                signals,
                report_date=date,
                changes=changes,
                sector_breakdown=sector_breakdown,
                sector_suggestions=sector_suggestions,
                risk_metrics=risk_metrics,
                fundamentals_df=fundamentals_df,
                cash=cash,
            )
        )
        return path

    def print_summary(self, signals: list[PositionSignal], total_value: float | None) -> None:
        """Print scored and unavailable rows, including separate limits."""
        if any(
            s.position.tradeable and s.position.shares > 0 and s.snapshot is None
            for s in signals
        ):
            total_value = None
        rows, unavailable = report_rows(signals)
        print(DISCLOSURE)
        print("Ticker   Recent price level       Score   Price   RSI   Weight   Weight rule")
        for sig in sorted(rows, key=lambda s: SIGNAL_ORDER.get(s.signal, 5)):
            price = sig.snapshot.current_price
            weight = format_weight(sig.position.shares * price, total_value)
            print(
                f"{sig.position.ticker:<8} {sig.signal:<24} {sig.score:+.3f} "
                f"${price:>7.2f} {sig.inputs.rsi:>5.1f} {weight}   {sig.weight_status}"
            )
        for note in unavailable:
            print(note)
        print(f"Total: {format_total(total_value)}")

    def _account_table(self, signals: list[PositionSignal]) -> list[str]:
        rows = sorted(signals, key=lambda s: SIGNAL_ORDER.get(s.signal, 2))
        lines = [
            "| Ticker | Shares | Current Price | Value | Signal |",
            "|--------|-------:|-------------:|------:|--------|",
        ]
        for sig in rows:
            pos = sig.position
            if sig.snapshot is not None:
                price = f"${sig.snapshot.current_price:,.2f}"
                value = f"${pos.shares * sig.snapshot.current_price:,.2f}"
            else:
                price = value = UNAVAILABLE
            lines.append(
                f"| {pos.ticker} | {pos.shares:.3f} | {price} | {value} "
                f"| {sig.signal if sig.snapshot is not None else UNAVAILABLE} |"
            )
        return lines

    def _combined_table(
        self, tradeable: list[ScoredRow], total_value: float | None
    ) -> list[str]:
        # Merge by ticker: sum shares across accounts
        by_ticker: dict[str, tuple[ScoredRow, float]] = {}
        for sig in tradeable:
            t = sig.position.ticker
            first, shares = by_ticker.get(t, (sig, 0.0))
            by_ticker[t] = first, shares + sig.position.shares

        sorted_tickers = sorted(by_ticker.values(), key=lambda row: SIGNAL_ORDER.get(row[0].signal, 2))

        lines = [
            "| Ticker | Total Shares | Price | Market Value | Weight | Score | Price label | Weight rule | Insider |",
            "|--------|-------------:|------:|-------------:|-------:|------:|--------|---------|---------|",
        ]
        for sig, shares in sorted_tickers:
            ticker = sig.position.ticker
            snap = sig.snapshot
            price = snap.current_price
            value = shares * price
            weight = format_weight(value, total_value)
            insider = getattr(snap, "insider_trend", None)
            insider_cell = "N/A"
            if insider is not None:
                iicon = {"BULLISH": "▲", "BEARISH": "▼", "MIXED": "↔", "NEUTRAL": "—",
                         "N/A": "—"}.get(insider.trend, "")
                insider_cell = f"{insider.trend} {iicon}"
            lines.append(
                f"| {ticker} | {shares:.3f} | ${price:,.2f} | ${value:,.2f} "
                f"| {weight} | {sig.score:+.3f} | {sig.signal} | {sig.weight_status} | {insider_cell} |"
            )
        return lines

    def _signal_detail(self, sig: ScoredRow, total_value: float | None) -> list[str]:
        snap = sig.snapshot
        pos = sig.position
        value = pos.shares * snap.current_price
        weight = format_weight(value, total_value)

        lines = [
            f"### {pos.ticker} — {sig.signal}",
            "",
            f"**Score:** {sig.score:+.3f} | "
            f"**Price:** ${snap.current_price:,.2f} | "
            f"**Portfolio weight:** {weight} | Weight rule — {sig.weight_status}",
            "",
            f"52-week: low ${snap.week52_low:,.2f} / high ${snap.week52_high:,.2f} "
            f"(currently {sig.inputs.range_pct:.0f}% of range)",
        ]
        lines.append(
            f"RSI-14: {sig.inputs.rsi:.1f} | SMA-50: ${sig.inputs.sma_50:,.2f} | "
            f"SMA-200: ${sig.inputs.sma_200:,.2f}"
        )

        lines.append("")
        lines.append("**Key drivers:**")
        for note in sig.rationale:
            lines.append(f"- {note}")

        if pos.avg_cost_basis:
            gain_pct = (snap.current_price - pos.avg_cost_basis) / pos.avg_cost_basis * 100
            lines.append(
                f"- Avg cost basis: ${pos.avg_cost_basis:,.2f} "
                f"({'gain' if gain_pct >= 0 else 'loss'}: {gain_pct:+.1f}%)"
            )

        insider = getattr(snap, "insider_trend", None)
        if insider is not None:
            icon = {"BULLISH": "▲", "BEARISH": "▼", "MIXED": "↔", "NEUTRAL": "—"}.get(
                insider.trend, ""
            )
            lines.append("")
            lines.append(
                f"**Insider trend (90d):** {insider.trend} {icon} — {insider.summary}"
            )
            if insider.buys_90d > 0 or insider.sells_90d > 0:
                lines.append(
                    f"  - Open-market buys: {insider.buys_90d} | "
                    f"Sells: {insider.sells_90d} | "
                    f"Net shares: {insider.net_shares_90d:+,.0f}"
                )

        return lines

    def _fundamentals_section(self, df: pd.DataFrame) -> list[str]:
        """Render fundamentals DataFrame as a Markdown section.

        Args:
            df: Scored and ranked holdings DataFrame from FundamentalsScorer /
                SectorPeerRanker.

        Returns:
            List of Markdown lines for the Fundamentals Scoring section.
        """
        lines: list[str] = ["## Fundamentals Scoring", ""]
        lines.append(
            "Value scoring (P/E, P/B, EV/EBITDA) with sector-peer percentile ranks. "
            "Composite: P/E × 0.35 + P/B × 0.35 + EV/EBITDA × 0.30 (higher = more value)."
        )
        lines.append("")

        col_map = {
            "ticker": "Ticker",
            "sector": "Sector",
            "pe": "P/E",
            "pe_pct": "P/E %ile",
            "pb": "P/B",
            "pb_pct": "P/B %ile",
            "ev_ebitda": "EV/EBITDA",
            "ev_ebitda_pct": "EV %ile",
            "score": "Score",
            "deep_value": "Deep Value",
        }
        visible = [c for c in col_map if c in df.columns]
        if not visible:
            lines.append("*No fundamentals data available.*")
            lines.append("")
            return lines

        header = "| " + " | ".join(col_map[c] for c in visible) + " |"
        sep = "| " + " | ".join("---" for _ in visible) + " |"
        lines.append(header)
        lines.append(sep)

        for _, row in df.iterrows():
            cells = []
            for c in visible:
                val = row.get(c)
                if val is None or (isinstance(val, float) and pd.isna(val)):
                    cells.append("N/A")
                elif c == "deep_value":
                    cells.append("YES" if val is True else ("" if val is False else "N/A"))
                elif c in ("score", "pe", "pb", "ev_ebitda"):
                    cells.append(f"{val:.2f}" if isinstance(val, float) else str(val))
                elif c in ("pe_pct", "pb_pct", "ev_ebitda_pct"):
                    cells.append(f"{val:.0f}%" if isinstance(val, float) else str(val))
                else:
                    cells.append(str(val))
            lines.append("| " + " | ".join(cells) + " |")

        lines.append("")
        deep_mask = df.get("deep_value", pd.Series(dtype=object)) == True  # noqa: E712
        deep_value_rows = df[deep_mask]
        if not deep_value_rows.empty:
            tickers = ", ".join(deep_value_rows["ticker"].tolist())
            lines.append(
                f"**Top quintile by sector value score:** {tickers}"
            )
            lines.append("")

        return lines

    def _risk_metrics_section(self, risk_metrics: dict) -> list[str]:
        """Render a Markdown risk metrics table for all tickers in risk_metrics.

        Args:
            risk_metrics: Dict mapping ticker -> position_risk() output dict.

        Returns:
            List of Markdown lines for the Risk Metrics section.
        """
        lines = [
            "## Risk Metrics",
            "",
            "| Ticker | VaR 95% | VaR 99% | CVaR 95% | CVaR 99% | "
            "Sharpe | Sortino | Max DD | Calmar |",
            "|--------|--------:|--------:|---------:|---------:|"
            "-------:|--------:|-------:|-------:|",
        ]
        for ticker, m in sorted(risk_metrics.items()):
            calmar_val = m.get("calmar", float("nan"))
            calmar_str = (
                "N/A" if math.isnan(calmar_val)
                else f"{calmar_val:>7.2f}"
            )
            dd = m.get("max_drawdown", 0.0)
            lines.append(
                f"| {ticker} "
                f"| {m['var_95']:>7.4f} "
                f"| {m['var_99']:>7.4f} "
                f"| {m['cvar_95']:>8.4f} "
                f"| {m['cvar_99']:>8.4f} "
                f"| {m['sharpe']:>6.2f} "
                f"| {m['sortino']:>7.2f} "
                f"| {dd:>6.4f} "
                f"| {calmar_str} |"
            )
        lines.append("")
        lines.append(
            "*VaR and CVaR are historical simulation at stated confidence. "
            "Sharpe and Sortino annualised at 252 periods. "
            "Max DD is peak-to-trough drawdown.*"
        )
        lines.append("")
        return lines
