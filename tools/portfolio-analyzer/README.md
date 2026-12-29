# Portfolio Returns Analyzer

A small, **deterministic, offline** tool that turns a YAML description of your
investment account(s) into a single self-contained interactive `dashboard.html`
— assessing returns honestly (XIRR + TWR), against a **dollar-matched index
benchmark**, with cash-drag, drawdown, and money-flow views.

All data in this repo is **hypothetical** (see `config.example.yaml`). Bring your
own numbers in a private copy; nothing personal lives here.

## Quick start

```bash
pip install pyyaml                 # the only dependency
python analyze.py config.example.yaml
# -> writes dashboard.html ; open it in any browser (works offline, file://)
```

Use your own data: copy `config.example.yaml` to `config.yaml`, edit it, run
`python analyze.py config.yaml`.

## What you get
- **You vs. the index** — your value vs. the same opening capital and subsequent
  cash flows in the benchmark, + working-capital
  step and deposit/withdrawal markers.
- **Money-flow waterfall** — start → +deposits → −withdrawals → +gains → end.
- **Returns by year** — estimated time-weighted return and annual money-weighted return.
- **New money vs. appreciation**, **cash on sidelines**, **drawdown**.
- Account toggle (each account + combined). Self-contained ECharts (vendored).

## Determinism — reproduce byte-for-byte

This tool is built so **any machine or AI provider reproduces the exact same
output**. The guarantees:

- **No network at run time** — benchmark prices are read from the frozen
  `benchmark_prices.json` (public month-end data). Refresh it only via the
  optional `fetch_prices.py` (the one place that touches the network).
- **No system clock, no randomness** — the "generated" label is the config's
  `as_of`; iteration order is sorted; rounding is fixed; timestamps are UTC-pinned
  (no timezone drift); ECharts is a pinned vendored file.

Verify your run matches the reference example:

```bash
python analyze.py config.example.yaml
sha256sum dashboard.html
# compare against expected_output.sha256 (must match exactly)
```

Run from this checkout with Python 3.8+ and PyYAML. The dashboard imports
`src/assethold/returns.py` directly. (Float math, `json` output, and `round()` are
stable across these; the vendored `echarts.min.js` is byte-pinned.)

## Files
| File | Role |
|---|---|
| `analyze.py` | engine — config + frozen prices → dashboard (deterministic) |
| `config.example.yaml` | hypothetical input; copy & edit for your own portfolio |
| `benchmark_prices.json` | **frozen** month-end benchmark prices (offline, public data) |
| `template.html`, `app.js` | dashboard shell + render layer |
| `echarts.min.js` | vendored chart library (pinned, inlined for offline use) |
| `fetch_prices.py` | optional — regenerate `benchmark_prices.json` from Yahoo (network) |
| `expected_output.sha256` | golden hash of the example `dashboard.html` |

## Input config (Mode A — values + flows)

```yaml
portfolio: { owner: "Jane Investor", as_of: "2025-12-31" }
benchmark: { primary: VOO, cash_rate_apy: 0.045 }
accounts:
  - id: brokerage
    type: taxable
    year_end: { 2019-12-31: 0, 2020-12-31: 32000, ... }   # market value per year end
    cash:     { 2020-12-31: 3000, ... }                   # uninvested cash (optional, for cash-drag)
    external_flows:                                        # deposits (+) / withdrawals (-), exact dates
      - { date: 2020-01-15, amount: 15000 }
```

The engine derives each year's investment gain as `end − start − net_flow`.
Give each account a unique, nonblank text ID. The dashboard reserves
`combined` for the total across accounts. Use finite real numbers for balances
and signed flows, and positive prices for quotes. The opening balance must
be nonnegative. Use calendar dates without times for valuations, cash and
flows. For `portfolio.as_of`, a quoted or unquoted ISO timestamp uses the
calendar date as written. Cash figures require an explicit `cash` entry for
the year. The combined view has no cash schedule, so its cash share is
unavailable.

> Mode B (auto-parse raw broker transaction/statement exports, plus a per-stock
> drilldown) is the planned extension — see issue #67.

## Calculation basis

The first balance includes transactions on that date. The benchmark nets
subsequent flows by date through the final valuation. It trades each net
amount at the latest close on or before that date. The benchmark adds the
members' opening balances as exact fractions of their decimal amounts and
uses the same arithmetic for flows and prices. A full withdrawal leaves
zero even in the combined view. A withdrawal above the available value
makes the comparison unavailable.

The frozen monthly file must cover the last completed calendar month,
including the valuation month on its final day. A close up to three days
before month-end allows for closures. Missing or stale prices suppress the
comparison.

[XIRR](https://support.microsoft.com/en-us/excel/functions/xirr-function)
uses actual days over 365. The solver returns one bracketed root. Cash flows
that change sign repeatedly can have several valid rates.

Annual time-weighted returns are
[Modified Dietz estimates](https://www.gipsstandards.org/standards/gips-standards-for-firms/gips-standards-handbook-for-firms/)
with end-of-day cash flows. Lifetime TWR links all annual estimates
geometrically. A year without positive weighted capital has no defined
return, so lifetime TWR, drawdown and volatility are unavailable. Combined
results require matching valuation dates ending on `portfolio.as_of`.

## Continual improvement

- Support valuations at every external cash flow for exact time-weighted returns.
