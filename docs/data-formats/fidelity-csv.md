# Fidelity CSV exports

`assethold.portfolio.ingest.parse_csv` reads one Fidelity activity-history export and returns a DataFrame with the normalized columns below. It recognizes each field by its header and accepts both layouts below. All examples on this page are SYNTHETIC.

## Layouts

| Layout | First three header cells | Columns, in order |
|---|---|---|
| Old (2020-2021) | Run Date, Account, Action | Run Date, Account, Action, Symbol, Description, Type, Quantity, Price, Commission, Fees, Accrued Interest, Amount, Settlement Date (13) |
| New (2022 on) | Run Date, Account, Account Number | Run Date, Account, Account Number, Action, Symbol, Description, Type, Price, Quantity, Commission, Fees, Accrued Interest, Amount, Settlement Date (14) |

Table 1: the two export layouts. In the old layout Quantity comes before Price; the new layout adds Account Number and puts Price first.

Use `loader.columns` in the daily strategy configuration to map renamed headers. The reader accepts price and amount headers with or without the currency suffix.

## Column mapping

| Normalized column | Old layout source | New layout source | Parsed as |
|---|---|---|---|
| `run_date` | Run Date | Run Date | date, `MM/DD/YYYY` |
| `account` | Account | Account | text, quotes removed |
| `account_number` | taken from Account (pattern `[A-Z]?\d{5,}`) | Account Number | text |
| `action` | Action | Action | text |
| `symbol` | Symbol | Symbol | text |
| `description` | Description | Description | text |
| `type` | Type | Type | text |
| `price` | Price (column 8) | Price (column 8) | number |
| `quantity` | Quantity (column 7) | Quantity (column 9) | number |
| `commission` | Commission | Commission | number |
| `fees` | Fees | Fees | number |
| `accrued_interest` | Accrued Interest | Accrued Interest | number |
| `amount` | Amount | Amount | number |
| `settlement_date` | Settlement Date | Settlement Date | date, `MM/DD/YYYY` |

Table 2: normalized columns (`NORMALIZED_COLUMNS`). Each row also gets `source_file`, the name of the file it came from.

- Numbers lose `$`, commas and spaces. A blank cell, `--` or text that is not a number becomes empty, not zero.
- A date that does not match `MM/DD/YYYY` becomes empty.
- Short rows are padded with empty cells.

## What the parser skips

- A UTF-8 byte-order mark at the start of the file.
- Lines before the first line that starts with `Run Date`.
- Blank lines and the disclaimer footer: lines starting with `"informational purposes`, `"Brokerage services`, `"recommendation for`, `"exported and is subject`, `"purposes. For more`, `"Financial Services`, `"Fidelity Insurance` or `Date downloaded`.

## Loading a folder

`load_all_csvs(data_dir)` reads every `*.csv` in the folder in name order.

Rows match across exports by date, account number (or label if absent), symbol, action type, quantity, price and amount. Transfers, blank-symbol rows and unclassified actions also match on action text. The reader numbers identical rows within each file before matching them. If one file contains two identical fills and another repeats either or both, the ledger keeps two. By default the new layout wins a match. Rows replay by run date in stable order.

## Positions and cash

The daily strategy, portfolio workflow and annual cash-flow tables use `assethold.portfolio.ledger.Ledger`. A purchase or reinvestment opens a lot in its own account. A partial sale reduces each open lot proportionally to preserve average cost. A full sale clears the lots. The strategy combines the remaining shares across accounts and uses current market prices to compute ticker weights.

The ledger tracks cash by account. Sweep purchases add cash and redemptions subtract it. For accounts with sweeps, the sweep balance already represents transfers into the sweep. For other accounts the ledger keeps explicit cash movements. The default `load_all_csvs` view labels sweep rows `CASH`. Use `exclude_money_market=False` to retain their original symbols. Annual tables report signed transaction amounts, so the debit funding a sweep has the opposite sign to the increase in sweep cash.

## Valuation dates

The portfolio workflow uses today unless `portfolio.as_of` specifies a historical valuation date. Supply `portfolio.prices_as_of` for market prices and optionally `portfolio.sectors` for an offline symbol-to-sector map. The daily strategy uses the last close date. Both allow the daily reader's four-calendar-day weekend and holiday buffer for quotes and the most recent export for each account. The reader uses the download footer when present and file modification time otherwise. Copying an undated export can change that time.

An incomplete or stale valuation reports `not available` with the reason. The workflow records `FAIL` and replaces any prior output tables with that reason.

## Where the files live

Exports hold account numbers and real holdings, so they never go into this repository. Keep them in private storage and point the loader at them (see [daily_strategy.yaml](daily-strategy-yaml.md#data-folder)). The fallback folder `data/private/fidelity` is gitignored.

## Continual improvement

Keep paired synthetic exports for future layout changes so the account and combined totals can be checked together.
