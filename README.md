# assethold

assethold analyses long-term holdings in US equities and real estate. It gives a daily Build, Hold or Trim signal for each position, screens fundamentals, measures portfolio return and risk, and values property.

## Objective

Asset classes in real terms (true value, 10-year projections including the policy-normalised case, marginal steps for holders) from free public data, ending as Deckhand tools (issues #42 to #45).

- Serves: More useful MCP tools; Private stays private
- Measure: Asset tools live; data sources all free and public.
- Ecosystem objective: watch real-world work, help with the Deckhand MCP, reach people, do the work, offer paid support, and improve every cycle.
- Seamless rule: each repository states what it hands to the next layer and one measure. Work that moves neither this repository's measure nor an ecosystem objective's measure waits.

## No personal data in this repository

This repository holds code, documentation and synthetic or public example data only. It contains no real holdings, accounts, statements, tax records, property addresses, parcels, coordinates, valuations, names or contact details. Every example and test fixture is synthetic and says so. You bring your own data: keep it outside the repository and point the tools at it.

| To use your own | Set |
|---|---|
| Daily-strategy settings and targets | `--config FILE` or `ASSETHOLD_DAILY_STRATEGY_CONFIG` |
| Brokerage transaction exports | `FIDELITY_DATA_DIR`, or `ASSETHOLD_PRIVATE_DATA_ROOT` (reads `_finance/fidelity/` under it) |
| Portfolio target allocation | `ASSETHOLD_TARGETS_CONFIG` (else `config/targets.yaml`, gitignored, else the synthetic `config/targets.example.yaml`) |
| Market-data cache folder | `ASSETHOLD_CACHE_DIR` |
| SEC EDGAR contact (required by the SEC) | `ASSETHOLD_SEC_USER_AGENT`, e.g. `"Jane Doe jane@example.com"` |
| Area of interest for land maps | `--aoi FILE` (template: `config/gis/aoi/example_synthetic.yaml`) |
| Site roster for imagery review | `--roster FILE --docs-root DIR --out DIR` |
| Land-portal probe output | `--out DIR` or `ASSETHOLD_GIS_STATUS_DIR` |

`scripts/ci/leak_scan.py` runs in CI and fails if a reserved private path, an owner email address, a PDF or office document, or a pattern from the `LEAK_SCAN_EXTRA_PATTERNS` secret appears in the tree.

## Install

Python 3.11.5 or later. Clone assetutilities beside this repository first; `uv` reads it from `../assetutilities`.

```bash
git clone https://github.com/vamseeachanta/assetutilities.git ../assetutilities
uv sync
```

## Run an example workflow

A workflow is a YAML input file. The examples run offline on synthetic data and write to the `outputs/` folder beside the input.

```bash
uv run python -m assethold examples/workflows/portfolio/input.yml
```

| Example in `examples/workflows/` | What it gives |
|---|---|
| `portfolio/` | Positions and allocation from a transaction file |
| `risk-metrics/` | Risk metrics from a returns file |
| `fundamentals/` | Ranked fundamentals screen |
| `dividend-forecast/` | Dividend forecast |
| `options/` | Covered-call opportunities |
| `property/` | Property valuation |
| `market-alerts/` | Market alerts |
| `factor-model/` | Fama-French 3-factor fit from synthetic factor and return files |

The full list, with outputs, is in [docs/registry/workflows.yaml](docs/registry/workflows.yaml).

## Dividend calendar

Run `uv run python -m assethold.portfolio.reports CSV_DIRECTORY --config TARGETS_FILE` with your private exports and targets. The terminal report shows ex-dates in the next 30 days, dividend growth per share over the last 12 months versus the previous 12, and estimated income for next month, next quarter and the coming 12 months.

The report uses yfinance calendar dates when available. It labels dates inferred from a regular payout history as estimated. Verify those dates with the issuer. Income uses current shares (including recorded reinvestments) and the last dividend per share. Totals exclude missing estimates and use ex-dates, so cash may arrive later. The local `data/cache/dividends/` cache expires after 24 hours and is ignored by Git.

For symbols with a configured `dca_cadence`, the report flags an ex-date on or before the next scheduled purchase. Only explicit buys reset that schedule. The alert places no orders.

## Daily portfolio strategy

This report scores each position in a Fidelity account and writes Markdown and interactive HTML to `reports/daily-strategy/`.

```bash
uv run python -m assethold.analysis.daily_strategy                           # write both reports
uv run python -m assethold.analysis.daily_strategy --no-write                # terminal summary only
uv run python -m assethold.analysis.daily_strategy --compare AAPL,MSFT,NVDA  # add other tickers
uv run python -m assethold.analysis.daily_strategy --config FILE             # use your own settings
```

Settings are read from the first of these that exists:

1. `--config`
2. `$ASSETHOLD_DAILY_STRATEGY_CONFIG`
3. `config/daily_strategy.yaml` (gitignored)
4. `config/daily_strategy.example.yaml` (fictional values)

Keep your own targets and brokerage exports in private storage, never in this repository (see "No personal data in this repository" above).

| Signal | Score | Meaning |
|---|---|---|
| STRONG BUILD | above 0.50 | Strong case to add |
| BUILD | 0.20 to 0.50 | Consider adding |
| HOLD | -0.20 to 0.20 | No action |
| TRIM | -0.50 to -0.20 | Consider reducing |
| STRONG TRIM | below -0.50 | Strong case to reduce |

The score is a weighted sum. If an input is missing, the other weights are scaled up to total 100 %:

| Input | Weight | Reads as build when |
|---|---|---|
| RSI momentum | 25 % | RSI is below 30 |
| 52-week position | 20 % | Price is near the 52-week low |
| Price against 50-day average | 20 % | Price is below the average |
| Price against 200-day average | 15 % | Price is below the average |
| Insider trend, 90 days | 10 % | Open-market purchases exceed sales |
| Portfolio weight | 10 % | The position is below its target weight |

A position set to `managed` uses the full range. A position set to `trim_only` never shows a build signal.

Holdings come from Fidelity transaction files. Prices, fundamentals and SEC Form 4 insider trades come from yfinance. Prices are cached for 4 hours; fundamentals and insider trades for 24 hours.

## Other tools

- [Portfolio returns analyzer](tools/portfolio-analyzer/README.md): an offline dashboard of account returns against an index benchmark.
- [Parcel measurement](docs/guides/parcel-measurement.md) and [land subdivision](docs/guides/land-subdivision.md): land area, plot layout and fill volume.

## Documentation

- [docs/index.md](docs/index.md): API reference home. Build it with `uv run --group docs mkdocs build -f mkdocs.pages.yml`.
- [docs/architecture.md](docs/architecture.md): module map and data flow.
- [docs/README.md](docs/README.md): what each docs folder holds.

Open work is tracked in [GitHub issues](https://github.com/vamseeachanta/assethold/issues). Licence: [MIT](LICENSE).
