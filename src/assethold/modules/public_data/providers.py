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
* :class:`FixtureSeriesProvider` and :class:`FixturePriceProvider` serve
  in-memory data for tests and offline runs.

Network access goes through an injected ``fetch_text(url) -> str`` callable, so
tests run on fixtures and CI makes no network call. The terms of use, rate
limits and history length of each source are recorded in
``docs/data_sources.md``.

:func:`cached_series` and :func:`cached_prices` route a provider call through
the stock-data cache and fallback pipeline (``modules/stocks/cache.py``).
"""

from __future__ import annotations

import io
import re
import urllib.request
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
# 2026. Series ids end in a frequency code: .B business day, .WW week ending
# Wednesday, .WF week ending Friday, .M month (read from the package replies).
# * treasury_constant_maturities: daily nominal yields RIFLGFCM01_N.B
#   (1-month) to RIFLGFCY30_N.B (30-year), percent per year.
# * weekly_fed_funds_prime_discount: federal funds effective RIFSPFF_N.WW,
#   bank prime loan RIFSPBLP_N.WW, primary credit RIFSRP_F02_N.WW.
# * weekly_averages: commercial paper, Treasury bills (secondary market,
#   discount basis, e.g. RIFSGFSM03_N.WF), nominal and inflation-indexed
#   constant maturities (e.g. RIFLGFCY10_XII_N.WF), weeks ending Friday.
# * monthly_averages: all of the above as monthly averages, e.g. RIFSPFF_N.M,
#   RIFSGFSM03_N.M, RIFLGFCY10_XII_N.M.
H15_PACKAGES = {
    "treasury_constant_maturities": "bf17364827e38702b42a58cf8eaa3f78",
    "weekly_fed_funds_prime_discount": "8e83f7f17c5cea4d190d85ae6737639f",
    "weekly_averages": "c3ec77dedd37c9aa112f71c9eba34b50",
    "monthly_averages": "d7e27b7b09a3a7feae95b9c61781fcd8",
}

OHLCV_COLUMNS = ["Date", "Open", "High", "Low", "Close", "Volume"]

_SERIES_ID_RE = re.compile(r"^[A-Za-z0-9_.]+$")
_SYMBOL_RE = re.compile(r"^[A-Za-z0-9_.^-]+$")
_DDP_SERIES_RE = re.compile(r"^[A-Z0-9_]+\.[A-Z]{1,2}$")
_TTL_SERIES = 24 * 3600  # economic series update daily at most


# FRED drops requests whose User-Agent is a bare token (no reply, read
# timeout; observed 25 Dec 2026) and answers the "product/version (+url)" form.
USER_AGENT = "assethold/0.1 (+https://github.com/vamseeachanta/assethold)"


def urllib_fetch_text(url: str, timeout: float = 30.0) -> str:
    """Default fetcher: plain HTTPS GET, no credentials, no cookies."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https URLs
        return resp.read().decode("utf-8")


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
