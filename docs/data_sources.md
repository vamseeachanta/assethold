# Public data sources

assethold reads market and economic data only from free public sources that need no paid plan and no login. Tiingo is no longer used (issue #42). The code is in `src/assethold/modules/public_data/`. It has two interfaces:

- `SeriesProvider.get_series(series_id, start, end)` returns one dated series as a `pandas.Series`.
- `PriceProvider.get_daily_prices(symbol, start, end)` returns daily `Date, Open, High, Low, Close, Volume` rows.

`cached_series` and `cached_prices` send a call through the disk cache and an optional fallback provider (`modules/stocks/cache.py`). Tests use `FixtureSeriesProvider` and `FixturePriceProvider` and make no network call.

## Status of this survey

FRED was read on 25 Dec 2026: its terms pages, the four series pages and the four CSV downloads. The other hosts are still unchecked. Stooq, BLS, the Treasury yield-curve page and Robert Shiller's page gave no usable answer to the build network on 25 Dec 2026; fiscaldata.treasury.gov and fhfa.gov answered but were not read. A cell marked "not established" still has to be read from the source.

## Chosen source per data kind

| Data kind | Source | Provider in code | Endpoint | Terms of use | Rate limit | History (to 25 Dec 2026) |
|---|---|---|---|---|---|---|
| Daily equity and ETF prices | Stooq | `StooqPriceProvider` | `https://stooq.com/q/d/l/?s=<symbol>&i=d` | not established | not established | not established |
| CPI and other inflation series | FRED (publisher BLS, CPI-U, series `CPIAUCSL`) | `FredSeriesProvider` | `https://fred.stlouisfed.org/graph/fredgraph.csv?id=<series>` | FRED terms, see below | none published; see below | monthly, Jan 1947 to Nov 2026, 959 rows; October 2025 is blank |
| Interest rates | FRED (publisher Federal Reserve Board, H.15: 10-year constant maturity `DGS10`, 3-month bill `TB3MS`) | `FredSeriesProvider` | as above | as above | as above | `DGS10` daily, 2 Jan 1962 to 22 Dec 2026, 16 951 rows; `TB3MS` monthly, Jan 1934 to Nov 2026, 1 115 rows |
| House price indexes | FRED (publisher FHFA, all-transactions index `USSTHPI`, 1980 Q1 = 100) | `FredSeriesProvider` | as above | as above | as above | quarterly, 1975 Q1 to 2026 Q3, 207 rows |
| Gold and commodities | not chosen | none | none | none | none | none |

Table 1: Chosen sources. The row counts include blank cells.

### FRED terms (read 25 Dec 2026)

Sources: the FRED legal page `https://fred.stlouisfed.org/legal/` (Terms of Use FAQ, summarized terms and full FRED Services Terms of Use) and the FRED API terms `https://fred.stlouisfed.org/docs/api/terms_of_use.html`. The full terms show no "Last Updated" date in the page text.

- **Use.** FRED serves data for non-commercial, educational and personal use. Other uses, commercial ones for example, carry more restrictions.
- **Redistribution.** The full terms define "FRED Content" to include data and compilations. FRED Content may not be copied, distributed or republished, or incorporated in another database or compilation, without the Bank's prior written permission. So a table built from FRED output is **not** established as redistributable, and assethold commits no FRED-built table (issue #43). Users fetch the data themselves for their own use.
- **Third-party series.** Series owned by third parties may carry copyright. Before any use beyond personal use, the data owner's permission is needed, and FRED cannot give it. The API terms say that copyrighted series contain the word "Copyright" in their notes. The notes of `CPIAUCSL`, `USSTHPI`, `DGS10` and `TB3MS` do not contain it. Every series page also shows a general banner, "Data in this graph are copyrighted", and a static fetch cannot tell whether that banner is shown.
- **Automated access.** The terms bar data mining, scraping or bots that are excessive or disruptive. The FAQ also says not to do "any data mining, scraping or extraction of FRED data". The pages read give no number of requests per period. The API terms say that limits may be imposed without notice.
- **Attribution.** Name FRED as the service the data came from, keep any copyright notice, and use the suggested citation on each series page.
- **Client header.** The `fredgraph.csv` endpoint gave no answer to a bare User-Agent token, and the read timed out. A `product/version (+url)` header got an answer. The default fetcher sends that form.

The original publishers (BLS for CPI-U, the Federal Reserve Board for H.15 rates, FHFA for the house price index) are the route to committed tables. Their terms are still to be read (Table 2).

Notes:

- Gold and commodities have no provider yet. Candidates are the World Bank commodity price data and Robert Shiller's long-run market data (`http://www.econ.yale.edu/~shiller/data.htm`). Neither has been checked.

## Candidates still to compare

| Source | Data kind | Key needed | Status |
|---|---|---|---|
| BLS public API (`https://api.bls.gov/publicAPI/`) | CPI, the original publisher | not established | not compared; bls.gov answered 403 on 25 Dec 2026 |
| US Treasury Fiscal Data and daily yield curve | rates | not established | not compared |
| FHFA house price index downloads | house prices, the original publisher | not established | not compared; fhfa.gov answered on 25 Dec 2026 |
| Federal Reserve Board H.15 data download | rates, the original publisher | not established | not compared |
| World Bank commodity prices | commodities, gold | not established | not compared |
| SEC EDGAR (`https://www.sec.gov/`) | filings, not prices | none for public pages; the SEC asks automated clients to declare a User-Agent | not compared |
| Robert Shiller long-run data | US equities, CPI and long rate | none | not compared |

Table 2: Candidates not yet compared.

The existing yfinance and Finnhub paths in `modules/stocks/` are unchanged. yfinance reads Yahoo Finance without an official API agreement. Finnhub needs a free key, which the user supplies.
