# Public data sources

assethold reads market and economic data only from free public sources that need no paid plan and no login. Tiingo is no longer used (issue #42). The code is in `src/assethold/modules/public_data/`. It has two interfaces:

- `SeriesProvider.get_series(series_id, start, end)` returns one dated series as a `pandas.Series`.
- `PriceProvider.get_daily_prices(symbol, start, end)` returns daily `Date, Open, High, Low, Close, Volume` rows.

`cached_series` and `cached_prices` send a call through the disk cache and an optional fallback provider (`modules/stocks/cache.py`). Tests use `FixtureSeriesProvider` and `FixturePriceProvider` and make no network call.

## Status of this survey

FRED was read on 25 Dec 2026: its terms pages, the four series pages and the four CSV downloads. The other hosts are still unchecked. The Federal Reserve Board's H.15 release page, its Data Download Program and its website disclaimer were read on 26 Dec 2026. Stooq, BLS, the Treasury yield-curve page and Robert Shiller's page gave no usable answer to the build network on 25 Dec 2026; fiscaldata.treasury.gov and fhfa.gov answered but were not read. A cell marked "not established" still has to be read from the source.

## Chosen source per data kind

| Data kind | Source | Provider in code | Endpoint | Terms of use | Rate limit | History (to 25 Dec 2026) |
|---|---|---|---|---|---|---|
| Daily equity and ETF prices | Stooq | `StooqPriceProvider` | `https://stooq.com/q/d/l/?s=<symbol>&i=d` | not established | not established | not established |
| CPI and other inflation series | FRED (publisher BLS, CPI-U, series `CPIAUCSL`) | `FredSeriesProvider` | `https://fred.stlouisfed.org/graph/fredgraph.csv?id=<series>` | FRED terms, see below | none published; see below | monthly, Jan 1947 to Nov 2026, 959 rows; October 2025 is blank |
| Interest rates | Federal Reserve Board H.15, the original publisher (Treasury constant maturities, daily, e.g. 10-year `RIFLGFCY10_N.B`) | `FedH15SeriesProvider` | `https://www.federalreserve.gov/datadownload/Output.aspx?rel=H15&series=bf17364827e38702b42a58cf8eaa3f78&filetype=csv&label=include&layout=seriescolumn` (plus empty `lastobs`, `from`, `to`) | public domain unless otherwise indicated; see below | none published | 10-year daily, 2 Jan 1962 to 22 Dec 2026, 16 951 rows, 723 of them `ND`; 3-month from 1 Sep 1981; 1-month from 2001. Monthly averages package: 3-month bill (discount basis) Jan 1934 to Nov 2026, federal funds effective from Jul 1954, 10-year inflation-indexed from Jan 2003, 1 114 rows |
| Interest rates (alternative) | FRED (same H.15 data: `DGS10`, 3-month bill `TB3MS`) | `FredSeriesProvider` | as above | as above | as above | `DGS10` daily, 2 Jan 1962 to 22 Dec 2026, 16 951 rows; `TB3MS` monthly, Jan 1934 to Nov 2026, 1 115 rows |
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

The original publishers (BLS for CPI-U, the Federal Reserve Board for H.15 rates, FHFA for the house price index) are the route to committed tables. The Board's terms follow; the BLS and FHFA terms are still to be read (Table 2).

### Federal Reserve Board terms and the H.15 download (read 26 Dec 2026)

Sources: the Board's disclaimer `https://www.federalreserve.gov/disclaimer.htm` (section "Copyright/trademark"), the H.15 release page `https://www.federalreserve.gov/releases/h15/` (footnote 9 and the closing note) and the H.15 Data Download Program page `https://www.federalreserve.gov/datadownload/Choose.aspx?rel=H15`.

- **Redistribution.** Unless otherwise indicated, information on the Board's website is in the public domain and may be copied and distributed without permission. Material marked as non-Board (copyright or trademark) needs the owner's permission. The H.15 release page carries no copyright notice on the Treasury constant maturity series. So a table built from the Board's H.15 download is redistributable on the Board's stated terms, unlike the same series fetched from FRED.
- **Attribution.** The disclaimer asks users to cite the Board as the source.
- **Automated access.** The pages read publish no rate limit. The provider makes one request per call; it fetches the whole package CSV (about 1 MB) and returns one column. `cached_series` keeps the result for a day.
- **Layout.** The reply opens with five metadata rows (`Series Description`, `Unit:`, `Multiplier:`, `Currency:`, `Unique Identifier:`) and a `Time Period` header. `ND` marks a day without data. The provider refuses a multiplier other than 1. The unit of the Treasury constant maturities is `Percent:_Per_Year`.
- **Gaps.** Footnote 9 of the release says the 30-year series was discontinued on 18 Feb 2002 and reintroduced on 9 Feb 2006; those cells are blank.
- **Packages.** `FedH15SeriesProvider(package=...)` takes `treasury_constant_maturities` (daily, about 990 KB), `weekly_fed_funds_prime_discount` (weeks ending Wednesday, from 7 Jul 1954, about 93 KB), `weekly_averages` (weeks ending Friday, about 395 KB) or `monthly_averages` (from Jan 1934, about 116 KB). The ids were read from the Choose page on 26 Dec 2026. Federal funds is `RIFSPFF_N.<freq>`, the 3-month bill (secondary market, discount basis) `RIFSGFSM03_N.<freq>` and the 10-year inflation-indexed yield `RIFLGFCY10_XII_N.<freq>`, where `<freq>` is `B`, `WW`, `WF` or `M`. The weekly and monthly averages were not compared with the release page, which shows daily values only.
- **Check.** The 22 Dec 2026 row of the download equals the release page (10-year nominal 5.02 percent). The test fixture `tests/modules/public_data/fixtures/h15_treasury_constant_maturities_excerpt.csv` is an unedited excerpt of that download, retrieved 26 Dec 2026. The fixtures `h15_monthly_averages_excerpt.csv` and `h15_weekly_fed_funds_prime_discount_excerpt.csv` are unedited excerpts of those two packages, retrieved the same day.

Notes:

- Gold and commodities have no provider yet. Candidates are the World Bank commodity price data and Robert Shiller's long-run market data (`http://www.econ.yale.edu/~shiller/data.htm`). Neither has been checked.

## Candidates still to compare

| Source | Data kind | Key needed | Status |
|---|---|---|---|
| BLS public API (`https://api.bls.gov/publicAPI/`) | CPI, the original publisher | not established | not compared; bls.gov answered 403 on 25 Dec 2026 |
| US Treasury Fiscal Data and daily yield curve | rates | not established | not compared |
| FHFA house price index downloads | house prices, the original publisher | not established | not compared; fhfa.gov answered on 25 Dec 2026 |
| Federal Reserve Board H.15 data download | rates, the original publisher | none | chosen for interest rates on 26 Dec 2026 (Table 1); four packages wired: Treasury constant maturities (daily), weekly fed funds, prime and discount, weekly averages, monthly averages |
| World Bank commodity prices | commodities, gold | not established | not compared |
| SEC EDGAR (`https://www.sec.gov/`) | filings, not prices | none for public pages; the SEC asks automated clients to declare a User-Agent | not compared |
| Robert Shiller long-run data | US equities, CPI and long rate | none | not compared |

Table 2: Candidates not yet compared.

The existing yfinance and Finnhub paths in `modules/stocks/` are unchanged. yfinance reads Yahoo Finance without an official API agreement. Finnhub needs a free key, which the user supplies.
