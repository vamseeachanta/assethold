# Contributing

This guide covers how a change reaches `main`. The standing rules are in `AGENTS.md` at the repository root and in the 10 rules of fleet-ops `harness/AGENTS.md` that it names. If this page disagrees with `AGENTS.md`, `AGENTS.md` governs. A contract test (`tests/contracts/test_contributing_page.py`) keeps the commands below the same as those in `AGENTS.md`.

## Before you start

- This repository is public. Use only synthetic portfolios and redistributable data, and mark examples SYNTHETIC. Never add names, addresses, account or parcel numbers, real holdings, balances, prices paid, statements, local paths, keys or credentials.
- Keep your own holdings, brokerage exports and property material outside the repository and point the tools at them (see "No personal data in this repository" in `README.md`).
- Do not weaken `scripts/ci/leak_scan.py`.
- Put file and configuration utilities in assetutilities. Its checkout must sit beside this one (`../assetutilities`).

## Making a change

1. Branch from `main`. One issue per pull request.
2. Write the test first and watch it fail on the unchanged code. Tests use mocked or synthetic market data. Mark live calls with the `live_data` marker.
3. Make the smallest correct change. List any new top-level path in `config/repo_structure.yml`.
4. A line under `## [Unreleased]` in `CHANGELOG.md` that names the pull request is recommended.
5. Run the PR check below and open the pull request. Its body should start with what changed, then say `Closes #N` if the issue is complete, or `Part of #N` with a list of what is left.

## PR check

`.github/workflows/ci.yml` runs the tests of the touched modules and the leak scan. Run the same before pushing:

```bash
git diff --name-only origin/main...HEAD | python3 scripts/ci/select_test_targets.py -
uv run python -m pytest -o addopts="" <targets printed above>
python3 scripts/ci/leak_scan.py
uv run python scripts/maintenance/verify_repo_structure.py
```

`python-tests.yml` runs the wider matrix when Python or packaging files change, and every Sunday.

## Where things go

`AGENTS.md` lists the layout: which folder holds which subject, where the example workflows and the workflow registry live, and how the tests mirror the source tree. `docs/architecture.md` has the module map.
