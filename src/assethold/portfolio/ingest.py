# ABOUTME: Fidelity CSV transaction parser supporting both old (2020-2021) and new (2022+) formats.
# ABOUTME: Normalizes column layout, handles BOM/footers, deduplicates overlapping file exports.

from __future__ import annotations

import csv
import os
import re
from datetime import date, datetime
from pathlib import Path
from typing import Optional

import pandas as pd
import yaml

# Column names after normalization — every row will have these.
NORMALIZED_COLUMNS = [
    "run_date",
    "account",
    "account_number",
    "action",
    "symbol",
    "description",
    "type",
    "price",
    "quantity",
    "commission",
    "fees",
    "accrued_interest",
    "amount",
    "settlement_date",
]

# Lines starting with these are Fidelity footer disclaimers.
_FOOTER_MARKERS = (
    '"informational purposes',
    '"Brokerage services',
    '"recommendation for',
    '"exported and is subject',
    '"purposes. For more',
    '"Financial Services',
    '"Fidelity Insurance',
    "Date downloaded",
)


TARGETS_CONFIG_ENV = "ASSETHOLD_TARGETS_CONFIG"


def resolve_targets_path(config_path: Optional[Path] = None) -> Path:
    """Return the targets file to use.

    Order: the explicit path, then ``$ASSETHOLD_TARGETS_CONFIG``, then
    ``config/targets.yaml`` (gitignored - your own copy), then the synthetic
    ``config/targets.example.yaml`` shipped with the repository. Keep your real
    targets in private storage and point the environment variable at them.
    """
    if config_path is not None:
        return Path(config_path)
    env = os.environ.get(TARGETS_CONFIG_ENV)
    if env:
        return Path(env)
    config_dir = Path(__file__).resolve().parents[3] / "config"
    own = config_dir / "targets.yaml"
    return own if own.is_file() else config_dir / "targets.example.yaml"


def load_config(config_path: Optional[Path] = None) -> dict:
    """Load the portfolio targets file (see :func:`resolve_targets_path`)."""
    with open(resolve_targets_path(config_path)) as f:
        config: dict = yaml.safe_load(f)
    return config


def _is_footer_line(line: str) -> bool:
    """True if this line is part of the Fidelity disclaimer footer."""
    stripped = line.strip()
    if not stripped:
        return True
    return any(stripped.startswith(marker) for marker in _FOOTER_MARKERS)


def _clean_numeric(val: str) -> Optional[float]:
    """Parse a numeric string, stripping $, commas, and whitespace."""
    if val is None:
        return None
    cleaned = str(val).strip().replace("$", "").replace(",", "")
    if not cleaned or cleaned == "--":
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_date(val: str) -> Optional[datetime]:
    """Parse MM/DD/YYYY date string."""
    stripped = str(val).strip()
    if not stripped:
        return None
    try:
        return datetime.strptime(stripped, "%m/%d/%Y")
    except ValueError:
        return None


def _extract_account_number_old(account_field: str) -> str:
    """Extract account number from old-format Account field.

    Old format embeds the number: '"Individual" X00000001' or '"EXAMPLE EMPLOYER" 00001'.
    """
    cleaned = account_field.strip().strip('"')
    match = re.search(r"[A-Z]?\d{5,}", cleaned)
    return match.group(0) if match else ""


def classify_action(action: str) -> str:
    """Classify a Fidelity action string into a canonical type.

    Returns one of: 'buy', 'sell', 'dividend', 'reinvestment', 'interest',
    'transfer', 'other'.
    """
    upper = action.upper().strip()
    if "YOU BOUGHT" in upper or "PURCHASE INTO CORE ACCOUNT" in upper:
        return "buy"
    if "YOU SOLD" in upper or "REDEMPTION FROM CORE ACCOUNT" in upper:
        return "sell"
    if "DIVIDEND" in upper and "REINVESTMENT" not in upper:
        return "dividend"
    if "REINVESTMENT" in upper:
        return "reinvestment"
    if "INTEREST" in upper:
        return "interest"
    if "TRANSFERRED" in upper or "TRANSFER" in upper:
        return "transfer"
    return "other"


# Fidelity's two layouts differ in column order and the Account Number field.
_NUMERIC = ("quantity", "price", "commission", "fees", "accrued_interest", "amount")
_DEFAULT_SWEEPS = {"SPAXX", "QPIGQ", "FCASH", "FDRXX", "CASH"}


def _headers(config: dict) -> dict[str, str]:
    names = {key: key.replace("_", " ").title() for key in NORMALIZED_COLUMNS}
    names.update(config.get("columns", {}))
    return {label.removesuffix(" ($)"): key for key, label in names.items()}


def normalize_rows(raw: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Map either Fidelity layout or configured headers to the ledger schema."""
    fields = _headers(config)
    raw = raw.rename(
        columns=lambda name: fields.get(name.strip().removesuffix(" ($)"), name)
    )
    required = {"run_date", "account", "action", "amount"}
    if not required.issubset(raw):
        missing = ", ".join(sorted(required.difference(raw)))
        raise ValueError(f"not available: missing CSV columns {missing}")
    df = raw.reindex(columns=NORMALIZED_COLUMNS).astype("string").fillna("")
    for key in NORMALIZED_COLUMNS:
        df[key] = df[key].str.strip()
    if "account_number" not in raw:
        df["account_number"] = df["account"].map(_extract_account_number_old)
    for key in _NUMERIC:
        df[key] = df[key].map(_clean_numeric).astype(float)
    for key in ("run_date", "settlement_date"):
        df[key] = pd.to_datetime(df[key], format="%m/%d/%Y", errors="coerce")
    return df


def parse_csv(filepath: Path, *, config: Optional[dict] = None) -> pd.DataFrame:
    """Read a Fidelity export, including BOM, preamble and disclaimer handling."""
    config = config or {}
    lines = filepath.read_text(encoding="utf-8-sig").splitlines()
    fields = _headers(config)
    header = next(
        (
            i
            for i, line in enumerate(lines)
            if fields.get(line.split(",")[0].strip().strip('"')) == "run_date"
        ),
        None,
    )
    if header is None:
        raise ValueError("not available: missing Fidelity CSV header")
    reader = csv.reader(line for line in lines[header:] if not _is_footer_line(line))
    names = next(reader)
    rows = [dict(zip(names, row)) for row in reader if any(c.strip() for c in row)]
    if not rows:
        raise ValueError("not available: empty Fidelity export")
    raw = pd.DataFrame.from_records(rows, columns=names)
    df = normalize_rows(raw, config)
    df["source_file"] = filepath.name
    df["new_format"] = "account_number" in {fields.get(c.strip()) for c in names}
    # The last trade can be years older than a freshly downloaded statement.
    downloaded = next(
        (line for line in lines if line.strip().startswith("Date downloaded")), None
    )
    if downloaded:
        match = re.search(r"\d{1,2}/\d{1,2}/\d{4}", downloaded)
        stamp = _parse_date(match.group()) if match else None
        if stamp is None:
            raise ValueError("not available: invalid download date")
        df["export_date"] = stamp.date()
    else:
        df["export_date"] = date.fromtimestamp(filepath.stat().st_mtime)
    return df


def prepare_transactions(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Classify transactions before matching rows across exports."""
    df = df.copy()
    if df.run_date.isna().any():
        raise ValueError("not available: missing or invalid run date")
    if df.account.eq("").any() or df.action.eq("").any():
        raise ValueError("not available: missing account or action")
    df["account_id"] = df.account_number.where(df.account_number.ne(""), df.account)
    patterns = config.get("employee_account_patterns", ["EMPLOYEE INV"])
    plan = os.environ.get("ASSETHOLD_EMPLOYER_PLAN_ACCOUNT")
    if plan:
        patterns = [*patterns, plan]
    df["employee"] = df.account.map(
        lambda a: any(p.upper() in a.upper() for p in patterns)
    )
    fund = df.employee & df.symbol.eq("")
    df.loc[fund, "symbol"] = df.loc[fund, "description"]

    df["action_type"] = df.action.map(classify_action)
    for kind in ("buy", "sell"):
        prefixes = tuple(p.upper() for p in config.get(f"{kind}_action_prefixes", []))
        selected = df.action.str.upper().str.startswith(prefixes)
        df.loc[selected & df.action_type.ne("reinvestment"), "action_type"] = kind

    sweeps = _DEFAULT_SWEEPS.union(
        config.get("money_market_symbols", []), config.get("skip_tickers", [])
    )
    df["sweep"] = df.symbol.str.upper().isin(
        sweeps
    ) | df.action.str.upper().str.contains("CORE ACCOUNT", regex=False)
    return df


def load_exports(
    paths: list[Path], *, config: dict, prefer_new_format: bool = True
) -> pd.DataFrame:
    """Return the multiset union of exports, retaining repeated fills within a file."""
    if not paths:
        raise FileNotFoundError("not available: No CSV files found")
    frames = []
    for index, path in enumerate(paths):
        try:
            frame = parse_csv(path, config=config)
        except (OSError, UnicodeError, csv.Error) as exc:
            raise ValueError("not available: unreadable Fidelity export") from exc
        frame["_file"] = index
        frames.append(frame)
    df = prepare_transactions(pd.concat(frames, ignore_index=True), config)
    # Keep coverage even if every row in the newest download is a duplicate.
    df["export_date"] = df.groupby("account_id").export_date.transform("max")
    key = [
        "run_date",
        "account_id",
        "symbol",
        "action_type",
        "quantity",
        "price",
        "amount",
    ]
    # Distinct unclassified actions or cash movements must not collide.
    df["_action"] = df.action.str.upper().where(
        df.action_type.isin(["other", "transfer"]) | df.symbol.eq(""), ""
    )
    key.append("_action")
    df["_occurrence"] = df.groupby([*key, "_file"], dropna=False, sort=False).cumcount()
    if prefer_new_format:
        df = df.sort_values("new_format", ascending=False, kind="stable")
    df = df.drop_duplicates([*key, "_occurrence"])
    df = df.drop(columns=["_file", "_action", "_occurrence", "new_format"])
    return df.sort_values("run_date", kind="stable").reset_index(drop=True)


def load_all_csvs(
    data_dir: Path,
    *,
    exclude_money_market: bool = True,
    config: Optional[dict] = None,
    prefer_new_format: bool = True,
) -> pd.DataFrame:
    """Load a directory. By default expose sweep rows as CASH, retaining their amounts."""
    if not data_dir.is_dir():
        raise FileNotFoundError("not available: Fidelity data directory not found")
    df = load_exports(
        sorted(data_dir.glob("*.csv")),
        config=load_config() if config is None else config,
        prefer_new_format=prefer_new_format,
    )
    if exclude_money_market:
        df.loc[df.sweep, "symbol"] = "CASH"
    return df
