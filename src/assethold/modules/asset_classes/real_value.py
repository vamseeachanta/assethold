"""Real total-return indexes for asset classes, with a source sidecar (issue #43).

Method
------
* Total-return chaining: ``r_t = (P_t + D_t) / P_{t-1} - 1`` and
  ``I_t = I_{t-1} * (1 + r_t)``, where ``D_t`` is the income (dividends,
  coupons, rents) paid during the period ending at ``t``. With no income
  series the index is a price index, and the sidecar must say so.
* Short-term cash from a quoted yield (``price.kind: yield`` in a spec): a
  position rolled each month earns ``r_t = y_(t-1) / 100 / 12``, where
  ``y_(t-1)`` is the last quoted yield (percent per year) of the previous
  month. This is a stated approximation, not a published method: it ignores
  the bill's price change between purchase and maturity and the day count of
  the quote.
* Long government bonds from a constant-maturity yield (``price.kind:
  par_bond_yield``, annual builds only): Damodaran's method (histretSP.xls,
  January 2026, sheets "Explanations and FAQ", row "US T.Bond", and "T. Bond
  yield & return"). A 10-year bond bought at par at the previous year-end
  yield ``y_(t-1)`` is repriced at the year-end yield ``y_t`` with the
  maturity held at 10 years: ``r_t = c + P(c, y_t, n) / 100 - 1`` with
  ``c = y_(t-1)/100`` and ``P`` the price of an annual-coupon bond of ``n``
  years per 100 of face. Annual coupons reproduce the sheet's printed returns
  to 1e-15. The roll-down to a 9-year bond and the coupon frequency of real
  Treasury notes (semi-annual) are not modelled.
* US equities with dividends from an annual dividend rate (Shiller's
  ``ie_data.xls`` column ``D``, four-quarter totals interpolated to months):
  month ``t`` earns ``D_t / 12``. Deflated by CPI this reproduces the sheet's
  column J ratios to 5.1e-16 (``equity_total_return_index``).
* Deflation: ``real_t = nominal_t * CPI_base / CPI_t``. The base is the last
  date unless one is named. A date without a CPI value is an error, never an
  interpolation.

Each derived table is written as CSV plus a JSON sidecar that names every
input series (source, URL, retrieval date, licence), the method and the units.
Network access is not made here: series come from any object with a
``get_series(series_id, start=None, end=None) -> pandas.Series`` method, such
as the public-data providers of issue #42.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

import pandas as pd


class SeriesSource(Protocol):
    def get_series(
        self, series_id: str, start: str | None = None, end: str | None = None
    ) -> pd.Series: ...


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FREQUENCIES = {"annual", "monthly", "quarterly", "daily"}
REQUIRED_SIDECAR_KEYS = (
    "asset_class",
    "frequency",
    "units",
    "method",
    "income_included",
    "deflator",
    "series",
)
REQUIRED_SERIES_KEYS = ("series_id", "source", "url", "retrieval_date", "licence")


def _check_series(s: pd.Series, name: str) -> pd.Series:
    if not isinstance(s, pd.Series):
        raise TypeError(f"{name} must be a pandas Series")
    s = s.sort_index().astype(float)
    if not isinstance(s.index, pd.DatetimeIndex):
        s.index = pd.to_datetime(s.index)
    return s


def to_annual(
    s: pd.Series, how: str = "last", complete_only: bool = False
) -> pd.Series:
    """Reduce a dated series to one value per calendar year, dated 31 December.

    ``how="last"`` keeps the last observation of the year (for price levels and
    indexes); ``how="mean"`` takes the annual average (for CPI averages).

    With ``complete_only`` a year is kept only when it has as many
    observations as the series' most common yearly count (4 for quarterly,
    12 for monthly data). A year in progress is dropped rather than reported
    as if its last observation were the year-end value.
    """
    s = _check_series(s, "series").dropna()
    if complete_only and len(s):
        counts = s.groupby(s.index.year).size()
        full = int(counts.mode().max())
        s = s[s.index.year.isin(counts[counts >= full].index)]
    groups = s.groupby(s.index.year)
    if how == "last":
        out = groups.last()
    elif how == "mean":
        out = groups.mean()
    elif how == "sum":
        out = groups.sum()
    else:
        raise ValueError(f"how must be 'last', 'mean' or 'sum', not {how!r}")
    out.index = pd.to_datetime([f"{y}-12-31" for y in out.index])
    return out


def deflate(
    nominal: pd.Series, cpi: pd.Series, base_date: str | None = None
) -> pd.Series:
    """Express ``nominal`` in money of ``base_date`` (default: its last date)."""
    nominal = _check_series(nominal, "nominal")
    cpi = _check_series(cpi, "cpi")
    missing = nominal.index.difference(cpi.dropna().index)
    if len(missing):
        raise ValueError(
            f"CPI has no value for {len(missing)} date(s) of the nominal series, "
            f"first {missing[0].date()}"
        )
    cpi_on = cpi.reindex(nominal.index)
    if (cpi_on <= 0).any():
        raise ValueError("CPI values must be positive")
    base = nominal.index[-1] if base_date is None else pd.Timestamp(base_date)
    if base not in cpi.index or pd.isna(cpi.loc[base]):
        raise ValueError(f"CPI has no value at the base date {base.date()}")
    return nominal * float(cpi.loc[base]) / cpi_on


def chain_returns(
    returns: pd.Series, base: float = 100.0, base_date: str | None = None
) -> pd.Series:
    """Chain period returns (fractions) into an index starting at ``base``.

    The index gets one extra point, ``base`` at ``base_date``, which must be
    earlier than the first return date.
    """
    returns = _check_series(returns, "returns")
    if returns.isna().any():
        raise ValueError("returns has missing values; a gap cannot be chained")
    if (returns <= -1.0).any():
        raise ValueError("a return at or below -100 % cannot be chained")
    if base_date is None:
        raise ValueError("base_date is required: the date of the starting value")
    start = pd.Timestamp(base_date)
    if start >= returns.index[0]:
        raise ValueError("base_date must be earlier than the first return")
    levels = base * (1.0 + returns).cumprod()
    return pd.concat([pd.Series([base], index=[start]), levels])


def bill_index_from_yields(yields_pct: pd.Series, base: float = 100.0) -> pd.Series:
    """Month-end level of a bill position rolled monthly at the quoted yield.

    ``yields_pct`` is a dated yield in percent per year (daily or monthly;
    missing values are dropped). The month ``t`` return is the last valid
    yield of month ``t-1`` divided by 1200. The index is ``base`` at the end
    of the first month. The last month of yields gets no point: its end is
    not known to have passed (a month in progress is never dated at its
    end). A month with no valid yield is an error, never an interpolation.
    """
    y = _check_series(yields_pct, "yields_pct").dropna()
    if y.empty:
        raise ValueError("yields_pct has no valid value")
    by_month = y.groupby(y.index.to_period("M")).last()
    full = pd.period_range(by_month.index[0], by_month.index[-1], freq="M")
    missing = full.difference(by_month.index)
    if len(missing):
        raise ValueError(
            f"no yield in {len(missing)} month(s), first {missing[0]}; a gap is not interpolated"
        )
    if len(by_month) < 2:
        raise ValueError("yields_pct needs yields in at least two months")
    # Drop the last month: a yield observed in month t+1 shows that t ended.
    by_month = by_month.iloc[:-1]
    month_end = by_month.index.to_timestamp(how="end").normalize()
    if len(by_month) == 1:
        return pd.Series([base], index=month_end)
    returns = pd.Series(by_month.to_numpy()[:-1] / 1200.0, index=month_end[1:])
    return chain_returns(returns, base=base, base_date=str(month_end[0].date()))


def par_bond_return(
    prev_yield_pct: float, yield_pct: float, maturity_years: int = 10
) -> float:
    """One-year return of a par bond repriced at the new yield, maturity held.

    The bond pays an annual coupon of ``prev_yield_pct`` percent (it was
    bought at par at that yield) and has ``maturity_years`` annual periods
    left when repriced at ``yield_pct``. The return is the coupon plus the
    price change per 100 of face (Damodaran, histretSP.xls, January 2026).
    """
    n = int(maturity_years)
    if n != maturity_years or n < 1:
        raise ValueError(f"maturity_years must be a whole number of years >= 1, not {maturity_years!r}")
    c = float(prev_yield_pct) / 100.0
    y = float(yield_pct) / 100.0
    if not (math.isfinite(c) and math.isfinite(y)) or y <= -1.0:
        raise ValueError("yields must be finite and above -100 %")
    disc = (1.0 + y) ** -n
    annuity = n if y == 0.0 else (1.0 - disc) / y
    price = c * annuity + disc
    return c + price - 1.0


def bond_index_from_yields(
    yields_pct: pd.Series, maturity_years: int = 10, base: float = 100.0
) -> pd.Series:
    """Year-end level of a constant-maturity par bond index from quoted yields.

    ``yields_pct`` is a dated yield in percent per year (daily or monthly;
    missing values are dropped). The last valid quote of each calendar year
    is its year-end yield, and year ``t`` earns
    ``par_bond_return(y_(t-1), y_t, maturity_years)``. The index is ``base``
    at the end of the first year. The last year of yields gets no point: its
    end is not known to have passed. A year with no valid yield is an error,
    never an interpolation.
    """
    y = _check_series(yields_pct, "yields_pct").dropna()
    if y.empty:
        raise ValueError("yields_pct has no valid value")
    by_year = y.groupby(y.index.year).last()
    full = range(int(by_year.index[0]), int(by_year.index[-1]) + 1)
    missing = [yr for yr in full if yr not in by_year.index]
    if missing:
        raise ValueError(
            f"no yield in {len(missing)} year(s), first {missing[0]}; a gap is not interpolated"
        )
    if len(by_year) < 2:
        raise ValueError("yields_pct needs yields in at least two years")
    # Drop the last year: a yield observed in year t+1 shows that t ended.
    by_year = by_year.iloc[:-1]
    year_end = pd.to_datetime([f"{yr}-12-31" for yr in by_year.index])
    if len(by_year) == 1:
        return pd.Series([base], index=year_end)
    vals = by_year.to_numpy()
    returns = pd.Series(
        [par_bond_return(a, b, maturity_years) for a, b in zip(vals[:-1], vals[1:])],
        index=year_end[1:],
    )
    return chain_returns(returns, base=base, base_date=str(year_end[0].date()))


def chain_total_return_index(
    price: pd.Series, income: pd.Series | None = None, base: float = 100.0
) -> pd.Series:
    """Total-return index from a price level and the income paid in each period."""
    price = _check_series(price, "price")
    if price.isna().any():
        raise ValueError("price has missing values; a gap cannot be chained")
    if (price <= 0).any():
        raise ValueError("price values must be positive")
    if income is None:
        inc = pd.Series(0.0, index=price.index)
    else:
        inc = _check_series(income, "income")
        inc = inc.reindex(price.index)
        if inc.iloc[1:].isna().any():
            raise ValueError("income is missing for a price date after the first")
        inc = inc.fillna(0.0)
    gross = (price + inc) / price.shift(1)
    gross.iloc[0] = 1.0
    return base * gross.cumprod()


def equity_total_return_index(
    price: pd.Series, dividend_annual_rate: pd.Series, base: float = 100.0
) -> pd.Series:
    """Monthly equity total-return index from a price and an annual dividend rate.

    ``dividend_annual_rate`` is a dividend per share at an annual rate, such as
    column ``D`` of Shiller's ``ie_data.xls``: four-quarter totals since 1926
    interpolated linearly to months, and annual Cowles data interpolated
    before 1926 (shillerdata.com, read 27 Dec 2026). Month ``t`` earns
    ``D_t / 12``, so ``I_t = I_(t-1) * (P_t + D_t / 12) / P_(t-1)``. Deflated by
    CPI, this reproduces Shiller's column J "Real Total Return Price" ratios
    to 5.1e-16 over every month pair with a dividend (1871-02 to 2024-06).

    The index ends at the last month with a dividend: Shiller's column J runs
    on price alone over the blank recent months, which would report a price
    return as a total return. A dividend missing between two months that have
    one, a negative rate, a dividend dated where no price is, or a missing or
    repeated calendar month, is refused.
    """
    price = _check_series(price, "price")
    div = _check_series(dividend_annual_rate, "dividend_annual_rate")
    extra = div.dropna().index.difference(price.index)
    if len(extra):
        raise ValueError(
            f"dividend dated where no price is, {len(extra)} date(s), first {extra[0].date()}"
        )
    div = div.reindex(price.index)
    valid = div.notna()
    if not valid.any():
        raise ValueError("dividend_annual_rate has no value on a price date")
    last = valid[valid].index[-1]
    price = price.loc[:last]
    div = div.loc[:last]
    if div.isna().any():
        first_gap = div[div.isna()].index[0]
        raise ValueError(
            f"dividend missing at {first_gap.date()} before the last dividend month; "
            "a gap is not interpolated"
        )
    if (div < 0).any():
        raise ValueError("dividend_annual_rate has a negative value")
    months = price.index.to_period("M")
    full = pd.period_range(months[0], months[-1], freq="M")
    if months.has_duplicates or len(full) != len(months):
        missing = full.difference(months)
        where = f", first missing {missing[0]}" if len(missing) else ""
        raise ValueError(
            "price must hold one value in each calendar month; a monthly dividend "
            f"cannot be chained over a gap{where}"
        )
    return chain_total_return_index(price, income=div / 12.0, base=base)


def real_total_return_index(
    price: pd.Series,
    cpi: pd.Series,
    income: pd.Series | None = None,
    base: float = 100.0,
) -> pd.Series:
    """Real total-return index, ``base`` at the first date, in first-date money."""
    nominal = chain_total_return_index(price, income=income, base=base)
    return deflate(nominal, cpi, base_date=str(nominal.index[0].date()))


class SpecRoutedProvider:
    """Send each series of one asset-class spec to the provider it names.

    Each of ``price``, ``income`` and ``deflator`` in the spec may carry a
    ``provider`` key (for example ``bls`` or ``fhfa``) naming an entry of
    ``providers``. A series id the spec does not list is refused.
    """

    def __init__(self, spec: Mapping[str, Any], providers: Mapping[str, SeriesSource]):
        self._route: dict[str, SeriesSource] = {}
        for role in ("price", "income", "deflator"):
            entry = spec.get(role)
            if not entry:
                continue
            name = entry.get("provider")
            if name not in providers:
                raise ValueError(
                    f"{role} series {entry.get('series_id')!r} names provider {name!r}; "
                    f"known: {sorted(providers)}"
                )
            self._route[entry["series_id"]] = providers[name]

    def get_series(
        self, series_id: str, start: str | None = None, end: str | None = None
    ) -> pd.Series:
        if series_id not in self._route:
            raise KeyError(f"series {series_id!r} is not in this spec")
        return self._route[series_id].get_series(series_id, start, end)


def _fail(msg: str) -> None:
    raise ValueError(f"sidecar: {msg}")


def _check_series_entry(entry: Any, where: str) -> None:
    if not isinstance(entry, Mapping):
        _fail(f"{where} must be a mapping")
    for key in REQUIRED_SERIES_KEYS:
        if not str(entry.get(key, "")).strip():
            _fail(f"{where} is missing {key}")
    if not str(entry["url"]).startswith("https://"):
        _fail(f"{where} url must be an https:// URL")
    if not _DATE_RE.match(str(entry["retrieval_date"])):
        _fail(f"{where} retrieval_date must be YYYY-MM-DD")


def validate_sidecar(sidecar: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` unless the sidecar traces every number to a source."""
    if not isinstance(sidecar, Mapping):
        _fail("must be a mapping")
    for key in REQUIRED_SIDECAR_KEYS:
        if key not in sidecar:
            _fail(f"missing key {key}")
    for key in ("asset_class", "units", "method"):
        if not str(sidecar[key]).strip():
            _fail(f"{key} is empty")
    if sidecar["frequency"] not in _FREQUENCIES:
        _fail(f"frequency must be one of {sorted(_FREQUENCIES)}")
    if not isinstance(sidecar["income_included"], bool):
        _fail("income_included must be true or false")
    if (
        not sidecar["income_included"]
        and not str(sidecar.get("income_note", "")).strip()
    ):
        _fail("income_note must say why income is not included")
    series = sidecar["series"]
    if not isinstance(series, list) or not series:
        _fail("series must be a non-empty list")
    for i, entry in enumerate(series):
        _check_series_entry(entry, f"series[{i}]")
    deflator = sidecar["deflator"]
    if (
        not isinstance(deflator, Mapping)
        or not str(deflator.get("series_id", "")).strip()
    ):
        _fail("deflator must name its series_id")


def write_table(
    table: pd.DataFrame, sidecar: Mapping[str, Any], out_dir: Path | str, name: str
) -> tuple[Path, Path]:
    """Write ``<name>.csv`` and ``<name>.json``; nothing is written if invalid."""
    validate_sidecar(sidecar)
    if not re.match(r"^[a-z0-9_]+$", name):
        raise ValueError("name must be lower-case letters, digits and underscores")
    if table.empty:
        raise ValueError("table is empty")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    frame = table.copy()
    frame.index = pd.DatetimeIndex(frame.index).strftime("%Y-%m-%d")
    frame.index.name = "date"
    if frame.isin([math.inf, -math.inf]).any().any():
        raise ValueError("table holds an infinite value")
    meta = dict(sidecar)
    meta.update(
        {
            "rows": len(frame),
            "first_date": frame.index[0],
            "last_date": frame.index[-1],
            "columns": ["date", *map(str, frame.columns)],
        }
    )
    csv_path = out / f"{name}.csv"
    json_path = out / f"{name}.json"
    frame.to_csv(csv_path)
    json_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")
    return csv_path, json_path


def _entry(
    spec: Mapping[str, Any], role: str, retrieval_date: str, licence: str
) -> dict:
    return {
        "role": role,
        "series_id": spec["series_id"],
        "source": spec["source"],
        "url": spec["url"],
        "retrieval_date": retrieval_date,
        "licence": spec.get("licence", licence),
    }


def _on_dates_of(s: pd.Series, dates: pd.DatetimeIndex, name: str) -> pd.Series:
    """Re-date a monthly series onto ``dates`` by calendar month.

    A provider may date a monthly value on the 1st (CPI) while a derived
    index is dated at month end; both stand for the same month. Each month
    must hold one value at most: two values in a month are an error, not a
    choice. Months of ``dates`` without a value are left out.
    """
    s = _check_series(s, name).dropna()
    months = s.index.to_period("M")
    if months.has_duplicates:
        raise ValueError(
            f"{name} must have one value per month in a monthly build; "
            f"{months[months.duplicated()][0]} has more"
        )
    by_month = pd.Series(s.to_numpy(), index=months)
    target = dates.to_period("M")
    keep = target.isin(by_month.index)
    return pd.Series(by_month.reindex(target[keep]).to_numpy(), index=dates[keep])


def build_asset_class(
    spec: Mapping[str, Any],
    provider: SeriesSource,
    retrieval_date: str,
    start: str | None = None,
    end: str | None = None,
    annual: bool = True,
) -> tuple[pd.DataFrame, dict]:
    """Fetch the price, income and CPI series of one asset class and build its table.

    ``spec`` keys: ``asset_class``, ``price`` and ``deflator`` (each with
    ``series_id``, ``source``, ``url``), optional ``income`` (same keys, or
    None with an ``income_note``), ``units``, ``licence`` and optional
    ``short_history`` and ``description``.
    """
    licence = str(spec.get("licence", ""))
    kind = spec["price"].get("kind", "level")
    if kind not in ("level", "yield", "par_bond_yield"):
        raise ValueError(
            f"price kind must be 'level', 'yield' or 'par_bond_yield', not {kind!r}"
        )
    if kind == "par_bond_yield" and not annual:
        raise ValueError("a par_bond_yield price builds annual tables only (year-end repricing)")
    income_spec = spec.get("income")
    if kind != "level" and income_spec:
        raise ValueError("a yield price carries its own income; give no income series")
    income_kind = income_spec.get("kind", "paid") if income_spec else None
    if income_kind not in (None, "paid", "annual_rate"):
        raise ValueError(
            f"income kind must be 'paid' or 'annual_rate', not {income_kind!r}"
        )
    price = provider.get_series(spec["price"]["series_id"], start, end)
    if kind == "yield":
        price = bill_index_from_yields(price)
    elif kind == "par_bond_yield":
        price = bond_index_from_yields(price)
    income = (
        provider.get_series(income_spec["series_id"], start, end)
        if income_spec
        else None
    )
    cpi = provider.get_series(spec["deflator"]["series_id"], start, end)
    if income_kind == "annual_rate":
        # A dividend at an annual rate (Shiller's D) is reinvested monthly:
        # the price becomes the monthly total-return index and carries it.
        price = _check_series(price, "price").dropna()
        months = price.index.to_period("M")
        full = pd.period_range(months[0], months[-1], freq="M")
        if months.has_duplicates or len(full) != len(months):
            raise ValueError(
                "an annual_rate income needs a monthly price, one value in each month"
            )
        price = equity_total_return_index(price, income)
        income = None
    if annual:
        price = to_annual(price, how="last", complete_only=True)
        income = (
            None
            if income is None
            else to_annual(income, how="sum", complete_only=True)
        )
        cpi = to_annual(cpi, how="mean", complete_only=True)
        present = [s for s in (price, cpi, income) if s is not None and len(s)]
        first = max(s.index[0] for s in present)
        last = min(s.index[-1] for s in present)
        price = price[(price.index >= first) & (price.index <= last)]
        cpi = cpi[(cpi.index >= first) & (cpi.index <= last)]
        income = (
            None
            if income is None
            else income[(income.index >= first) & (income.index <= last)]
        )
    else:
        price = _check_series(price, "price")
        cpi = _on_dates_of(cpi, price.index, "cpi")
        income = None if income is None else _on_dates_of(income, price.index, "income")
        last = min(s.index[-1] for s in (price, cpi, income) if s is not None and len(s))
        price = price[price.index <= last]
        cpi = cpi[cpi.index <= last]
        income = None if income is None else income[income.index <= last]
    nominal = chain_total_return_index(price, income=income)
    real = deflate(nominal, cpi, base_date=str(nominal.index[0].date()))
    table = pd.DataFrame({"nominal_index": nominal, "real_index": real})
    series = [_entry(spec["price"], "price", retrieval_date, licence)]
    if income_spec:
        series.append(_entry(income_spec, "income", retrieval_date, licence))
    series.append(_entry(spec["deflator"], "deflator", retrieval_date, licence))
    sidecar = {
        "asset_class": spec["asset_class"],
        "description": spec.get("description", ""),
        "frequency": "annual" if annual else "monthly",
        "units": spec["units"],
        "method": (
            (
                "bill yield to returns r_t = y_(t-1)/100/12, y_(t-1) the last quoted"
                " yield of the previous month (approximation: no price change, no"
                " day count); then "
                if kind == "yield"
                else (
                    "bond yield to returns r_t = c + P(c, y_t, 10)/100 - 1, c = y_(t-1)/100,"
                    " a 10-year annual-coupon par bond bought at the previous year-end"
                    " yield and repriced at the year-end yield, maturity held at 10"
                    " years (Damodaran, histretSP.xls, January 2026; no roll-down,"
                    " annual coupons); then "
                    if kind == "par_bond_yield"
                    else (
                        "dividend at an annual rate D_t (four-quarter total, monthly"
                        " interpolated) reinvested monthly: I_t = I_(t-1) * (P_t +"
                        " D_t/12)/P_(t-1), ending at the last dividend month; then "
                        if income_kind == "annual_rate"
                        else ""
                    )
                )
            )
            + "total-return chaining r_t = (P_t + D_t)/P_(t-1) - 1, then deflation "
            "real_t = nominal_t * CPI_base / CPI_t, base = first date"
            + (
                "; annual: last price of the year, income summed, CPI annual mean;"
                " complete calendar years only, from the first year every input"
                " has to the last year every input completes"
                if annual
                else "; monthly: CPI and income taken in the calendar month of each"
                " price date, ending at the last month every input has"
            )
        ),
        "income_included": bool(income_spec) or kind != "level",
        "income_note": spec.get("income_note", ""),
        "deflator": {k: spec["deflator"][k] for k in ("series_id", "source", "url")},
        "series": series,
        "short_history": bool(spec.get("short_history", False)),
    }
    validate_sidecar(sidecar)
    return table, sidecar
