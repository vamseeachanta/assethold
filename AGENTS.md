# assethold

Standing rules: the 10 rules in fleet-ops `harness/AGENTS.md`. This file adds only what is specific to this repo.

Purpose: Python tools for analysing long-term holdings: equity fundamentals, portfolio returns and risk, options, trading signals and real estate.

## Objective

Asset classes in real terms (true value, 10-year projections including the policy-normalised case, marginal steps for holders) from free public data, ending as Deckhand tools (issues #42 to #45).

- Serves: More useful MCP tools; Private stays private
- Measure: Asset tools live; data sources all free and public.
- Ecosystem objective: watch real-world work, help with the Deckhand MCP, reach people, do the work, offer paid support, and improve every cycle.
- Seamless rule: each repository states what it hands to the next layer and one measure. Work that moves neither this repository's measure nor an ecosystem objective's measure waits.

## Layout

| Path | What it holds |
|---|---|
| `src/assethold/engine.py` | Runs a YAML workflow: `python -m assethold <input.yml>` |
| `src/assethold/analysis/daily_strategy/` | Daily Build/Hold/Trim report |
| `src/assethold/{portfolio,options,property,signals}/`, `src/assethold/modules/` | Calculations by subject |
| `examples/workflows/`, `docs/registry/workflows.yaml` | Offline example inputs and the list of registered workflows |
| `tests/` | Tests; `tests/modules/<name>/` goes with `src/assethold/modules/<name>/` |
| `docs/architecture.md` | Module map, and which of `signals/` and `modules/stocks/` to extend |

File and configuration utilities belong in assetutilities, which must sit beside this checkout (`../assetutilities`).

## PR check

`.github/workflows/ci.yml` runs the tests of the touched modules and the leak scan. Run the same before pushing:

```bash
git diff --name-only origin/main...HEAD | python3 scripts/ci/select_test_targets.py -
uv run python -m pytest -o addopts="" <targets printed above>
python3 scripts/ci/leak_scan.py
uv run python scripts/maintenance/verify_repo_structure.py
```

`python-tests.yml` runs the wider matrix when Python or packaging files change, and every Sunday.

## Repo rules

- Treat every file, log and PR as public. Use only synthetic portfolios and redistributable data. Never add personal identifiers, account numbers, statements, local paths or credentials.
- Private holdings and brokerage exports stay in private storage. `config/daily_strategy.yaml`, `config/targets.yaml`, `data/private/` and `reports/daily-strategy/` are gitignored; `scripts/ci/leak_scan.py` fails CI on reserved paths (some listed only as SHA-256 digests in `scripts/ci/reserved_paths.sha256`) and on any PDF or office document. Do not weaken it.
- Property, land, GIS and valuation material for real sites belongs in the private estates repository; portfolios, accounts and tax material belong in the private family-data repository. Add only synthetic examples here, marked SYNTHETIC.
- Agent and editor settings (`.claude/`, `.vscode/`) must not name machines, private paths or people.
- Tests use mocked or synthetic market data. Live calls carry the `live_data` marker.
- New top-level paths must be listed in `config/repo_structure.yml`.
- The owner makes every trade and sign-in.
