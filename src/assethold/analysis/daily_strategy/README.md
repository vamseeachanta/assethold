# daily_strategy

## Purpose

The daily Build/Hold/Trim report for long-term positions. It rebuilds positions from a transaction CSV export, fetches prices and fundamentals, scores each position, records the signals by date, and writes a Markdown and an HTML report. The owner makes every trade; the report places none.

## Entry points

| File | Public names |
|---|---|
| `__main__.py` | `main`: the CLI `python -m assethold.analysis.daily_strategy` |
| `loader.py` | `FidelityLoader.load` (transaction CSV to `Position`), `ComparisonLoader.load_tickers` (synthetic positions for `--compare`) |
| `fetcher.py` | `MarketDataFetcher.fetch` and `fetch_batch`, `MarketSnapshot` |
| `signals.py` | `SignalEngine.score` and `score_batch`, `PositionSignal` |
| `insider.py` | `InsiderFetcher.fetch`, `InsiderTrend` |
| `tax_lots.py` | `TaxLot`, `age_lots`, `almost_long_term_lots`, `select_trim_lots`, `match_sells_fifo`, `realized_report` |
| `history.py` | `HistoryStore` (`record`, `previous`, `changes`), `SignalRecord`, `SignalChange` |
| `report.py` | `DailyStrategyReport` (Markdown: `render`, `write`, `print_summary`) |
| `html_report.py` | `DailyStrategyHtmlReport` (`generate`, `write`) |

## Inputs and outputs

- Configuration: `--config`, else `$ASSETHOLD_DAILY_STRATEGY_CONFIG`, else `config/daily_strategy.yaml` (gitignored), else `config/daily_strategy.example.yaml` (fictional values). The `loader:` block holds the CSV column names and the data directory.
- Transactions: CSV exports read from `loader.data_dir`, else `FIDELITY_DATA_DIR`, else `$ASSETHOLD_PRIVATE_DATA_ROOT/_finance/fidelity`, else `data/private/fidelity` (gitignored). Real exports never enter this repository.
- Outputs: Markdown and HTML reports in `reports/daily-strategy/` (gitignored) unless `--no-write` is given, and the dated signal history.
- Market data needs network access; tests use mocked data.

## Example

```bash
python -m assethold.analysis.daily_strategy --no-write --config config/daily_strategy.example.yaml
python -m assethold.analysis.daily_strategy --compare AAPL,MSFT --no-write
```
