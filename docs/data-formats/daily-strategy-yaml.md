# daily_strategy.yaml

The daily price and weight report (`python -m assethold.analysis.daily_strategy`) reads one YAML file. The committed `config/daily_strategy.example.yaml` holds fictional values. Real targets belong in a private copy, never in this repository.

## Which file is read

1. `--config PATH`, or the `config` / `config_path` argument of `FidelityLoader`.
2. `$ASSETHOLD_DAILY_STRATEGY_CONFIG`.
3. `config/daily_strategy.yaml`, which is gitignored.
4. `config/daily_strategy.example.yaml`.

A file that is missing or does not parse is read as empty, so every key falls back to the default in the tables below.

## Data folder

The Fidelity exports are read from the first of: the `data_dir` argument, `loader.data_dir`, `$FIDELITY_DATA_DIR`, `$ASSETHOLD_PRIVATE_DATA_ROOT/_finance/fidelity`, then `data/private/fidelity` (gitignored). The file layouts are described in [Fidelity CSV exports](fidelity-csv.md).

## Keys

| Key | Type | Default in code | Meaning |
|---|---|---|---|
| `loader` | mapping | empty | Settings of the Fidelity loader (rows below). |
| `loader.data_dir` | path or null | null | Folder of exports; see Data folder. |
| `loader.columns` | mapping | `Run Date`, `Account`, `Account Number`, `Action`, `Symbol`, `Description`, `Quantity`, `Price ($)`, `Amount ($)` | Header name for each field. Given entries replace the defaults one by one. |
| `loader.buy_action_prefixes` | list | `YOU BOUGHT`, `REINVESTMENT` | Action prefixes that add shares. |
| `loader.sell_action_prefixes` | list | `YOU SOLD` | Action prefixes that remove shares. |
| `loader.skip_tickers` | list | `SPAXX`, `QPIGQ`, `FCASH` | Cash and money-market symbols left out of positions. |
| `loader.employee_account_patterns` | list | `EMPLOYEE INV` | Substrings of the Account field that mark a non-tradeable plan account. No market data is fetched for it, and a blank symbol is replaced by the description. |
| `ticker_aliases` | mapping | empty | Fidelity symbol to Yahoo Finance symbol, used only when fetching data. |
| `scoring` | mapping | empty | Signal and cache settings (rows below). |
| `scoring.rsi_oversold` | number | 30 | RSI at or below which the RSI term reaches its positive limit. |
| `scoring.rsi_overbought` | number | 70 | RSI at or above which the RSI term reaches its negative limit. |
| `scoring.sma_history_days` | integer | 252 | Trading days of price history fetched. |
| `scoring.info_cache_ttl_hours` | integer | 24 | Life of the fundamentals sidecar (see [market-data caches](yfinance-cache.md)). |
| `scoring.price_cache_ttl_hours` | integer | 4 | TTL passed to `StockDataSource`. The daily CSV has its own four-day buffer. |
| `scoring.intraday_ttl_minutes` | integer | 15 | Price-cache life with `--intraday` during the NYSE regular session. |
| `watchlist` | list | empty | Tickers analysed beside the positions with zero shares and no weight signal. `--compare` replaces it for one run. |
| `targets` | mapping | empty | Per-ticker settings, keyed by symbol (rows below). |
| `targets.<TICKER>.mode` | `managed` or `trim_only` | `managed` | Legacy setting. The mode does not change the price score or weight checks. |
| `targets.<TICKER>.target_weight` | percent | none | Compare the combined weight across selected accounts with this target. |
| `targets.<TICKER>.max_weight` | percent | none | Flag a combined weight above this limit independently of the price score. |

Table 1: keys of `daily_strategy.yaml`. The example file sets `loader.employee_account_patterns` to two fictional patterns; the code default is the one shown here.

`--no-cache` sets both cache TTLs to 0 for one run.
