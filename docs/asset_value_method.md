# Asset-class value anchors and 10-year real-return ranges

Each asset class gets a fundamental anchor, the gap between today's price and that anchor, and a 10-year real-return range under three scenarios. One bar chart shows the results. This is general education, not personal investment advice: it makes no buy or sell call on any security and uses no real holdings (issue #44).

Code: `src/assethold/modules/asset_value/`. Tests: `tests/modules/asset_value/`. Build: `python scripts/data/build_asset_value_chart.py --inputs <file> --out-dir <dir>`.

## Status

The formulas, the input-file checks and the chart are tested on a SYNTHETIC fixture (`tests/modules/asset_value/fixtures/synthetic_inputs.yml`). No market input is committed. Each class's input values are not established until the #43 tables are committed with retrieval dates, because the cloud network refused FRED and Stooq. A real run needs a cited input file. The loader rejects a file that is not marked `synthetic: true` unless every class has a `source` and a `locator`, and every scenario has a `basis`.

## Anchors

Rates are decimal fractions per year in code and percent per year in the output columns. A price gap is today's price divided by the anchor, minus one.

| Class | Method key | Anchor | Price gap | Income and growth in the projection |
|---|---|---|---|---|
| Equities | `equity_cape` | CAPE (price over 10-year average real earnings) against its long-run mean; earnings yield 1/CAPE against the real bond yield | CAPE / mean − 1 | dividend yield; real earnings growth |
| Bonds | `bond_real_yield` | real yield (exact Fisher relation) against the long-run neutral real rate | −D × (real yield − neutral), first-order duration estimate | the real yield, held to maturity; no reversion |
| Housing | `housing_rent` | rent-to-price against its long-run mean; price-to-income as a second check | mean rent-to-price / rent-to-price − 1 | rent-to-price × (1 − cost ratio); real rent growth |
| Gold, commodities | `real_price_reversion` | price deflated by CPI against its long-run mean real price | real price / mean − 1 | carry yield; real drift of the anchor |
| Cash | `cash_tbill` | T-bill yield against inflation (exact Fisher relation) | none | the real T-bill yield; no reversion |

Method sources. Six papers and one data file were read on 26 Dec 2026 from free copies and carry locators. The 2002 Grinold and Kroner note gave no usable answer to the build network (HTTP 403 from cfapubs.org), and Fisher (1930) was not read, so their page locators are not established:

- CAPE and long-horizon returns: Campbell, J. Y. and Shiller, R. J. (1998), "Valuation Ratios and the Long-Run Stock Market Outlook", *Journal of Portfolio Management* 24(2), Winter 1998, pp. 11-26 (copy read: `http://www.econ.yale.edu/~shiller/online/jpmalt.pdf`, a scan of the journal pages). The paper has no numbered equations. Locators:
  - definition of the price-smoothed earnings ratio, the January real stock price over the average of real earnings for the past ten years: p. 16;
  - its series and its 1872-1997 mean of 15.3, the `cape_long_run_mean` comparison: Exhibit 4, Panel C, p. 15, with the text on p. 16;
  - ten-year real price growth against that ratio, R² 37 %: Exhibit 6, Panel B, p. 17, with the text on p. 16.
  The paper does not compare the earnings yield 1/CAPE with a real bond yield, so the second check takes its source from the next item.
- Earnings yield against the real bond yield: Shiller, R. J., `ie_data.xls` (the data file of *Irrational Exuberance*), sheet `Data`, column Q "Excess CAPE Yield" (header rows 6 to 8), read 26 Dec 2026 from the download link on shillerdata.com (file last saved 4 Sep 2024, SHA-256 `59532175bd1b95cee294de96fe05856cfb109663e235b5c2e5a496b258ba00c3`). The file states no formula. Column Q is reproduced to 1e-15 as 1/CAPE (column M) minus the 10-year yield GS10 (column G) less the trailing 10-year annualized CPI inflation, (CPI / CPI 120 rows earlier)^(1/10) − 1 (column E). That real yield is a difference, not the Fisher relation, and it looks back ten years. `trailing_real_bond_yield` computes it, and `excess_earnings_yield` of `equity_cape` with that input matches the sheet at rows 1437, 1557, 1677 and 1797 (January 1990, 2000, 2010, 2020) in `tests/modules/asset_value/test_excess_cape_yield.py`. A forward-looking real yield, such as a TIPS yield, gives a different value and is a separate input. This source fixes the definition only: no published study of the column's forecasting power was read, so no threshold on the excess yield is established.
- Neutral real rate: Holston, K., Laubach, T. and Williams, J. C. (2017), "Measuring the natural rate of interest: International trends and determinants", *Journal of International Economics* 108. Locators are from the working-paper version that was read, Federal Reserve Bank of San Francisco Working Paper 2016-11, December 2016 (`https://www.frbsf.org/wp-content/uploads/wp2016-11.pdf`); the page numbers of the journal version are not established:
  - natural rate as trend growth plus other determinants, r*(t) = g(t) + z(t): Eq. (6), p. 5;
  - output gap driven by the real short-term rate less the natural rate: Eq. (4), p. 5;
  - steady-state link of the natural rate to trend consumption growth: Eq. (1), p. 3.
  The paper estimates r* with a Kalman filter; it gives no single long-run value, so the `neutral_real_rate` input still needs a cited estimate.
- Housing: Himmelberg, C., Mayer, C. and Sinai, T. (2005), "Assessing High House Prices: Bubbles, Fundamentals and Misperceptions", *Journal of Economic Perspectives* 19(4). Read as Federal Reserve Bank of New York Staff Report no. 218 (September 2005): the user cost u = r_rf + ω − τ(r_m + ω) + δ − g + γ and the no-arbitrage price-to-rent multiple P/R = 1/u, printed page 7 (PDF page 9), unnumbered; the worked illustration (user cost 5.0 %, multiple 20) on printed pages 7 to 8 and the rate-cut case (4.6 %, 21.9) on printed page 8 (PDF page 10). The paper argues that price-to-rent compared with its own long-run mean can mislead when user costs change (printed page 7). The `housing_rent` anchor still uses the long-run mean; `housing_user_cost` and `equilibrium_price_to_rent` give the paper's 1/u multiple as a separate check and reproduce both printed cases.
- Gold against CPI: Erb, C. B. and Harvey, C. R. (2013), "The Golden Dilemma", *Financial Analysts Journal* 69(4), pp. 10-42 (copy read: the journal pages, `https://people.duke.edu/~charvey/Research/Published_Papers/P113_The_golden_dilemma.pdf`, SHA-256 `4ebfa5a2f788f986e289b790a7d0d60a1fe0054f8852274a343abbd8af4c7174`). The paper has no numbered equations. Locators:
  - real price of gold as the nominal price over the CPI; from January 1975 to March 2012 the ratio averaged about 3.2, with a low of 1.46 (March 2001), a high of 8.73 (January 1980) and 7.3 at March 2012; the real price "tends to mean-revert over a period of about 10 years": p. 12;
  - the real price since the start of US gold futures trading: Figure 2, p. 13;
  - gold as a weak inflation hedge over a 10-year horizon: Figure 4 and text, p. 14;
  - initial real price against the subsequent 10-year real return, 1975-2012: Figure 5, p. 15; with reversion to the average of about 3.2 the return is about −6 % a year: p. 15;
  - 10-year gold return by ending real price ratio and inflation rate, from an initial $1,665 and a CPI of 229, annualized as exp[ln(ending/initial)/10] − 1: Table 1 and notes, p. 16. `real_price_reversion` with zero carry and drift reproduces the 0 % and 2 % columns within 0.01 point (`tests/modules/asset_value/test_anchors.py`);
  - the real price of gold, 1791-2012: Figure 7, p. 17.
  The paper deflates by the CPI, as `real_price` does; Cashin, McDermott and Scott use a manufactures unit value index (below). The paper also says the real price "may or may not mean-revert over time" (p. 14), so full reversion stays an assumption.
- Real commodity price cycles: Cashin, P., McDermott, C. J. and Scott, A. (2002), "Booms and slumps in world commodity prices", *Journal of Development Economics* 69(1). Locators are from the working-paper version that was read, IMF Working Paper WP/99/155, November 1999 (`https://www.imf.org/external/pubs/ft/wp/1999/wp99155.pdf`, a 25-page scan without a text layer, SHA-256 `9ffd77b3fefa12c567623df97a0bdb5f71d422e9c169b7548ac27467284fbe1d`); the page numbers of the journal version are not established. The paper has no numbered equations. Locators:
  - data: 36 monthly real commodity price series from IMF *International Financial Statistics*, 1957:1 to 1999:8: p. 6;
  - deflator: each nominal series divided by the unit value index (US dollars) of manufactures exported by 20 developed countries, base 1990 = 100: Appendix II, p. 21. This is not the CPI deflator of `real_price`, so a `real_price_reversion` input built on CPI is not the paper's series;
  - definition of a boom and a slump (trough to peak and peak to trough in the price level, no detrending): pp. 4 and 6; the Bry-Boschan turning-point rules with a minimum phase of 12 months and a minimum cycle of 24 months: pp. 5 and 20 (Appendix I);
  - per-commodity cycle counts, time in slump and largest falls and rises (gold: 5 cycles, 66.0 % of the time in slump, largest fall -52.6 % from 1980:01 to 1986:06): Table 1, p. 7;
  - average phase duration and amplitude per commodity (gold: slumps 48.6 months and -35.0 %, booms 29.0 months and +32.9 %): Table 2, p. 10;
  - averages across the 36 series: slumps 39 months, more than 10 months longer than booms, and a cycle of about 68 months: p. 11; average fall 46 % in slumps and rise 42 % in booms, 1.5 % and 1.7 % a month: p. 12;
  - no duration dependence: the chance that a slump ends does not depend on its age for every commodity, and for booms in all but copper, cotton, hides and fishmeal (Brain-Shapiro test): Table 2, p. 10, and p. 12.
  The paper dates cycles and measures their length and size; it gives no reversion speed toward a long-run mean real price. It cites Cashin, Liang and McDermott (1999) for shocks that persist for several years (p. 3) and for oil shocks found to be permanent (p. 11), which bears on the full-reversion assumption below.
- Building-block return decomposition: Grinold, R. and Kroner, K. (2002), "The Equity Risk Premium", *Investment Insights* 5(3), Barclays Global Investors. The 2002 note gave no usable answer to the build network (the cfapubs.org second-printing URL returns HTTP 403), so its own page locators are not established. Locators are from its shortened and updated version, read on 26 Dec 2026: Grinold, R. C., Kroner, K. F. and Siegel, L. B. (2011), "A Supply Model of the Equity Premium", in Hammond, P. B., Leibowitz, M. L. and Siegel, L. B. (eds), *Rethinking the Equity Risk Premium*, Research Foundation of CFA Institute, pp. 53-70, ISBN 978-1-934667-44-6 (`https://rpc.cfainstitute.org/-/media/documents/book/rf-publication/2011/rf-v2011-n4-full-pdf.pdf`, SHA-256 `3f6ec68ef136eee22b4150fbbb47e4537350ab5aeac0cc489eb1766505caa6ac`). The chapter states that its method "remains largely unchanged" from the 2002 note (p. 54). Locators:
  - equity risk premium as the expected S&P 500 return less the 10-year bond yield over the next 10 years: Eq. (1), p. 54;
  - return as income return plus nominal earnings growth plus repricing: Eq. (2), p. 55; in full, R = D/P − ΔS + i + g + ΔPE (dividend yield, change in shares outstanding, inflation, real earnings growth, change in P/E): Eq. (3), p. 55;
  - the decomposition is an identity, not an assumption: p. 56;
  - historical decomposition of the S&P 500 return, 1926-2010 (income 4.10 %, real EPS growth 1.91 %, inflation 2.99 %, P/E repricing 0.58 %, within-year reinvestment of dividends in the capital-gain index 0.28 %, total 9.87 %): Table 1 and its note b, p. 56. The five printed components sum to 9.86 %, 0.01 point below the printed total, a rounding gap in the table;
  - repricing term: nonzero only if the mispricing is believed to be fully corrected within the 10-year horizon; the 2002 note used −0.75 % a year (citing its p. 15, Chart 8), the 2011 chapter uses zero: pp. 66-67;
  - the built-up forecast, income return 1.98 % plus capital gain 5.05 % = 7.03 %, less a 3.40 % bond yield = 3.6 % premium: pp. 67-68;
  - geometric against arithmetic mean forecasts: Eq. (4), p. 68.
  Eq. (3) adds the terms; the projection below multiplies them. The two agree to first order only, so the product form is this repository's choice, not the paper's.
- Fisher relation: Fisher, I. (1930), *The Theory of Interest*.

## Projection

Annual real return over the horizon H (10 years):

    (1 + income yield) × (1 + real growth) × (1 + price gap) ^ (−1/H) − 1

This is a geometric form of the building-block decomposition. The last factor assumes the whole price gap closes by year H. Full reversion within 10 years is an assumption, not a finding: published work reports slow and uncertain reversion, so treat the range as an illustration of the anchor, not a forecast. Bonds held to maturity and cash omit the factor.

## Scenarios

The input file holds one table of inputs per class. Each scenario lists only the inputs it changes and a cited `basis`:

- `base`: current trends, inputs as given.
- `higher_inflation`: expected inflation raised; the caller sets which yields and growth rates move with it.
- `policy_normalised`: real rates at the long-run neutral rate, with subsidies and price supports removed. The caller sets the inputs, for example a T-bill or bond yield that puts the real yield at neutral, or housing rent growth without support.

The output is ranges, not point promises. In the chart the bar is the base scenario and the whiskers run from the lowest to the highest of the three scenarios.

## Input file layout

```yaml
synthetic: false
horizon_years: 10
source_note: "text printed under the chart"
classes:
  equities:
    method: equity_cape
    inputs: {cape: ..., cape_long_run_mean: ..., real_bond_yield: ..., dividend_yield: ..., real_earnings_growth: ...}
    citations:
      - {source: "publisher, title, date", locator: "table or series id", retrieved: "yyyy-mm-dd"}
scenarios:
  base: {basis: "...", overrides: {}}
  higher_inflation: {basis: "...", overrides: {cash: {expected_inflation: ...}}}
  policy_normalised: {basis: "...", overrides: {...}}
```

An unknown input name, method or class fails the load.

## Fees and tax

An optional `costs` block gives the holder's own fee and tax (issue #45). They are caller inputs: this repository holds no fee schedule or tax rate.

```yaml
costs:
  basis: "where the fee and tax rate come from"   # required unless synthetic: true
  default: {fee_fraction_per_yr: 0.005, tax_rate_fraction: 0.25}
  classes: {cash: {fee_fraction_per_yr: 0.0}}       # per-class overrides
  inflation_fraction_per_yr: {base: 0.02, higher_inflation: 0.05, policy_normalised: 0.02}
```

For a gross real return r, with fee f (a fraction of assets each year), tax rate t on the nominal return, and inflation i:

    g     = (1 + r) × (1 − f)
    N     = g × (1 + i) − 1
    N_tax = N × (1 − t) if N > 0, else N
    r_net = (1 + N_tax) / (1 + i) − 1

The tax falls on the whole nominal return each year, as if it were realised. Deferral of unrealised gains and relief on losses are not modelled. Because the tax falls on the nominal return, the same tax rate takes more of the real return when inflation is higher. Inflation by scenario is required only when a tax rate is above zero.

With a `costs` block, each projection row adds `fee_fraction_per_yr`, `tax_rate_fraction` and `net_real_return_pct_per_yr`. Table 1 uses returns net of fees and tax for every scenario and for the low and high values. The rankings, ranges and return chart use the same net returns. The last column, **Base gross**, shows the gross base return. The first practice point shows how much fees and tax reduce the base return. Income yields are shown before fees and tax.

Without a `costs` block, the report and chart use gross returns throughout.

## Chart

The chart has two panels, each with a single axis. The top panel shows the base real return in %/yr with the scenario whiskers. The bottom panel shows the price against its anchor in %, and cash has no bar because it has no price anchor. Colours come from the Okabe-Ito colour-blind-safe palette. The source note and the education-only statement are printed under the chart.

## Report

`src/assethold/modules/asset_value/report.py` turns the projection into a one-page report (issue #45): Markdown, with HTML built from the same text. It opens with the answer, the classes above and below their anchors and the class with the highest real return in each scenario, then the chart, Table 1 of real returns, the method in brief, the inputs and their sources, seven general practice points each tied to a figure in the report, and a continual-improvement list. A class with no citation is listed as "not established"; a SYNTHETIC input file puts a banner under the title. Build: `python scripts/data/build_asset_value_report.py --inputs <file> --out-dir <dir>`. No report on market data is committed until the #43 and #44 inputs are cited.

## Continual improvement

- [ ] Cited inputs for each class from the #43 tables once committed, with retrieval dates.
- [ ] Page locators of the 2002 Grinold and Kroner note itself; Campbell and Shiller (1998), Holston, Laubach and Williams, Himmelberg, Mayer and Sinai, Cashin, McDermott and Scott (working-paper versions), Erb and Harvey (2013) and Grinold, Kroner and Siegel (2011) are done.
- [ ] Decide whether `real_price_reversion` deflates commodities by CPI or by a manufactures unit value index, as Cashin, McDermott and Scott (1999, Appendix II) do; the anchor and its long-run mean need the same deflator.
- [ ] A read source on how well the excess CAPE yield forecasts 10-year real returns; the definition is now cited (Shiller `ie_data.xls`, column Q).
- [ ] Decide whether the housing anchor moves from the long-run mean of rent-to-price to the user-cost multiple 1/u (Himmelberg, Mayer and Sinai 2005); the user-cost inputs then need cited sources.
- [ ] Partial reversion (a fraction of the gap closed by year H) as a scenario input, once a published reversion speed is cited.
- [ ] Equity growth from a cited long-run real earnings series instead of a caller input.
- [ ] Ranges from historical dispersion of 10-year real returns, alongside the scenario whiskers.
