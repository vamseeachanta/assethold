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

Method sources. Two papers were read on 26 Dec 2026 from their public working-paper versions, and their locators are given below. The other papers were not read (scanned copies without a text layer, or hosts that refused the cloud network), so their equation and page locators are not established:

- CAPE and long-horizon returns: Campbell, J. Y. and Shiller, R. J. (1998), "Valuation Ratios and the Long-Run Stock Market Outlook", *Journal of Portfolio Management* 24(2).
- Neutral real rate: Holston, K., Laubach, T. and Williams, J. C. (2017), "Measuring the natural rate of interest: International trends and determinants", *Journal of International Economics* 108. Read as Federal Reserve Bank of San Francisco Working Paper 2016-11 (December 2016): the natural rate r\* = g + z, Eq. (6), printed page 5 (PDF page 7), with the IS and Phillips-curve equations (4) and (5) on the same page. The paper estimates r\*; this module takes the neutral real rate as a caller input and does not estimate it.
- Housing: Himmelberg, C., Mayer, C. and Sinai, T. (2005), "Assessing High House Prices: Bubbles, Fundamentals and Misperceptions", *Journal of Economic Perspectives* 19(4). Read as Federal Reserve Bank of New York Staff Report no. 218 (September 2005): the user cost u = r_rf + ω − τ(r_m + ω) + δ − g + γ and the no-arbitrage price-to-rent multiple P/R = 1/u, printed page 7 (PDF page 9), unnumbered; the worked illustration (user cost 5.0 %, multiple 20) on printed pages 7 to 8 and the rate-cut case (4.6 %, 21.9) on printed page 8 (PDF page 10). The paper argues that price-to-rent compared with its own long-run mean can mislead when user costs change (printed page 7). The `housing_rent` anchor still uses the long-run mean; `housing_user_cost` and `equilibrium_price_to_rent` give the paper's 1/u multiple as a separate check and reproduce both printed cases.
- Gold against CPI: Erb, C. B. and Harvey, C. R. (2013), "The Golden Dilemma", *Financial Analysts Journal* 69(4).
- Real commodity price reversion: Cashin, P., McDermott, C. J. and Scott, A. (2002), "Booms and slumps in world commodity prices", *Journal of Development Economics* 69(1).
- Building-block return decomposition: Grinold, R. and Kroner, K. (2002), "The Equity Risk Premium", *Investment Insights* 5(3), Barclays Global Investors.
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

## Chart

The chart has two panels, each with a single axis. The top panel shows the base real return in %/yr with the scenario whiskers. The bottom panel shows the price against its anchor in %, and cash has no bar because it has no price anchor. Colours come from the Okabe-Ito colour-blind-safe palette. The source note and the education-only statement are printed under the chart.

## Report

`src/assethold/modules/asset_value/report.py` turns the projection into a one-page report (issue #45): Markdown, with HTML built from the same text. It opens with the answer, the classes above and below their anchors and the class with the highest real return in each scenario, then the chart, Table 1 of real returns, the method in brief, the inputs and their sources, seven general practice points each tied to a figure in the report, and a continual-improvement list. A class with no citation is listed as "not established"; a SYNTHETIC input file puts a banner under the title. Build: `python scripts/data/build_asset_value_report.py --inputs <file> --out-dir <dir>`. No report on market data is committed until the #43 and #44 inputs are cited.

## Continual improvement

- [ ] Cited inputs for each class from the #43 tables once committed, with retrieval dates.
- [ ] Read the remaining method papers (Campbell and Shiller 1998, Erb and Harvey 2013, Cashin, McDermott and Scott 2002, Grinold and Kroner 2002) and add equation and page locators.
- [ ] Decide whether the housing anchor moves from the long-run mean of rent-to-price to the user-cost multiple 1/u (Himmelberg, Mayer and Sinai 2005); the user-cost inputs then need cited sources.
- [ ] Partial reversion (a fraction of the gap closed by year H) as a scenario input, once a published reversion speed is cited.
- [ ] Equity growth from a cited long-run real earnings series instead of a caller input.
- [ ] Ranges from historical dispersion of 10-year real returns, alongside the scenario whiskers.
