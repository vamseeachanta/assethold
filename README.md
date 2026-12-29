# assethold

assethold analyses long-term holdings in US equities and real estate. It describes recent prices and checks position weights, screens fundamentals, measures portfolio return and risk, and values property.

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

The property workflow requires comparable sales. Set `property.data_as_of` for a historical snapshot. Without `property.screening.min_value`, the workflow reports the estimate with `NO_VERDICT`. The Python valuation engine can also use a county tax assessment as a low-confidence base when no sales are available.

The property screen uses these assumptions. High confidence requires at least three sales, all within 180 days and 1,000 m. The price range across all sales must be at most 20% of their median. Any future sale or sale older than 365 days makes the estimate unavailable.

Omit optional inputs when unknown. In Python, omit `as_of` to use today's date and omit `supplied` in `sale_medians` to derive both medians. Explicit `None` for either argument raises an error.

For covered calls, supply a positive `options.shares` balance and set the premium floor per share with `options.filters.min_premium_per_share`. A bid/ask midpoint exactly on the floor qualifies (0.67 and 0.69 against 0.68). A floor, day count or delta limit that is not a finite, nonnegative number, including quoted text, gives `NOT_AVAILABLE`. The screen does not verify contract size.

## Daily portfolio strategy

This report scores each position in a Fidelity account and writes Markdown and interactive HTML to `reports/daily-strategy/`.

```bash
uv run python -m assethold.analysis.daily_strategy                           # write both reports
uv run python -m assethold.analysis.daily_strategy --no-write                # terminal summary only
uv run python -m assethold.analysis.daily_strategy --compare SYN1,SYN2       # synthetic symbols
uv run python -m assethold.analysis.daily_strategy --config FILE             # use your own settings
```

Settings are read from the first of these that exists:

1. `--config`
2. `$ASSETHOLD_DAILY_STRATEGY_CONFIG`
3. `config/daily_strategy.yaml` (gitignored)
4. `config/daily_strategy.example.yaml` (fictional values)

Keep your own targets and brokerage exports in private storage, never in this repository (see "No personal data in this repository" above).

**No forecasting value has been shown for these price labels.** They describe how low or high a price looks relative to its recent history. Higher scores mean lower relative prices.

| Price label | Score before rounding |
|---|---|
| Far below recent levels | ≥ 0.50 |
| Below recent levels | ≥ 0.20 and < 0.50 |
| Near recent levels | ≥ −0.20 and < 0.20 |
| Above recent levels | ≥ −0.50 and < −0.20 |
| Far above recent levels | < −0.50 |

The score uses 25 parts RSI, 20 parts position in the 52-week range, 20 parts distance from the 50-day average and 15 parts distance from the 200-day average. The engine divides the sum by 80. All four inputs are required. Missing or stale data gives **not available** with a reason.

The weight rule combines each symbol across the selected accounts and compares its share of priced holdings with each configured target and maximum. A missing holding price prevents a portfolio weight calculation. Insider activity and weight limits are separate from the price score. The reader translates old history labels without rewriting the files.

The daily cache can reuse prices for up to **4 calendar days**. Older closes are rejected even if a refresh fails. The intraday option checks file age during market hours. Fundamentals and insider trades have a default cache lifetime of 24 hours.

The live command accepts only today's date. For historical data, use `assethold.analysis.daily_strategy.backtest.replay` with your own adjusted prices. The daily strategy package README explains the input table, benchmarks and ranges.

## Other tools

- [Portfolio returns analyzer](tools/portfolio-analyzer/README.md): an offline dashboard of account returns against an index benchmark.
- [Parcel measurement](docs/guides/parcel-measurement.md) and [land subdivision](docs/guides/land-subdivision.md): land area, plot layout and fill volume.

## Documentation

- [docs/index.md](docs/index.md): API reference home. Build it with `uv run --group docs mkdocs build -f mkdocs.pages.yml`.
- [docs/architecture.md](docs/architecture.md): module map and data flow.
- [docs/README.md](docs/README.md): what each docs folder holds.

Open work is tracked in [GitHub issues](https://github.com/vamseeachanta/assethold/issues). Licence: [MIT](LICENSE).
