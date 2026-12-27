"""Free public data providers behind one small interface (issue #42).

Two interfaces:

* :class:`SeriesProvider` returns one dated economic series (CPI, rates,
  house price indexes, commodity prices) as a ``pandas.Series``.
* :class:`PriceProvider` returns daily OHLCV prices for an equity or ETF as a
  ``pandas.DataFrame`` with columns ``Date, Open, High, Low, Close, Volume``.

Implementations:

* :class:`FredSeriesProvider` reads the FRED ``fredgraph.csv`` download,
  which needs no API key.
* :class:`StooqPriceProvider` reads the Stooq daily CSV download.
* :class:`FedH15SeriesProvider` reads H.15 interest rates from the Federal
  Reserve Board's Data Download Program, the original publisher.
* :class:`BlsSeriesProvider` reads BLS series (CPI-U) from the BLS Public
  Data API v1, the original publisher; no key is needed.
* :class:`FhfaHpiSeriesProvider` reads the FHFA quarterly all-transactions
  house price index file for the US and census divisions, the original
  publisher.
* :class:`WorldBankPinkSheetSeriesProvider` reads monthly commodity prices
  (gold, crude oil and others) from the World Bank Pink Sheet workbook, the
  original publisher.
* :class:`WorldBankPinkSheetIndexProvider` reads the monthly commodity price
  indexes (2010 = 100) from the ``Monthly Indices`` sheet of the same workbook.
* :class:`UsdaErsFarmIncomeWealthProvider` reads annual US and state farm
  income and balance-sheet series (for example the Dec. 31 value of farm
  real estate) from the USDA ERS Farm Income and Wealth Statistics release
  file, the original publisher.
* :class:`ShillerIeDataSeriesProvider` reads the monthly US stock market
  inputs (S&P composite price, dividend, earnings, CPI and the long rate)
  from sheet ``Data`` of R. J. Shiller's ``ie_data.xls``.
* :class:`FixtureSeriesProvider` and :class:`FixturePriceProvider` serve
  in-memory data for tests and offline runs.

Network access goes through an injected ``fetch_text(url) -> str`` callable
(``fetch_bytes(url) -> bytes`` for the Pink Sheet workbook), so
tests run on fixtures and CI makes no network call. The terms of use, rate
limits and history length of each source are recorded in
``docs/data_sources.md``.

:func:`cached_series` and :func:`cached_prices` route a provider call through
the stock-data cache and fallback pipeline (``modules/stocks/cache.py``).
"""

from __future__ import annotations

import datetime as dt
import io
import json
import math
import re
import urllib.request
import zipfile
from typing import Callable, Mapping, Optional, Protocol, runtime_checkable

import pandas as pd

FetchText = Callable[[str], str]

FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
STOOQ_CSV_URL = "https://stooq.com/q/d/l/?s={symbol}&i=d"
FED_DDP_CSV_URL = (
    "https://www.federalreserve.gov/datadownload/Output.aspx?rel={release}"
    "&series={package}&lastobs=&from=&to=&filetype=csv&label=include&layout=seriescolumn"
)

# Data Download Program package ids, read from the H.15 "Choose" page
# (https://www.federalreserve.gov/datadownload/Choose.aspx?rel=H15) on 26 Dec
# 2026. The Treasury constant maturities package holds the daily nominal
# yields RIFLGFCM01_N.B (1-month) to RIFLGFCY30_N.B (30-year), percent per year.
H15_PACKAGES = {
    "treasury_constant_maturities": "bf17364827e38702b42a58cf8eaa3f78",
}

# BLS Public Data API v1 (no key). Its reply to a longer span says "Year range
# has been reduced to the system-allowed limit of 10 years" (observed 26 Dec
# 2026), so the provider asks for 10-year windows.
BLS_API_V1_URL = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
BLS_MAX_YEARS = 10
# FHFA quarterly all-transactions index, US and census divisions; no header
# row, columns place, year, quarter, index (USA 1980 Q1 = 100.00). Read 26 Dec
# 2026 from https://www.fhfa.gov/data/hpi ("Quarterly All-Transactions Indexes").
FHFA_HPI_AT_US_CENSUS_URL = (
    "https://www.fhfa.gov/hpi/download/quarterly_datasets/hpi_at_us_and_census.csv"
)

# World Bank Commodity Price Data (the Pink Sheet), monthly prices in nominal
# US dollars. The link "Monthly prices" on
# https://www.worldbank.org/en/research/commodity-markets pointed here on 26 Dec
# 2026 (file "Updated on December 02, 2026"). The document id changes with each
# release; an older id still serves the January 2025 file, so pass the current
# link as ``url`` rather than trusting this default to be the latest.
PINK_SHEET_MONTHLY_URL = (
    "https://thedocs.worldbank.org/en/doc/74e8be41ceb20fa0da750cda2f6b9e4e-0050012026"
    "/related/CMO-Historical-Data-Monthly.xlsx"
)
PINK_SHEET_PRICES_SHEET = "Monthly Prices"
PINK_SHEET_INDICES_SHEET = "Monthly Indices"  # commodity price indexes, 2010 = 100
PINK_SHEET_MISSING = "\u2026"  # the workbook writes "…" for a month without a price

# R. J. Shiller, "Stock Market Data Used in Irrational Exuberance", the
# ``ie_data.xls`` download linked from shillerdata.com (read 27 Dec 2026;
# file last saved 4 Sep 2024). The workbook carries no licence; its
# ``Disclaimer`` sheet says the data were "developed by Robert J. Shiller using
# various public sources". Reading it needs the ``xlrd`` package (.xls).
SHILLER_IE_DATA_URL = (
    "https://img1.wsimg.com/blobby/go/e5e77e0b-59d1-44d9-ab25-4763ac982e53/"
    "downloads/ie_data.xls"
)
SHILLER_DATA_SHEET = "Data"
# Series id -> label in the last header row of sheet Data, for the source
# inputs (columns B to E and G). Derived columns (real prices, CAPE, returns)
# are Shiller's computations and are not served.
SHILLER_INPUT_COLUMNS = {"P": "P", "D": "D", "E": "E", "CPI": "CPI", "GS10": "Rate GS10"}

# USDA ERS Farm Income and Wealth Statistics, all US and state series in one
# CSV (zipped). The page "Data Files: U.S. and State-Level Farm Income and
# Wealth Statistics" (updated 12/2/2026) linked this release on 27 Dec 2026.
# The media id changes with each release; pass the current link as ``url``.
USDA_ERS_FARM_INCOME_WEALTH_URL = (
    "https://www.ers.usda.gov/media/30472/december-2-2026-release.zip"
)

OHLCV_COLUMNS = ["Date", "Open", "High", "Low", "Close", "Volume"]

_SERIES_ID_RE = re.compile(r"^[A-Za-z0-9_.]+$")
_SYMBOL_RE = re.compile(r"^[A-Za-z0-9_.^-]+$")
_BLS_SERIES_RE = re.compile(r"^[A-Z0-9]+$")
_ERS_KEY_RE = re.compile(r"^[A-Z0-9-]{8,16}$")
_FHFA_PLACE_RE = re.compile(r"^[A-Z_]+$")
_DDP_SERIES_RE = re.compile(r"^[A-Z0-9_]+\.[A-Z]$")
_PINK_SERIES_RE = re.compile(r"^[A-Za-z0-9 ,.()&/'*-]+$")
_PINK_PERIOD_RE = re.compile(r"^(\d{4})M(0[1-9]|1[0-2])$")
_PINK_UNIT_RE = re.compile(r"^\((.+)\)$")
_PINK_BASE_RE = re.compile(r"\b(\d{4})\s*=\s*100\b")
_TTL_SERIES = 24 * 3600  # economic series update daily at most


# FRED drops requests whose User-Agent is a bare token (no reply, read
# timeout; observed 25 Dec 2026) and answers the "product/version (+url)" form.
USER_AGENT = "assethold/0.1 (+https://github.com/vamseeachanta/assethold)"


PostJson = Callable[[str, dict], str]


def urllib_post_json(url: str, payload: dict, timeout: float = 30.0) -> str:
    """Default poster: HTTPS POST of a JSON body, no credentials, no cookies."""
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https URL
        return resp.read().decode("utf-8")


def urllib_fetch_text(url: str, timeout: float = 30.0) -> str:
    """Default fetcher: plain HTTPS GET, no credentials, no cookies."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https URLs
        return resp.read().decode("utf-8")


FetchBytes = Callable[[str], bytes]


def urllib_fetch_bytes(url: str, timeout: float = 60.0) -> bytes:
    """Default binary fetcher: plain HTTPS GET, no credentials, no cookies."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - https URL checked by caller
        return resp.read()


@runtime_checkable
class SeriesProvider(Protocol):
    def get_series(
        self, series_id: str, start: Optional[str] = None, end: Optional[str] = None
    ) -> pd.Series: ...


@runtime_checkable
class PriceProvider(Protocol):
    def get_daily_prices(
        self, symbol: str, start: Optional[str] = None, end: Optional[str] = None
    ) -> pd.DataFrame: ...


def _slice_series(s: pd.Series, start: Optional[str], end: Optional[str]) -> pd.Series:
    if start is not None:
        s = s[s.index >= pd.Timestamp(start)]
    if end is not None:
        s = s[s.index <= pd.Timestamp(end)]
    return s


def _slice_frame(df: pd.DataFrame, start: Optional[str], end: Optional[str]) -> pd.DataFrame:
    if start is not None:
        df = df[df["Date"] >= pd.Timestamp(start)]
    if end is not None:
        df = df[df["Date"] <= pd.Timestamp(end)]
    return df.reset_index(drop=True)


def parse_fred_csv(text: str, series_id: str) -> pd.Series:
    """Parse a FRED ``fredgraph.csv`` reply into a float series indexed by date.

    FRED writes ``.`` for a missing observation; it becomes NaN. The date
    column is ``observation_date`` (current layout) or ``DATE`` (older layout).
    """
    try:
        df = pd.read_csv(io.StringIO(text), na_values=["."])
    except Exception as exc:  # noqa: BLE001 - report as a parse failure
        raise ValueError(f"FRED reply for {series_id} is not CSV: {exc}") from exc
    date_col = next((c for c in ("observation_date", "DATE") if c in df.columns), None)
    if date_col is None or series_id not in df.columns:
        raise ValueError(
            f"FRED reply has no date column or no {series_id} column: {list(df.columns)}"
        )
    s = pd.Series(
        pd.to_numeric(df[series_id], errors="coerce").to_numpy(dtype=float),
        index=pd.DatetimeIndex(pd.to_datetime(df[date_col]), name="date"),
        name=series_id,
    )
    return s.sort_index()


def parse_stooq_csv(text: str) -> pd.DataFrame:
    """Parse a Stooq daily CSV reply into an OHLCV frame sorted by date."""
    if text.strip().lower().startswith("no data"):
        raise ValueError("Stooq returned no data for this symbol")
    df = pd.read_csv(io.StringIO(text))
    missing = [c for c in OHLCV_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Stooq reply lacks columns {missing}: {list(df.columns)}")
    df = df[OHLCV_COLUMNS].copy()
    df["Date"] = pd.to_datetime(df["Date"])
    return df.sort_values("Date").reset_index(drop=True)


def parse_fed_ddp_csv(text: str, series_id: str) -> pd.Series:
    """Parse a Data Download Program CSV reply (``layout=seriescolumn``).

    The reply opens with metadata rows (``Series Description``, ``Unit:``,
    ``Multiplier:``, ``Currency:``, ``Unique Identifier:``) and then a
    ``Time Period`` header naming each series. ``ND`` (no data) and blank
    cells become NaN. A multiplier other than 1 is refused, so values are
    always in the stated unit.
    """
    lines = text.splitlines()
    head = next((i for i, ln in enumerate(lines) if ln.startswith('"Time Period"')), None)
    if head is None:
        raise ValueError("Fed DDP reply has no 'Time Period' header row")
    meta = pd.read_csv(io.StringIO("\n".join(lines[:head])), header=None, index_col=0)
    df = pd.read_csv(io.StringIO("\n".join(lines[head:])), na_values=["ND"])
    if series_id not in df.columns:
        raise ValueError(f"Fed DDP reply has no {series_id} column: {list(df.columns[1:])}")
    col = list(df.columns).index(series_id)
    mult = meta.loc["Multiplier:"].iloc[col - 1] if "Multiplier:" in meta.index else 1
    if str(mult).strip() != "1":
        raise ValueError(f"Fed DDP multiplier for {series_id} is {mult!r}, not 1")
    s = pd.Series(
        pd.to_numeric(df[series_id], errors="coerce").to_numpy(dtype=float),
        index=pd.DatetimeIndex(pd.to_datetime(df["Time Period"]), name="date"),
        name=series_id,
    )
    return s.sort_index()


def parse_bls_json(text: str, series_id: str) -> pd.Series:
    """Parse a BLS Public Data API reply into a monthly series (first of month).

    A reply whose status is not ``REQUEST_SUCCEEDED`` is refused with the
    API's message. Only periods ``M01`` to ``M12`` are kept (``M13`` is an
    annual average). A value that is not a number (BLS writes ``-`` for a
    month not collected) becomes NaN.
    """
    try:
        reply = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"BLS reply for {series_id} is not JSON: {exc}") from exc
    if reply.get("status") != "REQUEST_SUCCEEDED":
        raise ValueError(f"BLS request failed: {reply.get('status')}: {reply.get('message')}")
    series = [s for s in reply.get("Results", {}).get("series", []) if s.get("seriesID") == series_id]
    if not series:
        raise ValueError(f"BLS reply has no series {series_id}")
    dates, values = [], []
    for item in series[0].get("data", []):
        period = str(item.get("period", ""))
        if not re.match(r"^M(0[1-9]|1[0-2])$", period):
            continue
        dates.append(pd.Timestamp(year=int(item["year"]), month=int(period[1:]), day=1))
        values.append(pd.to_numeric(item.get("value"), errors="coerce"))
    s = pd.Series(values, index=pd.DatetimeIndex(dates, name="date"), name=series_id, dtype=float)
    return s.sort_index()


def parse_fhfa_hpi_csv(text: str, place: str) -> pd.Series:
    """Parse the FHFA all-transactions US and census file for one place.

    Rows are ``place, year, quarter, index`` with no header. Each quarter is
    dated at its first day (1975 Q1 -> 1975-01-01), as FRED dates ``USSTHPI``.
    """
    df = pd.read_csv(io.StringIO(text), header=None, names=["place", "year", "quarter", "index"])
    rows = df[df["place"] == place]
    if rows.empty:
        raise ValueError(f"FHFA file has no place {place}; places: {sorted(df['place'].unique())}")
    dates = [
        pd.Timestamp(year=int(y), month=3 * int(q) - 2, day=1)
        for y, q in zip(rows["year"], rows["quarter"])
    ]
    s = pd.Series(
        pd.to_numeric(rows["index"], errors="coerce").to_numpy(dtype=float),
        index=pd.DatetimeIndex(dates, name="date"),
        name=place,
    )
    return s.sort_index()


def parse_ers_farm_income_wealth_csv(content: bytes, series_id: str) -> pd.Series:
    """Parse one ``artificialKey`` from the ERS Farm Income and Wealth CSV.

    The file is ISO-8859-1 (its ``unit_desc`` pads ``$1,000`` with no-break
    spaces). Each key has one row per ``Year``. Balance-sheet keys are
    "Dec. 31 value" amounts, so each row is dated 31 December of its year;
    income keys are calendar-year flows and take the same date. Amounts are
    returned as printed, in the unit of ``unit_desc`` (kept in
    ``series.attrs["unit"]``). The file carries no forecast flag: the latest
    year of a release may be an ERS forecast, and this parser does not mark it.
    """
    df = pd.read_csv(
        io.BytesIO(content), encoding="latin-1", dtype=str, keep_default_na=False
    )
    rows = df[df["artificialKey"] == series_id]
    if rows.empty:
        raise ValueError(f"ERS file has no artificialKey {series_id!r}")
    years = rows["Year"].astype(int)
    if years.duplicated().any():
        raise ValueError(f"ERS key {series_id!r} has more than one row per year")
    units = {u.replace("\xa0", " ").strip() for u in rows["unit_desc"]}
    if len(units) != 1:
        raise ValueError(f"ERS key {series_id!r} has mixed units: {sorted(units)}")
    s = pd.Series(
        pd.to_numeric(rows["Amount"], errors="coerce").to_numpy(dtype=float),
        index=pd.DatetimeIndex(
            [pd.Timestamp(year=y, month=12, day=31) for y in years], name="date"
        ),
        name=series_id,
    ).sort_index()
    s.attrs["unit"] = units.pop()
    return s


def parse_pink_sheet_monthly_xlsx(content: bytes, series_id: str) -> pd.Series:
    """Parse the ``Monthly Prices`` sheet of the Pink Sheet workbook.

    Layout (December 2026 release): title rows, an ``Updated on <date>`` row,
    a header row of series names, a row of units in brackets such as
    ``($/troy oz)``, then one row per month labelled ``YYYYMmm`` in column A.
    The column whose stripped header equals *series_id* is returned, dated at
    the first of each month. ``…`` and empty cells become NaN; any other text
    is refused, so a changed layout cannot pass as data. The unit and the
    release date go into ``Series.attrs`` (``unit``, ``updated``).
    """
    import openpyxl

    try:
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - report as a parse failure
        raise ValueError(f"Pink Sheet reply is not an xlsx workbook: {exc}") from exc
    try:
        if PINK_SHEET_PRICES_SHEET not in wb.sheetnames:
            raise ValueError(
                f"Pink Sheet workbook has no {PINK_SHEET_PRICES_SHEET!r} sheet: {wb.sheetnames}"
            )
        rows = [list(r) for r in wb[PINK_SHEET_PRICES_SHEET].iter_rows(values_only=True)]
    finally:
        wb.close()

    def is_period(v: object) -> bool:
        return isinstance(v, str) and bool(_PINK_PERIOD_RE.match(v.strip()))

    first = next((i for i, r in enumerate(rows) if r and is_period(r[0])), None)
    if first is None or first < 2:
        raise ValueError("Pink Sheet sheet has no header, unit and YYYYMmm period rows")
    header, units = rows[first - 2], rows[first - 1]
    filled = [str(u).strip() for u in units[1:] if u is not None and str(u).strip()]
    if not filled or not all(_PINK_UNIT_RE.match(u) for u in filled):
        raise ValueError("Pink Sheet row above the first period is not a unit row like '($/bbl)'")
    names = [str(h).strip() if h is not None else "" for h in header]
    cols = [j for j, h in enumerate(names) if h == series_id]
    if len(cols) != 1:
        known = ", ".join(h for h in names if h)
        raise ValueError(f"Pink Sheet has {len(cols)} columns named {series_id!r}; columns: {known}")
    col = cols[0]
    unit_cell = units[col] if col < len(units) else None
    m = _PINK_UNIT_RE.match(str(unit_cell).strip()) if unit_cell is not None else None
    if m is None:
        raise ValueError(f"Pink Sheet unit cell for {series_id!r} is {unit_cell!r}, not '(unit)'")
    updated = None
    for r in rows[: first - 2]:
        cell = r[0] if r else None
        if isinstance(cell, str) and cell.strip().startswith("Updated on "):
            updated = dt.datetime.strptime(cell.strip()[len("Updated on ") :], "%B %d, %Y").date()

    dates, values = [], []
    for r in rows[first:]:
        label = r[0] if r else None
        if label is None and all(c is None for c in r):
            continue
        if not is_period(label):
            raise ValueError(f"Pink Sheet row label {label!r} is not a YYYYMmm period")
        y, mo = _PINK_PERIOD_RE.match(label.strip()).groups()
        v = r[col] if col < len(r) else None
        if v is None or (isinstance(v, str) and v.strip() in ("", PINK_SHEET_MISSING)):
            num = math.nan
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            num = float(v)
        else:
            raise ValueError(f"Pink Sheet {series_id!r} at {label}: value {v!r} is not a number")
        dates.append(pd.Timestamp(year=int(y), month=int(mo), day=1))
        values.append(num)
    s = pd.Series(values, index=pd.DatetimeIndex(dates, name="date"), name=series_id, dtype=float)
    s = s.sort_index()
    s.attrs = {"unit": m.group(1), "updated": updated.isoformat() if updated else None}
    return s


def _pink_index_name(label: str) -> str:
    """``'Non-energy **'`` -> ``'Non-energy'``; ``'Metals  & Minerals'`` ->
    ``'Metals & Minerals'``: trailing footnote stars dropped, spaces collapsed."""
    return " ".join(re.sub(r"\s*\*+\s*$", "", label).split())


def parse_pink_sheet_indices_xlsx(content: bytes, index_name: str) -> pd.Series:
    """Parse the ``Monthly Indices`` sheet of the Pink Sheet workbook.

    Layout (December 2026 release): title rows, one of which states the base
    (``... nominal US dollars, 2010=100, ...``), an ``Updated on <date>`` row,
    a blank row, then a grouped header of several rows in which each column
    carries its name in exactly one row (``Total Index``, ``Energy``,
    ``Non-energy **``, ... ``Precious Metals``), then one row per month
    labelled ``YYYYMmm``. There is no unit row. *index_name* is matched with
    the trailing footnote stars dropped and spaces collapsed, so
    ``Non-energy`` selects ``Non-energy **``. Empty cells become NaN; text in
    a value cell, a column with two labels and a title without the
    ``<year>=100`` base are refused. ``Series.attrs`` holds ``unit``,
    ``base``, ``label`` (the header text as printed) and ``updated``.
    """
    import openpyxl

    try:
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - report as a parse failure
        raise ValueError(f"Pink Sheet reply is not an xlsx workbook: {exc}") from exc
    try:
        if PINK_SHEET_INDICES_SHEET not in wb.sheetnames:
            raise ValueError(
                f"Pink Sheet workbook has no {PINK_SHEET_INDICES_SHEET!r} sheet: {wb.sheetnames}"
            )
        rows = [list(r) for r in wb[PINK_SHEET_INDICES_SHEET].iter_rows(values_only=True)]
    finally:
        wb.close()

    def text(v: object) -> str:
        return v.strip() if isinstance(v, str) else ("" if v is None else str(v).strip())

    def is_period(v: object) -> bool:
        return isinstance(v, str) and bool(_PINK_PERIOD_RE.match(v.strip()))

    first = next((i for i, r in enumerate(rows) if r and is_period(r[0])), None)
    if first is None:
        raise ValueError("Pink Sheet indices sheet has no YYYYMmm period rows")
    top = first
    while top > 0 and any(text(c) for c in rows[top - 1]):
        top -= 1
    header_rows = rows[top:first]
    if not header_rows or top == 0:
        raise ValueError("Pink Sheet indices sheet has no title rows and grouped header above the periods")

    labels: dict[int, str] = {}
    for r in header_rows:
        for j, c in enumerate(r):
            if j == 0 or not text(c):
                continue
            if j in labels:
                raise ValueError(
                    f"Pink Sheet indices column {j + 1} has two labels: {labels[j]!r} and {text(c)!r}"
                )
            labels[j] = str(c).strip()
    cols = [j for j, lab in labels.items() if _pink_index_name(lab) == _pink_index_name(index_name)]
    if len(cols) != 1:
        known = ", ".join(_pink_index_name(lab) for lab in labels.values())
        raise ValueError(f"Pink Sheet has {len(cols)} index columns named {index_name!r}; columns: {known}")
    col = cols[0]

    base = updated = None
    for r in rows[:top]:
        cell = text(r[0]) if r else ""
        m = _PINK_BASE_RE.search(cell)
        if m and base is None:
            base = f"{m.group(1)}=100"
            nominal_usd = "nominal US dollars" in cell
        if cell.startswith("Updated on "):
            updated = dt.datetime.strptime(cell[len("Updated on ") :], "%B %d, %Y").date()
    if base is None:
        raise ValueError("Pink Sheet indices title states no '<year>=100' base, such as 2010=100")

    dates, values = [], []
    for r in rows[first:]:
        label = r[0] if r else None
        if label is None and all(c is None for c in r):
            continue
        if not is_period(label):
            raise ValueError(f"Pink Sheet row label {label!r} is not a YYYYMmm period")
        y, mo = _PINK_PERIOD_RE.match(label.strip()).groups()
        v = r[col] if col < len(r) else None
        if v is None or (isinstance(v, str) and v.strip() in ("", PINK_SHEET_MISSING)):
            num = math.nan
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            num = float(v)
        else:
            raise ValueError(f"Pink Sheet {index_name!r} at {label}: value {v!r} is not a number")
        dates.append(pd.Timestamp(year=int(y), month=int(mo), day=1))
        values.append(num)
    name = _pink_index_name(labels[col])
    s = pd.Series(values, index=pd.DatetimeIndex(dates, name="date"), name=name, dtype=float)
    s = s.sort_index()
    unit = f"index, {base}" + (", nominal US dollars" if nominal_usd else "")
    s.attrs = {
        "unit": unit,
        "base": base,
        "label": labels[col],
        "updated": updated.isoformat() if updated else None,
    }
    return s


class WorldBankPinkSheetIndexProvider:
    """Monthly commodity price indexes (2010 = 100, nominal US dollars) from
    the ``Monthly Indices`` sheet of the World Bank Pink Sheet workbook;
    ``series_id`` is an index name such as ``Total Index``, ``Energy``,
    ``Non-energy`` or ``Precious Metals``. One call fetches the whole
    workbook (about 0.6 MB), from the same release link as the prices."""

    def __init__(self, fetch_bytes: FetchBytes = urllib_fetch_bytes, url: str = PINK_SHEET_MONTHLY_URL):
        if not url.startswith("https://"):
            raise ValueError(f"Pink Sheet url must be https: {url!r}")
        self._fetch = fetch_bytes
        self._url = url

    def get_series(
        self, series_id: str, start: Optional[str] = None, end: Optional[str] = None
    ) -> pd.Series:
        if not _PINK_SERIES_RE.match(series_id):
            raise ValueError(f"invalid Pink Sheet index name: {series_id!r}")
        s = parse_pink_sheet_indices_xlsx(self._fetch(self._url), series_id)
        attrs = dict(s.attrs)
        out = _slice_series(s, start, end)
        out.attrs = attrs
        return out


class WorldBankPinkSheetSeriesProvider:
    """Monthly commodity prices, nominal US dollars, from the World Bank Pink
    Sheet; ``series_id`` is a column header of the ``Monthly Prices`` sheet,
    for example ``Gold`` ($/troy oz) or ``Crude oil, Brent`` ($/bbl). One call
    fetches the whole workbook (about 0.6 MB)."""

    def __init__(self, fetch_bytes: FetchBytes = urllib_fetch_bytes, url: str = PINK_SHEET_MONTHLY_URL):
        if not url.startswith("https://"):
            raise ValueError(f"Pink Sheet url must be https: {url!r}")
        self._fetch = fetch_bytes
        self._url = url

    def get_series(
        self, series_id: str, start: Optional[str] = None, end: Optional[str] = None
    ) -> pd.Series:
        if not _PINK_SERIES_RE.match(series_id):
            raise ValueError(f"invalid Pink Sheet series name: {series_id!r}")
        s = parse_pink_sheet_monthly_xlsx(self._fetch(self._url), series_id)
        attrs = dict(s.attrs)
        out = _slice_series(s, start, end)
        out.attrs = attrs
        return out


class BlsSeriesProvider:
    """BLS series (for example ``CUUR0000SA0``, CPI-U, US city average,
    all items, not seasonally adjusted, 1982-84 = 100) through the key-free
    Public Data API v1, one request per 10-year window."""

    def __init__(
        self,
        post_json: PostJson = urllib_post_json,
        first_year: int = 1913,
        last_year: Optional[int] = None,
    ):
        self._post = post_json
        self._first = first_year
        self._last = last_year if last_year is not None else dt.date.today().year

    def get_series(
        self, series_id: str, start: Optional[str] = None, end: Optional[str] = None
    ) -> pd.Series:
        if not _BLS_SERIES_RE.match(series_id):
            raise ValueError(f"invalid BLS series id: {series_id!r}")
        first = max(self._first, pd.Timestamp(start).year) if start else self._first
        last = min(self._last, pd.Timestamp(end).year) if end else self._last
        parts = []
        for y0 in range(first, last + 1, BLS_MAX_YEARS):
            y1 = min(y0 + BLS_MAX_YEARS - 1, last)
            payload = {"seriesid": [series_id], "startyear": str(y0), "endyear": str(y1)}
            parts.append(parse_bls_json(self._post(BLS_API_V1_URL, payload), series_id))
        s = pd.concat(parts) if parts else pd.Series(dtype=float, name=series_id)
        s = s[~s.index.duplicated(keep="first")].sort_index()
        s.name = series_id
        return _slice_series(s, start, end)


class FhfaHpiSeriesProvider:
    """FHFA quarterly all-transactions house price index; ``series_id`` is the
    place code of the US and census file (``USA``, ``DV_ENC`` and so on)."""

    def __init__(self, fetch_text: FetchText = urllib_fetch_text):
        self._fetch = fetch_text

    def get_series(
        self, series_id: str, start: Optional[str] = None, end: Optional[str] = None
    ) -> pd.Series:
        if not _FHFA_PLACE_RE.match(series_id):
            raise ValueError(f"invalid FHFA place code: {series_id!r}")
        text = self._fetch(FHFA_HPI_AT_US_CENSUS_URL)
        return _slice_series(parse_fhfa_hpi_csv(text, series_id), start, end)


class UsdaErsFarmIncomeWealthProvider:
    """USDA ERS Farm Income and Wealth Statistics; ``series_id`` is the
    file's ``artificialKey`` (``FAAUSRE--EXP``: US Dec. 31 value of farm real
    estate assets, excluding operator dwellings, $1,000)."""

    def __init__(
        self, fetch_bytes: FetchBytes = urllib_fetch_bytes, url: str = USDA_ERS_FARM_INCOME_WEALTH_URL
    ):
        self._fetch = fetch_bytes
        self._url = url

    def get_series(
        self, series_id: str, start: Optional[str] = None, end: Optional[str] = None
    ) -> pd.Series:
        if not _ERS_KEY_RE.match(series_id):
            raise ValueError(f"invalid ERS artificialKey: {series_id!r}")
        with zipfile.ZipFile(io.BytesIO(self._fetch(self._url))) as z:
            members = [n for n in z.namelist() if n.lower().endswith(".csv")]
            if len(members) != 1:
                raise ValueError(f"ERS release zip holds {len(members)} CSV files, expected 1")
            content = z.read(members[0])
        s = parse_ers_farm_income_wealth_csv(content, series_id)
        unit = s.attrs["unit"]
        s = _slice_series(s, start, end)
        s.attrs["unit"] = unit
        return s


def _read_shiller_data_sheet(content: bytes) -> pd.DataFrame:
    try:
        import xlrd  # noqa: F401
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise ImportError(
            "reading Shiller's ie_data.xls needs the xlrd package: pip install xlrd"
        ) from exc
    return pd.read_excel(
        io.BytesIO(content), sheet_name=SHILLER_DATA_SHEET, header=None, engine="xlrd"
    )


def _shiller_header_label(sheet: pd.DataFrame, header_row: int, col: int) -> str:
    parts = []
    for r in range(max(0, header_row - 3), header_row + 1):
        v = sheet.iat[r, col]
        if isinstance(v, str) and v.strip():
            parts.append(v.strip())
    return " ".join(parts)


def parse_shiller_ie_data_sheet(sheet: pd.DataFrame, series_id: str) -> pd.Series:
    """Parse one input column of sheet ``Data`` of Shiller's ``ie_data.xls``.

    *sheet* is the sheet read with ``header=None``. The header ends in a row
    whose column A reads ``Date``; that row must read ``P, D, E, CPI`` in
    columns B to E and ``Rate GS10`` in column G. Data rows follow, one per
    month, with column A a number ``YYYY.MM``; Excel stores October as
    ``YYYY.1``, so the month is the fraction times 100, rounded. The first row
    whose column A is not a number ends the data (the sheet closes with a
    note row). Blank cells (recent dividend and earnings months) are NaN;
    text in a value cell is refused. Values are returned as printed, dated
    at the first day of the month; ``attrs["label"]`` holds the header text.
    """
    if series_id not in SHILLER_INPUT_COLUMNS:
        raise ValueError(
            f"{series_id!r} is not an input column of ie_data.xls; "
            f"choose one of {sorted(SHILLER_INPUT_COLUMNS)}"
        )
    col_a = sheet.iloc[:, 0]
    header_rows = [i for i, v in enumerate(col_a) if isinstance(v, str) and v.strip() == "Date"]
    if len(header_rows) != 1:
        raise ValueError(f"ie_data.xls Data sheet: expected one 'Date' header row, found {len(header_rows)}")
    h = header_rows[0]
    expected = {1: "P", 2: "D", 3: "E", 4: "CPI", 6: "Rate GS10"}
    for c, label in expected.items():
        got = sheet.iat[h, c] if c < sheet.shape[1] else None
        if not (isinstance(got, str) and got.strip() == label):
            raise ValueError(
                f"ie_data.xls Data sheet: header column {c + 1} reads {got!r}, expected {label!r}"
            )
    col = next(c for c, label in expected.items() if label == SHILLER_INPUT_COLUMNS[series_id])
    dates, values = [], []
    for r in range(h + 1, sheet.shape[0]):
        a = sheet.iat[r, 0]
        if isinstance(a, bool) or not isinstance(a, (int, float)) or (isinstance(a, float) and math.isnan(a)):
            break
        year = int(math.floor(a))
        month = int(round((a - year) * 100))
        if not 1 <= month <= 12:
            raise ValueError(f"ie_data.xls Data sheet row {r + 1}: month {month} from date {a!r}")
        v = sheet.iat[r, col]
        if isinstance(v, str) or isinstance(v, bool):
            raise ValueError(f"ie_data.xls Data sheet row {r + 1}: {v!r} is not a number")
        dates.append(pd.Timestamp(year=year, month=month, day=1))
        values.append(math.nan if v is None else float(v))
    if not dates:
        raise ValueError("ie_data.xls Data sheet has no data rows")
    idx = pd.DatetimeIndex(dates, name="date")
    if not (idx.is_unique and idx.is_monotonic_increasing):
        raise ValueError("ie_data.xls Data sheet dates are not unique and increasing")
    s = pd.Series(values, index=idx, name=series_id, dtype=float)
    s.attrs["label"] = _shiller_header_label(sheet, h, col)
    return s


class ShillerIeDataSeriesProvider:
    """Monthly US stock market inputs from R. J. Shiller's ``ie_data.xls``,
    sheet ``Data``: ``P`` (S&P composite price), ``D`` (dividend), ``E``
    (earnings), ``CPI`` and ``GS10`` (long interest rate, percent). One call
    fetches the whole workbook (about 1.6 MB). Needs ``xlrd``."""

    def __init__(self, fetch_bytes: FetchBytes = urllib_fetch_bytes, url: str = SHILLER_IE_DATA_URL):
        if not url.startswith("https://"):
            raise ValueError(f"Shiller ie_data url must be https: {url!r}")
        self._fetch = fetch_bytes
        self._url = url

    def get_series(
        self, series_id: str, start: Optional[str] = None, end: Optional[str] = None
    ) -> pd.Series:
        if series_id not in SHILLER_INPUT_COLUMNS:
            raise ValueError(f"invalid Shiller ie_data series id: {series_id!r}")
        sheet = _read_shiller_data_sheet(self._fetch(self._url))
        s = parse_shiller_ie_data_sheet(sheet, series_id)
        attrs = dict(s.attrs)
        out = _slice_series(s, start, end)
        out.attrs = attrs
        return out


class FredSeriesProvider:
    """FRED series through the key-free ``fredgraph.csv`` download."""

    def __init__(self, fetch_text: FetchText = urllib_fetch_text):
        self._fetch = fetch_text

    def get_series(
        self, series_id: str, start: Optional[str] = None, end: Optional[str] = None
    ) -> pd.Series:
        if not _SERIES_ID_RE.match(series_id):
            raise ValueError(f"invalid FRED series id: {series_id!r}")
        text = self._fetch(FRED_CSV_URL.format(series_id=series_id))
        return _slice_series(parse_fred_csv(text, series_id), start, end)


class StooqPriceProvider:
    """Daily prices through the Stooq CSV download (symbols such as ``spy.us``)."""

    def __init__(self, fetch_text: FetchText = urllib_fetch_text):
        self._fetch = fetch_text

    def get_daily_prices(
        self, symbol: str, start: Optional[str] = None, end: Optional[str] = None
    ) -> pd.DataFrame:
        if not _SYMBOL_RE.match(symbol):
            raise ValueError(f"invalid Stooq symbol: {symbol!r}")
        text = self._fetch(STOOQ_CSV_URL.format(symbol=symbol.lower()))
        return _slice_frame(parse_stooq_csv(text), start, end)


class FedH15SeriesProvider:
    """H.15 rates from the Federal Reserve Board Data Download Program.

    One call fetches the whole package CSV (about 1 MB for the Treasury
    constant maturities) and returns the column named *series_id*, for example
    ``RIFLGFCY10_N.B`` (10-year nominal constant maturity, percent per year).
    """

    def __init__(
        self,
        fetch_text: FetchText = urllib_fetch_text,
        package: str = "treasury_constant_maturities",
    ):
        if package not in H15_PACKAGES:
            raise ValueError(f"unknown H.15 package {package!r}; known: {sorted(H15_PACKAGES)}")
        self._fetch = fetch_text
        self._url = FED_DDP_CSV_URL.format(release="H15", package=H15_PACKAGES[package])

    def get_series(
        self, series_id: str, start: Optional[str] = None, end: Optional[str] = None
    ) -> pd.Series:
        if not _DDP_SERIES_RE.match(series_id):
            raise ValueError(f"invalid H.15 series id: {series_id!r}")
        return _slice_series(parse_fed_ddp_csv(self._fetch(self._url), series_id), start, end)


class FixtureSeriesProvider:
    """In-memory series for tests and offline runs."""

    def __init__(self, series: Mapping[str, pd.Series]):
        self._series = dict(series)

    def get_series(
        self, series_id: str, start: Optional[str] = None, end: Optional[str] = None
    ) -> pd.Series:
        if series_id not in self._series:
            raise KeyError(f"no fixture for series {series_id!r}")
        return _slice_series(self._series[series_id].sort_index(), start, end)


class FixturePriceProvider:
    """In-memory OHLCV frames for tests and offline runs (symbols case-insensitive)."""

    def __init__(self, prices: Mapping[str, pd.DataFrame]):
        self._prices = {k.upper(): v for k, v in prices.items()}

    def get_daily_prices(
        self, symbol: str, start: Optional[str] = None, end: Optional[str] = None
    ) -> pd.DataFrame:
        key = symbol.upper()
        if key not in self._prices:
            raise KeyError(f"no fixture for symbol {symbol!r}")
        return _slice_frame(self._prices[key], start, end)


def _provider_name(provider: object) -> str:
    return type(provider).__name__


def cached_series(
    provider: SeriesProvider,
    series_id: str,
    start: Optional[str] = None,
    end: Optional[str] = None,
    fallback: Optional[SeriesProvider] = None,
    ttl: int = _TTL_SERIES,
) -> pd.Series:
    """Fetch a series through the cache; use *fallback* when *provider* fails."""
    from assethold.modules.stocks.cache import fetch_with_fallback, make_cache_key

    key = make_cache_key(
        "series", series_id, provider=_provider_name(provider), start=start, end=end
    )
    fb = (lambda: fallback.get_series(series_id, start, end)) if fallback else None
    return fetch_with_fallback(key, ttl, lambda: provider.get_series(series_id, start, end), fb)


def cached_prices(
    provider: PriceProvider,
    symbol: str,
    start: Optional[str] = None,
    end: Optional[str] = None,
    fallback: Optional[PriceProvider] = None,
    ttl: Optional[int] = None,
) -> pd.DataFrame:
    """Fetch daily prices through the cache; use *fallback* when *provider* fails."""
    from assethold.modules.stocks.cache import (
        TTL_OHLCV,
        fetch_with_fallback,
        make_cache_key,
    )

    key = make_cache_key(
        "prices", symbol.upper(), provider=_provider_name(provider), start=start, end=end
    )
    fb = (lambda: fallback.get_daily_prices(symbol, start, end)) if fallback else None
    return fetch_with_fallback(
        key,
        TTL_OHLCV if ttl is None else ttl,
        lambda: provider.get_daily_prices(symbol, start, end),
        fb,
    )
