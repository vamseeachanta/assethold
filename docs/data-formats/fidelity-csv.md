# Fidelity CSV exports

`assethold.portfolio.ingest.parse_csv` reads one Fidelity activity-history export and returns a DataFrame with the normalized columns below. It accepts two layouts and detects the layout from the first three header cells. All examples on this page are SYNTHETIC.

## Layouts

| Layout | First three header cells | Columns, in order |
|---|---|---|
| Old (2020-2021) | Run Date, Account, Action | Run Date, Account, Action, Symbol, Description, Type, Quantity, Price, Commission, Fees, Accrued Interest, Amount, Settlement Date (13) |
| New (2022 on) | Run Date, Account, Account Number | Run Date, Account, Account Number, Action, Symbol, Description, Type, Price, Quantity, Commission, Fees, Accrued Interest, Amount, Settlement Date (14) |

Table 1: the two export layouts. In the old layout Quantity comes before Price; the new layout adds Account Number and puts Price first.

Any other header raises `ValueError`. After the first three cells the parser maps columns by position, not by name, so renamed headers further along the row are not detected.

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

1. A file that raises `ValueError` or `UnicodeDecodeError` is skipped with a printed warning. If no file parses, the call raises `ValueError`.
2. `action_type` is added from `action` by `classify_action`. The tests run in order and the first match wins: `YOU BOUGHT` gives `buy`, `YOU SOLD` gives `sell`, `DIVIDEND` without `REINVESTMENT` gives `dividend`, `REINVESTMENT` gives `reinvestment`, `INTEREST` gives `interest`, `TRANSFER` gives `transfer`, and anything else gives `other`.
3. Rows with the same `run_date`, `account_number`, `symbol` and `amount` count as one transaction. The last one read is kept, so a file later in name order wins. The `prefer_new_format` argument is accepted, but the code does not read it.
4. Symbols listed under `money_market_symbols` in the targets file are dropped unless `exclude_money_market=False`.
5. Rows are sorted by `run_date`.

## Second reader

The daily-strategy report reads the same exports with its own loader, `analysis/daily_strategy/loader.py`. That loader maps columns by header name through `loader.columns` in [daily_strategy.yaml](daily-strategy-yaml.md).

## Where the files live

Exports hold account numbers and real holdings, so they never go into this repository. Keep them in private storage and point the loader at them (see [daily_strategy.yaml](daily-strategy-yaml.md#data-folder)). The fallback folder `data/private/fidelity` is gitignored.
