# Public data sources

assethold reads market and economic data only from free public sources that need no paid plan and no login. Tiingo is no longer used (issue #42). The code is in `src/assethold/modules/public_data/`. It has two interfaces:

- `SeriesProvider.get_series(series_id, start, end)` returns one dated series as a `pandas.Series`.
- `PriceProvider.get_daily_prices(symbol, start, end)` returns daily `Date, Open, High, Low, Close, Volume` rows.

`cached_series` and `cached_prices` send a call through the disk cache and an optional fallback provider (`modules/stocks/cache.py`). Tests use `FixtureSeriesProvider` and `FixturePriceProvider` and make no network call.

## Status of this survey

The terms of use, rate limits and history lengths below have **not been checked against the source pages**. The build network that wrote this page (25 Dec 2026) refused connections to every candidate host: FRED, BLS, US Treasury, FHFA, World Bank, SEC and Stooq. No retrieval date is recorded for that reason. Before relying on a source, read its terms page and fill in the empty cells with a retrieval date.

## Chosen source per data kind

| Data kind | Source | Provider in code | Endpoint | Terms of use | Rate limit | History |
|---|---|---|---|---|---|---|
| Daily equity and ETF prices | Stooq | `StooqPriceProvider` | `https://stooq.com/q/d/l/?s=<symbol>&i=d` | not established | not established | not established |
| CPI and other inflation series | FRED (BLS CPI-U, series `CPIAUCSL`) | `FredSeriesProvider` | `https://fred.stlouisfed.org/graph/fredgraph.csv?id=<series>` | not established; FRED legal page: `https://fred.stlouisfed.org/legal/` | not established | not established |
| Interest rates | FRED (Treasury constant maturity `DGS10`, 3-month bill `TB3MS`) | `FredSeriesProvider` | as above | as above | not established | not established |
| House price indexes | FRED (FHFA all-transactions index `USSTHPI`) | `FredSeriesProvider` | as above | as above | not established | not established |
| Gold and commodities | not chosen | none | none | none | none | none |

Table 1: Chosen sources. A cell marked "not established" still has to be read from the source.

Notes:

- FRED also republishes some series that belong to other publishers. Check the copyright note on each series page before redistributing derived tables.
- Gold and commodities have no provider yet. Candidates are the World Bank commodity price data and Robert Shiller's long-run market data (`http://www.econ.yale.edu/~shiller/data.htm`). Neither has been checked.

## Candidates still to compare

| Source | Data kind | Key needed | Status |
|---|---|---|---|
| BLS public API (`https://api.bls.gov/publicAPI/`) | CPI, the original publisher | not established | not compared |
| US Treasury Fiscal Data and daily yield curve | rates | not established | not compared |
| FHFA house price index downloads | house prices, the original publisher | not established | not compared |
| World Bank commodity prices | commodities, gold | not established | not compared |
| SEC EDGAR (`https://www.sec.gov/`) | filings, not prices | none for public pages; the SEC asks automated clients to declare a User-Agent | not compared |
| Robert Shiller long-run data | US equities, CPI and long rate | none | not compared |

Table 2: Candidates not yet compared.

The existing yfinance and Finnhub paths in `modules/stocks/` are unchanged. yfinance reads Yahoo Finance without an official API agreement. Finnhub needs a free key, which the user supplies.
