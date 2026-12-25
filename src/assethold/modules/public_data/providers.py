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

OHLCV_COLUMNS = ["Date", "Open", "High", "Low", "Close", "Volume"]

_SERIES_ID_RE = re.compile(r"^[A-Za-z0-9_.]+$")
_SYMBOL_RE = re.compile(r"^[A-Za-z0-9_.^-]+$")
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
