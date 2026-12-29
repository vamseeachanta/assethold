# daily_strategy

## Purpose

The daily report describes recent price levels and checks target and maximum weights separately. **No forecasting value has been shown for these price labels.** The report reads transaction exports, fetches market data and records available labels by date. Old history labels are translated on read. Legacy position modes do not change the price score.

## Entry points

| File | Public names |
|---|---|
| `__main__.py` | `main`: the CLI `python -m assethold.analysis.daily_strategy` |
| `loader.py` | `FidelityLoader.load` (transaction CSV to `Position`), `ComparisonLoader.load_tickers` (synthetic positions for `--compare`) |
| `fetcher.py` | `MarketDataFetcher.fetch` and `fetch_batch`, `MarketSnapshot` |
| `backtest.py` | `replay` returns a `Replay` with daily observations, summaries and cost comparisons |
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
- The live CLI accepts only today for `--date`. The daily price cache allows up to four calendar days. A missing date, older price, incomplete 52-week range or insufficient indicator history gives **not available** with a reason.
- A live score needs at least 200 closes for the long average and both range endpoints from the provider. Replay uses the trailing 252 adjusted closes for the range. This can differ from the provider's high and low.

## Example

```bash
python -m assethold.analysis.daily_strategy --no-write --config config/daily_strategy.example.yaml
python -m assethold.analysis.daily_strategy --compare SYN1,SYN2 --no-write  # synthetic symbols
```

## Offline replay

Supply a pandas table with one row per trading session per fund, columns `ticker`, `date` and `close`. Supply prices adjusted for distributions and splits for total returns. Each symbol needs 252 or more observations. Check session coverage before use. Replay counts supplied rows and cannot infer an omitted session. It rejects duplicate dates within a symbol and missing or invalid prices.

```python
from assethold.analysis.daily_strategy.backtest import replay

# SYNTHETIC cost of 10 basis points (0.1%) per transaction
result = replay(prices, cost_bps=10, draws=1000, seed=0)
print(result.summary)
print(result.comparison)
```

- `daily` starts at close 252. The engine sees only trailing inputs at each close. Forward returns are fractions from that close to the close 21, 63 or 252 sessions later. Blank returns lack a full future window.
- `summary` groups by period, horizon and label. For each observation, subtract that fund's mean across all its scored days with complete returns in the same period and horizon. Average these differences across fund-days to obtain `excess`. The matched `fund_mean` uses the same observation weights. The first and second halves split the distinct scoring dates at the midpoint and exclude outcomes crossing the split.
- `p05` and `p95` are percentiles of the mean excess after sampling whole signal years with replacement. Each draw keeps all funds and observations for a sampled year together. The fund means stay fixed. A range needs at least two represented years. Overlapping returns share observations.
- `comparison` tests each label separately for each fund. Exposure starts at the close **after** the label and lasts one session, continuing without another trade while that label persists. Cash earns zero. Buy and hold spans the same period from the second close through the last. Both paths pay the supplied cost on each entry and exit, including final liquidation. The difference is the net cumulative return less the benchmark. Missing observations have a reason in the status columns.
