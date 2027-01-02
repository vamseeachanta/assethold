# Changelog

All notable changes to the AssetHold project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

Changes merged since the repository was published on 25 Dec 2026 with code and abstracted data only. The last number on each line is the pull request; an earlier number names the issue the change belongs to. New entries go here by hand; no release script exists in this repository yet.

### Added

- site_development: dated schedule, delay and recovery search, and development finance for small building projects, with an invented example
- daily_strategy: replay supplied prices offline, describe recent price levels, report missing inputs and check position weights separately (#1, #36)
- asset_classes: `annual_rate` income kind and the `us_equities_shiller` spec entry, built from Shiller's P, D and CPI (part of #43)
- asset_classes: equity total-return index from a price and an annual dividend rate, matching Shiller's column J (part of #43)
- logging: appliance and portfolio reports CLIs configure logging first (part of #14) (#79)
- options, market_alerts: screening_status summary per run (part of #29) (#80)
- public_data: Federal Reserve Board H.15 rate provider, terms read (part of #42) (#78)
- factor_model: read French Data Library factor CSVs (part of #6) (#77)
- projection: per-symbol variance drivers from the historical covariance matrix (part of #13) (#74)
- logging: daily-strategy CLI and watchlist runner configure logging first (part of #14) (#75)
- asset_value: contrast report, Markdown and HTML, from the projection (part of #45) (#76)
- multifamily: rent roll, going-in cap rate and expense ratios (closes #15) (#70)
- projection: terminal outlook table with the caveats (part of #13) (#64)
- factor_model: Newey-West (HAC) standard errors (part of #6) (#65)
- cli: python -m assethold sets up logging before the engine (part of #14) (#62)
- market_hours: extended-hours window and bell buffer keywords (part of #20) (#58)
- factor_model: Fama-French 3- and 5-factor regression (part of #6) (#59)
- risk_metrics: screening_status summary per run (part of #29) (#57)
- asset_value: fundamental anchors, 10-year real ranges and chart per asset class (part of #44) (#56)
- multifamily: Class A/B LP share classes (part of #18) (#46)
- signals: wire insider flags into WatchlistRunner (#22) (#48)
- projection: moving-block bootstrap model for the outlook bands (part of #13) (#52)
- public_data: FRED and Stooq providers behind one interface (part of #42) (#53)
- asset_classes: real total-return indexes with a source sidecar (part of #43) (#55)
- logging: log directory and levels as inputs (part of #14) (#40)

### Fixed

- Replaced measured land examples with synthetic geometry, stripped local paths from stock results and added leak checks for unmarked fixtures and inputs (#136).
- portfolio: one Fidelity ledger preserves distinct fills, reinvestments, open lots and sweep cash, and combines account values for ticker weights and sector totals (part of #30).
- Property and company screens now explain unavailable results, check sales and rent dates, and distinguish assumptions, per-share premiums and building counts (#32, #33).
- Multifamily purchase analysis counts capital calls in returns and uses acquisition and renovation costs for loan-to-cost. Stress cases hold the purchase price fixed, including prices derived from entry NOI. Waterfall tier totals include interim and final distributions (#18, #32).
- Correct opening drawdown, benchmark cash flows, net return rankings and dividend handling. Share return calculations and mark incomplete valuations unavailable (part of #30).
- Performance, drawdown and `simulate_paths` require finite returns. When starting from prices, use `prices.pct_change(fill_method=None).iloc[1:]` to skip the undefined first return and preserve gaps for validation. Omit `prices` in `compute_allocation` to fetch quotes. Passing `None` explicitly now raises `ValueError` (#134).
- public_data: FRED fetch works again; annual tables keep complete years only (part of #43) (#66)
- assethold console script; add write_summary (part of #29) (#47)
- typing: six more files on the blocking mypy list (part of #14) (#49)
- multifamily: cash-flow chart bars start at year 0 (part of #15) (#50)

### Documentation

- data-format pages for Fidelity CSV, market-data caches and daily_strategy.yaml (part of #16) (#82)
- signals: cite public issue #21 for the cache-TTL wiring (closes #21) (#72)
- point the render-charts decision memo and plan at #23, not public #44 (closes #23) (#69)
- data_sources: FRED terms, rate limit and history read from the source (part of #42) (#67)
- multifamily: status notes replace the stale TODO block (part of #18) (#63)
- add the repository Objective section to AGENTS.md and README.md (#60) (#61)
- READMEs for four sub-modules (part of #16) (#54)

### Tests

- repo: every tracked Python file parses (closes #24) (#73)
- ci: guard that every workflow job can resolve the assetutilities sibling (#38) (#71)
- conftest: markers from test location, not name substrings (#37) (#51)

