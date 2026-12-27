# Public data sources

assethold reads market and economic data only from free public sources that need no paid plan and no login. Tiingo is no longer used (issue #42). The code is in `src/assethold/modules/public_data/`. It has two interfaces:

- `SeriesProvider.get_series(series_id, start, end)` returns one dated series as a `pandas.Series`.
- `PriceProvider.get_daily_prices(symbol, start, end)` returns daily `Date, Open, High, Low, Close, Volume` rows.

`cached_series` and `cached_prices` send a call through the disk cache and an optional fallback provider (`modules/stocks/cache.py`). Tests use `FixtureSeriesProvider` and `FixturePriceProvider` and make no network call.

## Status of this survey

FRED was read on 25 Dec 2026: its terms pages, the four series pages and the four CSV downloads. The other hosts are still unchecked. The Federal Reserve Board's H.15 release page, its Data Download Program and its website disclaimer were read on 26 Dec 2026. Stooq, BLS, the Treasury yield-curve page and Robert Shiller's page gave no usable answer to the build network on 25 Dec 2026; fiscaldata.treasury.gov and fhfa.gov answered but were not read. The World Bank Commodity Markets page, its Data Catalog licence page and the Pink Sheet monthly workbook were read on 26 Dec 2026. A cell marked "not established" still has to be read from the source. Shiller's page and his `ie_data.xls` download answered on 27 Dec 2026 (section below).

## Chosen source per data kind

| Data kind | Source | Provider in code | Endpoint | Terms of use | Rate limit | History (to 25 Dec 2026) |
|---|---|---|---|---|---|---|
| Daily equity and ETF prices | Stooq | `StooqPriceProvider` | `https://stooq.com/q/d/l/?s=<symbol>&i=d` | not established | not established | not established |
| CPI and other inflation series | FRED (publisher BLS, CPI-U, series `CPIAUCSL`) | `FredSeriesProvider` | `https://fred.stlouisfed.org/graph/fredgraph.csv?id=<series>` | FRED terms, see below | none published; see below | monthly, Jan 1947 to Nov 2026, 959 rows; October 2025 is blank |
| Interest rates | Federal Reserve Board H.15, the original publisher (Treasury constant maturities, daily, e.g. 10-year `RIFLGFCY10_N.B`) | `FedH15SeriesProvider` | `https://www.federalreserve.gov/datadownload/Output.aspx?rel=H15&series=bf17364827e38702b42a58cf8eaa3f78&filetype=csv&label=include&layout=seriescolumn` (plus empty `lastobs`, `from`, `to`) | public domain unless otherwise indicated; see below | none published | 10-year daily, 2 Jan 1962 to 22 Dec 2026, 16 951 rows, 723 of them `ND`; 3-month from 1 Sep 1981; 1-month from 2001 |
| Interest rates (alternative) | FRED (same H.15 data: `DGS10`, 3-month bill `TB3MS`) | `FredSeriesProvider` | as above | as above | as above | `DGS10` daily, 2 Jan 1962 to 22 Dec 2026, 16 951 rows; `TB3MS` monthly, Jan 1934 to Nov 2026, 1 115 rows |
| CPI (original publisher) | BLS, CPI-U US city average, all items, not seasonally adjusted, `CUUR0000SA0` (1982-84 = 100) | `BlsSeriesProvider` | `POST https://api.bls.gov/publicAPI/v1/timeseries/data/`, no key, 10 years per request | US Government work, 17 U.S.C. 105; BLS terms page not read (403) | daily request threshold, number not read; reached on 26 Dec 2026 | monthly from Jan 1975 read (1975 to 1984, 120 rows); later years not fetched |
| House price indexes | FRED (publisher FHFA, all-transactions index `USSTHPI`, 1980 Q1 = 100) | `FredSeriesProvider` | as above | as above | as above | quarterly, 1975 Q1 to 2026 Q3, 207 rows |
| House price indexes (original publisher) | FHFA quarterly all-transactions index, US and census divisions (place `USA`, 1980 Q1 = 100) | `FhfaHpiSeriesProvider` | `https://www.fhfa.gov/hpi/download/quarterly_datasets/hpi_at_us_and_census.csv` | US Government work, 17 U.S.C. 105; no FHFA terms page found | none published | quarterly, 1975 Q1 to 2026 Q3, 207 rows; equal to FRED `USSTHPI` on all 207 (26 Dec 2026) |
| Gold and commodities | World Bank Commodity Price Data (the Pink Sheet), `Monthly Prices` sheet, nominal US dollars (for example `Gold`, $/troy oz; `Crude oil, Brent`, $/bbl) | `WorldBankPinkSheetSeriesProvider` | `https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026/related/CMO-Historical-Data-Monthly.xlsx` (December 2026 release; the id changes each release) | World Bank: CC BY 4.0; series built on third-party quotes not established; see below | none published | monthly, 1960M01 to 2026M11, 803 rows; gold has no missing month |
| Commodity price indexes | World Bank Pink Sheet, `Monthly Indices` sheet, 2010 = 100, nominal US dollars (for example `Total Index`, `Energy`, `Non-energy`, `Precious Metals`) | `WorldBankPinkSheetIndexProvider` | the same workbook as gold and commodities | as for gold and commodities | none published | monthly, 1960M01 to 2026M11, 803 rows; none of the 16 indexes has a missing month |
| Farm real estate (farmland) | USDA ERS Farm Income and Wealth Statistics, the original publisher: one CSV of all US and state series per release; key `FAAUSRE--EXP`, US Dec. 31 value of real estate assets excluding operator dwellings, $1,000 | `UsdaErsFarmIncomeWealthProvider` | `https://www.ers.usda.gov/media/30472/december-2-2026-release.zip` (release of 2 Dec 2026, linked from the ERS page "Data Files: U.S. and State-Level Farm Income and Wealth Statistics" on 27 Dec 2026; the media id changes with each release) | US Government work, 17 U.S.C. 105; no ERS terms page found | none published | annual, 1910 to 2026, 117 rows, none blank (27 Dec 2026); the latest year may be an ERS forecast and the file has no flag for it |
| US equities with dividends, long run | R. J. Shiller, "Stock Market Data Used in Irrational Exuberance", `ie_data.xls`, sheet `Data`, input columns `P` (S&P composite price), `D` (dividend), `E` (earnings), `CPI` and `GS10` (long interest rate, percent) | `ShillerIeDataSeriesProvider` (needs `xlrd`) | `https://img1.wsimg.com/blobby/go/e5e77e0b-59d1-44d9-ab25-4763ac982e53/downloads/ie_data.xls`, the download link on shillerdata.com (27 Dec 2026) | not established: the workbook carries no licence; see below | none published | monthly, 1871-01 to 2024-09, 1 845 rows; `D` and `E` blank for 2024-07 to 2024-09 (file last saved 4 Sep 2024) |

Table 1: Chosen sources. The row counts include blank cells.

### FRED terms (read 25 Dec 2026)

Sources: the FRED legal page `https://fred.stlouisfed.org/legal/` (Terms of Use FAQ, summarized terms and full FRED Services Terms of Use) and the FRED API terms `https://fred.stlouisfed.org/docs/api/terms_of_use.html`. The full terms show no "Last Updated" date in the page text.

- **Use.** FRED serves data for non-commercial, educational and personal use. Other uses, commercial ones for example, carry more restrictions.
- **Redistribution.** The full terms define "FRED Content" to include data and compilations. FRED Content may not be copied, distributed or republished, or incorporated in another database or compilation, without the Bank's prior written permission. So a table built from FRED output is **not** established as redistributable, and assethold commits no FRED-built table (issue #43). Users fetch the data themselves for their own use.
- **Third-party series.** Series owned by third parties may carry copyright. Before any use beyond personal use, the data owner's permission is needed, and FRED cannot give it. The API terms say that copyrighted series contain the word "Copyright" in their notes. The notes of `CPIAUCSL`, `USSTHPI`, `DGS10` and `TB3MS` do not contain it. Every series page also shows a general banner, "Data in this graph are copyrighted", and a static fetch cannot tell whether that banner is shown.
- **Automated access.** The terms bar data mining, scraping or bots that are excessive or disruptive. The FAQ also says not to do "any data mining, scraping or extraction of FRED data". The pages read give no number of requests per period. The API terms say that limits may be imposed without notice.
- **Attribution.** Name FRED as the service the data came from, keep any copyright notice, and use the suggested citation on each series page.
- **Client header.** The `fredgraph.csv` endpoint gave no answer to a bare User-Agent token, and the read timed out. A `product/version (+url)` header got an answer. The default fetcher sends that form.

The original publishers (BLS for CPI-U, the Federal Reserve Board for H.15 rates, FHFA for the house price index) are the route to committed tables. The Board's terms follow. For BLS and FHFA see the section after it.

### Federal Reserve Board terms and the H.15 download (read 26 Dec 2026)

Sources: the Board's disclaimer `https://www.federalreserve.gov/disclaimer.htm` (section "Copyright/trademark"), the H.15 release page `https://www.federalreserve.gov/releases/h15/` (footnote 9 and the closing note) and the H.15 Data Download Program page `https://www.federalreserve.gov/datadownload/Choose.aspx?rel=H15`.

- **Redistribution.** Unless otherwise indicated, information on the Board's website is in the public domain and may be copied and distributed without permission. Material marked as non-Board (copyright or trademark) needs the owner's permission. The H.15 release page carries no copyright notice on the Treasury constant maturity series. So a table built from the Board's H.15 download is redistributable on the Board's stated terms, unlike the same series fetched from FRED.
- **Attribution.** The disclaimer asks users to cite the Board as the source.
- **Automated access.** The pages read publish no rate limit. The provider makes one request per call; it fetches the whole package CSV (about 1 MB) and returns one column. `cached_series` keeps the result for a day.
- **Layout.** The reply opens with five metadata rows (`Series Description`, `Unit:`, `Multiplier:`, `Currency:`, `Unique Identifier:`) and a `Time Period` header. `ND` marks a day without data. The provider refuses a multiplier other than 1. The unit of the Treasury constant maturities is `Percent:_Per_Year`.
- **Gaps.** Footnote 9 of the release says the 30-year series was discontinued on 18 Feb 2002 and reintroduced on 9 Feb 2006; those cells are blank.
- **Check.** The 22 Dec 2026 row of the download equals the release page (10-year nominal 5.02 percent). The test fixture `tests/modules/public_data/fixtures/h15_treasury_constant_maturities_excerpt.csv` is an unedited excerpt of that download, retrieved 26 Dec 2026.

### Shiller `ie_data.xls` (read 27 Dec 2026)

Sources: Robert Shiller's page `http://www.econ.yale.edu/~shiller/data.htm` (it links to `https://shillerdata.com/`) and the workbook itself, SHA-256 `59532175bd1b95cee294de96fe05856cfb109663e235b5c2e5a496b258ba00c3`, the same file that `tests/modules/asset_value/test_excess_cape_yield.py` reads. shillerdata.com reset the connection from the build network on 27 Dec 2026; the file link answered.

- **Redistribution.** The workbook has two sheets, `Disclaimer` and `Data`. The `Disclaimer` sheet says the data and CAPE ratio "were developed by Robert J. Shiller using various public sources" and gives no warranty. No licence or reuse terms were found in the workbook or on the two pages read. The S&P composite series rests on Standard & Poor's index data, and S&P's terms for it are not established. So assethold commits no table built from it, as for FRED and the Pink Sheet. The test fixture is synthetic: it keeps the sheet layout and holds no source value.
- **Layout.** Sheet `Data` opens with titles and a header that ends in a row reading `Date, P, D, E, CPI, Fraction, Rate GS10` in columns A to G; derived columns (real prices, CAPE, returns) follow and are not served. Column A is a number `YYYY.MM`, so October is `YYYY.1`. The sheet ends with a note row: September 2024 price is the 4 September close, August and September CPI are estimated, September GS10 is the 3 September value. The provider refuses a moved header, text in a value cell and a month outside 1 to 12.
- **Dividend definition.** Read 27 Dec 2026 on `https://shillerdata.com/`: monthly dividend and earnings data are computed from the S&P four-quarter totals for the quarters since 1926, with linear interpolation to monthly figures; before 1926 they are Cowles and Associates annual data (*Common Stock Indexes*, 2nd ed., 1939), interpolated. Prices are monthly averages of daily closing prices. So `D` and `E` are annual rates and a month earns `D/12`. `equity_total_return_index` chains `(P_t + D_t/12) / P_(t-1)`; deflated by `CPI` it reproduces the sheet's column J ("Real Total Return Price") ratios to 5.1e-16 over all 1 841 month pairs with a dividend (1871-02 to 2024-06), while `D_(t-1)` in place of `D_t` misses by up to 1.1e-3. Column J runs on price alone over the blank recent months (2024-07 to 2024-09); `equity_total_return_index` ends at the last dividend month instead. Share repurchases are not in `D` (the page names Bunn and Shiller 2014 for that); the index is a dividend total return.
- **Reader.** `.xls` needs the `xlrd` package, which is not a dependency of assethold; the provider raises an `ImportError` naming it.

### BLS and FHFA (read 26 Dec 2026)

Sources: 17 U.S.C. 105 (`https://www.law.cornell.edu/uscode/text/17/105`), the FHFA HPI page `https://www.fhfa.gov/data/hpi` ("Quarterly All-Transactions Indexes"), and the BLS Public Data API v1 replies.

- **Redistribution.** 17 U.S.C. 105(a): "Copyright protection under this title is not available for any work of the United States Government". BLS and FHFA are US Government agencies. Neither agency's own terms page was read: `www.bls.gov/opub/copyright-information.htm` answered 403 to the build network, and the FHFA URLs tried for a website policy answered 404. Whether either agency marks a series as third-party material is not established.
- **BLS API.** Version 1 needs no key. A request for 20 years got 10, with the message "Year range has been reduced to the system-allowed limit of 10 years", so `BlsSeriesProvider` asks for 10-year windows. A later request on the same day was refused: "the daily threshold for total number of requests ... has been reached". The build network may share that threshold with other clients. `M13` (annual average) items are dropped; the annual table takes the mean of the 12 months.
- **FHFA file.** No header row; columns place, year, quarter, index. The provider dates each quarter at its first day, as FRED does.

### World Bank Pink Sheet (read 26 Dec 2026)

Sources: the World Bank Commodity Markets page `https://www.worldbank.org/en/research/commodity-markets` (links "Monthly prices", "Data Access and Licensing"), the Data Catalog licence page `https://datacatalog.worldbank.org/public-licenses` and the `Description` sheet of the workbook itself.

- **Redistribution.** The Commodity Markets page links its data to the Data Catalog licence page at the `#cc-by` anchor. That page says the World Bank Group licenses datasets under Creative Commons Attribution 4.0 International (CC BY 4.0), and that datasets under other licences are labelled as such. No other licence label was found on the Commodity Markets page.
- **Third-party quotes.** The `Description` sheet names the sources of each series. For gold they are Bloomberg Finance L.P., Kitco.com, the IMF International Financial Statistics, the London Bullion Market and others, ending with the World Bank. Whether any of those sources limits reuse of the monthly averages is not established; the pages read say nothing on it. Until that is read, assethold commits no Pink Sheet table, as for FRED.
- **Attribution.** CC BY 4.0 asks for credit to the World Bank and a link to the licence.
- **Layout.** The `Monthly Prices` sheet opens with four title rows (the fourth reads `Updated on December 02, 2026`), then a row of series names, a row of units in brackets, and one row per month labelled `YYYYMmm`. `…` marks a month without a price. The provider refuses any other text in a value cell, a missing unit row, and a series name that is absent or repeated.
- **Release link.** The document id in the URL changes with each release. The January 2025 id still served its own file on 26 Dec 2026, so an old link returns old data without an error. Pass the current "Monthly prices" link as `url`; the parsed series carries the release date in `attrs["updated"]`.
- **Gold definition.** Spot average of daily rates from June 2025; before that, UK 99.5 % fine, London afternoon fixing, average of daily rates (`Description` sheet).
- **Indices layout.** The `Monthly Indices` sheet opens with four title rows (the second reads `monthly indices based on nominal US dollars, 2010=100, 1960 to present`, the fourth `Updated on December 02, 2026`), a blank row, and a grouped header of four rows: each of the 16 index columns carries its name in exactly one of them (`Total Index`, `Energy` and `Non-energy **` in the first; `Agriculture **`, `Fertilizers **` and `Metals  & Minerals` in the second; and so on down to `Grains` and `Timber` in the fourth). There is no unit row. The provider matches a name with the trailing footnote stars dropped and spaces collapsed, keeps the printed header in `attrs["label"]`, takes the base from the title, and refuses a title without a `<year>=100` base, a column with two labels and any text in a value cell. The meaning of the `**` marker is not read here.
- **Check.** The test fixture `tests/modules/public_data/fixtures/wb_pink_sheet_monthly_prices_excerpt.csv` holds unedited cells of the December 2026 workbook (four columns, six data rows). The repository's leak scan refuses office documents, so the tests rebuild a small workbook from it. Gold for 2026M11 is 3821 $/troy oz. The fixture `wb_pink_sheet_monthly_indices_excerpt.csv` holds unedited cells of the `Monthly Indices` sheet of the same file (SHA-256 `d7a0549513bec7dc4e3d86973f9ff723082cfd045b2c4a3283b6a4088ecc4e14`, eight columns, six data rows). `Total Index` for 2026M11 is 126.2 and `Precious Metals` 290.1.

Notes:

- Gold and commodities come from the World Bank Pink Sheet (Table 1, section above). The `Monthly Indices` sheet (commodity price indexes, 2010 = 100) is read by `WorldBankPinkSheetIndexProvider` (Table 1). The workbook's `Index Weights` sheet (dated May 2, 2023) gives them as Laspeyres indexes of the commodity prices, weighted by 2002-04 export values of low- and middle-income countries (for example gold 77.8 % of `Precious Metals`, crude oil 84.6 % of `Energy`). They therefore rest on the same third-party quotes, and no index table is committed either. Robert Shiller's long-run market data is read by `ShillerIeDataSeriesProvider` (Table 1, section above).
- Farmland comes from the USDA ERS farm-sector balance sheet (Table 1), read on 27 Dec 2026. `FAAUSRE--EXP` is the aggregate Dec. 31 value of all US farm real estate assets, excluding operator dwellings. It is not a price per acre: it also moves with the land in farms and with what stands on it, so an index built from it is not a same-acre price index. The release CSV is ISO-8859-1. A per-acre series (the NASS Land Values survey) was not read: the Quick Stats API needs a key (HTTP 401 without one) and nass.usda.gov answered 403 to the build network on 27 Dec 2026. No farmland table is committed; rents (farmland income) are not included.

## Candidates still to compare

| Source | Data kind | Key needed | Status |
|---|---|---|---|
| BLS public API (`https://api.bls.gov/publicAPI/`) | CPI, the original publisher | none for v1 | wired on 26 Dec 2026 (Table 1); api.bls.gov answers, www.bls.gov answers 403 |
| US Treasury Fiscal Data and daily yield curve | rates | not established | not compared |
| FHFA house price index downloads | house prices, the original publisher | none | wired on 26 Dec 2026 (Table 1); equal to FRED `USSTHPI` |
| Federal Reserve Board H.15 data download | rates, the original publisher | none | chosen for interest rates on 26 Dec 2026 (Table 1); only the Treasury constant maturities package is wired |
| World Bank commodity prices (Pink Sheet) | commodities, gold | none | wired on 26 Dec 2026 (Table 1), `Monthly Prices` and `Monthly Indices` sheets |
| SEC EDGAR (`https://www.sec.gov/`) | filings, not prices | none for public pages; the SEC asks automated clients to declare a User-Agent | not compared |
| Robert Shiller long-run data | US equities, CPI and long rate | none | wired on 27 Dec 2026 (Table 1); reuse terms not established |

Table 2: Candidates not yet compared.

The existing yfinance and Finnhub paths in `modules/stocks/` are unchanged. yfinance reads Yahoo Finance without an official API agreement. Finnhub needs a free key, which the user supplies.
