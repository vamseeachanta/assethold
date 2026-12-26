# Market-data caches

assethold keeps market data from yfinance and other sources in two kinds of cache: a key-value disk cache used by the `stocks` module, and flat files under `data/stocks/cache/` used by the signals, daily-strategy and projection code. Neither cache is committed: `data/stocks/cache/*.csv` and `data/stocks/cache/*.json` are gitignored.

## Key-value cache (`modules/stocks/cache.py`)

- Store: a `diskcache.Cache` in `~/.assethold/cache`, or in `$ASSETHOLD_CACHE_DIR` when set.
- If `diskcache` is not installed, every cache call does nothing and each request goes to the data source.
- Key: `{prefix}:{md5}`. The MD5 is taken over `prefix:ticker:k1=v1:k2=v2`, with the extra arguments sorted by name (see `make_cache_key`).
- `fetch_with_fallback` returns a cached value on a hit. On a miss it calls the primary source and caches the result. If the primary source fails, it calls the fallback (when given) and caches that result. If both fail, the error is raised.

| Constant | Value | Used for (prefix in `get_stock_data.py`) |
|---|---|---|
| `TTL_OHLCV` | 21600 s (6 h) | price history (`ohlcv`, keyed by `period`) |
| `TTL_OHLCV_INTRADAY` | 900 s (15 min) | price history when `ohlcv_ttl(market_hours_aware=True)` is called while the NYSE regular session is open |
| `TTL_COMPANY_INFO` | 86400 s (24 h) | company info (`company_info`) |
| `TTL_INSIDER` | 604800 s (7 days) | insider transactions (`insider`) |
| `TTL_OPTIONS` | 14400 s (4 h) | option chains (`options`) |
| `TTL_INSTITUTIONS` | 2592000 s (30 days) | institutional holders (`institutions`) |

Table 1: time-to-live of each entry in the key-value cache.

## Flat files (`data/stocks/cache/`)

| File | Written by | Fresh while |
|---|---|---|
| `{ticker}_{hash}.csv`, where the hash is the first 16 hex digits of SHA-256 over `{ticker}_{start}_{end}` | `signals.data_sources.StockDataSource` | the file is younger than `cache_ttl_hours` (default 24). With `market_hours_aware=True` during the NYSE regular session, the limit is `intraday_ttl_minutes` instead |
| `{ticker}_ohlcv.csv` | `analysis.daily_strategy.fetcher.MarketDataFetcher` | the newest stored date is within 4 calendar days of today. With `--intraday` while the session is open, the file must instead be younger than `scoring.intraday_ttl_minutes`. A stale file is extended by fetching only the missing days |
| `{ticker}_info.json` | `MarketDataFetcher` (yfinance `Ticker.info`) | the file is younger than `scoring.info_cache_ttl_hours` (default 24) |

Table 2: flat cache files. Freshness uses the file modification time, except for the 4-day rule, which uses the newest date stored in the file.

`assethold.projection` reads `{TICKER}_ohlcv.csv` (columns `date` and `close`) and never fetches. A missing file raises `FileNotFoundError`, so run the daily-strategy report or another fetcher first.

The daily-strategy option `--no-cache` sets `price_cache_ttl_hours` and `info_cache_ttl_hours` to 0, so the info sidecar is always fetched again. The 4-day rule for `{ticker}_ohlcv.csv` does not read `price_cache_ttl_hours`.
