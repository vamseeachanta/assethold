"""Compare year-end cash flows with reinvesting today's net proceeds, offline."""
from __future__ import annotations

import math
from datetime import date

import numpy as np

from assethold.modules.asset_value.anchors import METHODS, _finite, _rate, fisher_real_rate
from assethold.modules.asset_value.projection import building_block_real_return
from assethold.portfolio.holding_review import check_currency, evidence_is_current

# Allow floating-point noise at the interest and tax-basis limits only. The allowance
# grows with the amount (about 225 float steps), so one cent is still caught below
# 100 billion currency units: 5e-14 x 1e11 = 0.005, half a cent.
MONEY_REL_TOLERANCE = 5e-14
MONEY_ABS_TOLERANCE = 1e-9
CASES = ("base", "bad")
NOTICE = "A calculation from your own inputs, not investment or tax advice."
EVIDENCE = {"source": "text", "as_of": "date", "max_age_days": "days"}
HOLDING = {
    **EVIDENCE, "name": "text", "kind": "text", "currency": "text", "days_to_cash": "days",
    "value": "amount", "tax_basis": "amount", "selling_cost": "fraction",
    "debt": "amount", "loan_rate": "amount", "loan_payment": "amount",
    "depreciation_taken": "amount", "yearly_depreciation": "amount",
    "income_tax": "fraction", "gain_tax": "fraction", "recapture_tax": "fraction",
}
CASE = {"income": "amount", "costs": "amount", "income_growth": "growth", "cost_growth": "growth"}
LABELS = {
    "as_of": "evidence date", "max_age_days": "maximum evidence age in days",
    "price_vs_anchor_pct": "price gap in percent", "real_growth_pct_per_yr": "real growth in percent",
    "kind": "holding type", "date": "valuation date",
}


def _mapping(value, label):
    """Copy a record, normalizing only NumPy integer and float scalars."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a mapping")
    record = value.copy()
    for key, item in value.items():
        # timedelta64 is also an np.integer, but has dtype kind "m".
        if isinstance(item, np.generic) and item.dtype.kind in "iuf":
            record[key] = float(item) if item.dtype.kind == "f" else int(item)
    return record


def _missing(value):
    return value is None or (isinstance(value, str) and not value.strip())


def _fields(data, rules, issues, prefix=""):
    """Collect absent values separately from malformed values, including YAML scalars."""
    for key, rule in rules.items():
        value = data.get(key)
        field = LABELS.get(key, key.replace("_", " "))
        label = f"{field} in the {prefix}case" if prefix.strip() in CASES else prefix + field
        if _missing(value):
            issues.append("Missing " + label)
        elif rule == "text":
            if not isinstance(value, str):
                raise ValueError(f"{label} must be text")
        elif rule == "date":
            if type(value) is not date:
                if not isinstance(value, str):
                    raise ValueError(f"{label} must be a date")
                date.fromisoformat(value)
        elif rule == "days":
            if type(value) is not int or value < 0:
                raise ValueError(f"{label} must be whole days, zero or more")
        else:
            if type(value) not in (int, float):
                raise ValueError(f"{label} must be a number")
            number = _finite(label, value)
            if rule == "growth":
                _rate(label, number)
            elif rule == "fraction" and not 0 <= number <= 1:
                raise ValueError(f"{label} must be between 0 and 1")
            elif rule == "amount" and number < 0:
                raise ValueError(f"{label} cannot be negative")


def _evidence(data, today, issues, prefix=""):
    if not any(_missing(v) for v in (today, data.get("as_of"), data.get("max_age_days"))):
        age = (date.fromisoformat(str(today)) - date.fromisoformat(str(data["as_of"]))).days
        if not evidence_is_current(age, data["max_age_days"]):
            issues.append(f"The {prefix}evidence is stale or dated after the valuation")


def _case(case, prefix, issues, years, inflation):
    """Get nominal growth from a base or bad case and the common horizon and inflation."""
    if not case:
        issues.append(f"Missing {prefix}case")
        return
    _fields(case, CASE, issues, prefix)
    if "projection" not in case:
        _fields(case, {"price_growth": "growth"}, issues, prefix)
        return case.get("price_growth")
    if "price_growth" in case:
        raise ValueError("Use only one price growth input per case")
    row = _mapping(case["projection"], "projection")
    fields = {"asset_class": "text", "scenario": "text", "method": "text",
              "real_growth_pct_per_yr": "percent"}
    _fields(row, fields, issues, prefix)
    method = row.get("method")
    if not _missing(method) and method not in METHODS:
        raise ValueError("Unknown projection method")
    fixed = method in ("cash_tbill", "bond_real_yield")
    # Cash has no gap. A bond's reported gap is diagnostic only.
    if not fixed or row.get("price_vs_anchor_pct") is not None:
        _fields(row, {"price_vs_anchor_pct": "percent"}, issues, prefix)
    if issues:
        return
    # A project() row includes income and possibly fees and tax. Take only price.
    growth = _rate("real growth", row["real_growth_pct_per_yr"] / 100)
    if fixed:
        # The entire return is yield. The case supplies that income separately.
        return 0.0
    gap = row["price_vs_anchor_pct"] / 100
    real = building_block_real_return(0, growth, gap, years)
    return (1 + real) * (1 + inflation) - 1


def _short(amount, limit):
    """True when amount falls below limit by more than rounding noise."""
    return amount < limit and not math.isclose(
        amount, limit, rel_tol=MONEY_REL_TOLERANCE, abs_tol=MONEY_ABS_TOLERANCE)


def _sale(h, value, debt, depreciation):
    net = value * (1 - h["selling_cost"])
    gain = max(0, net - (h["tax_basis"] - depreciation))
    recaptured = min(gain, depreciation)
    tax = recaptured * h["recapture_tax"] + (gain - recaptured) * h["gain_tax"]
    return net - debt - tax


def _balance(flows, factor):
    """Year H balance of keeping minus selling, including today's opportunity cost."""
    balance = flows[0]
    for cash in flows[1:]:
        balance = balance * factor + cash
    return balance


def _break_even(flows):
    if flows[0] >= 0:
        return None, "No yearly return because proceeds today are zero or negative."
    signs = [cash > 0 for cash in flows if cash]
    changes = sum(a != b for a, b in zip(signs, signs[1:]))
    if not changes:
        return None, "No yearly return because there is no positive cash flow."
    # Ignore trailing zeros for the root only, so a zero final flow is harmless.
    end = len(flows)
    while not flows[end - 1]:
        end -= 1
    flows = flows[:end]
    if changes > 1:
        # Isolate the distinct positive roots of the same polynomial as _balance.
        # Rational(cash) preserves each input exactly. With x=0 removed above,
        # each interval represents one valid factor, regardless of multiplicity.
        from sympy import Poly, Rational, Symbol

        polynomial = Poly.from_list([Rational(cash) for cash in flows], Symbol("x"))
        roots = polynomial.intervals(inf=0, eps=Rational(1, 10**18))
        if not roots:
            return None, "No yearly return makes keeping and selling worth the same."
        if len(roots) > 1:
            return None, "No single return. Keeping and selling tie at more than one rate."
        (left, right), _ = roots[0]
        return float((left + right) / 2 - 1), None

    # Exactly one sign change gives one positive root in (1 + return).
    low, high = 0.0, 1.0
    while _balance(flows, high) > 0:
        high = _finite("return factor", high * 2)
    for _ in range(100):
        mid = (low + high) / 2
        value = _balance(flows, mid)
        if value == 0 or mid in (low, high):
            break
        if value > 0:
            low = mid
        else:
            high = mid
    return mid - 1, None


def _calculate(h, case, years, growth, inflation, other):
    """Apply validated holding and case amounts, whole years and rates above -1."""
    debt = h["debt"]
    taken = h["depreciation_taken"]
    today = _sale(h, h["value"], debt, taken)
    if h["kind"] == "deposit":
        today -= h["value"] * h["penalty_today"]
    # Proceeds within rounding noise of zero are zero, so no return is reported.
    if abs(today) <= max(MONEY_ABS_TOLERANCE, MONEY_REL_TOLERANCE * h["value"]):
        today = 0.0
    cash = []
    for year in range(years):
        income = case["income"] * (1 + case["income_growth"]) ** year
        costs = case["costs"] * (1 + case["cost_growth"]) ** year
        interest = debt * h["loan_rate"]
        principal = min(debt, max(0, h["loan_payment"] - interest))
        debt -= principal
        taxable = income - costs - interest - h["yearly_depreciation"]
        cash.append(income - costs - interest - principal - max(0, taxable) * h["income_tax"])
        taken = min(h["tax_basis"], taken + h["yearly_depreciation"])
    end = _sale(h, h["value"] * (1 + growth) ** years, debt, taken)
    flows = [-today, *cash]
    flows[-1] += end
    difference = _finite("keep minus sell", _balance(flows, 1 + other) / (1 + inflation) ** years)
    rate, reason = _break_even(flows)
    return dict(sold_today=today, annual_cash=cash, cash_at_end=end, loan_left=debt,
                price_growth=growth, yearly_return=rate, break_even=rate, reason=reason,
                real_return=None if rate is None else fisher_real_rate(rate, inflation),
                keep_minus_sell=difference)


def keep_or_sell(spec: dict) -> dict:
    """Compare a nonempty list of holding records over 1 to 100 whole years.

    Amounts and day counts are nonnegative, fractions are in [0, 1], and
    growth rates exceed -1. Use finite Python or NumPy real scalars, integer
    counts, dates or ISO date text. Missing evidence or amounts block ranking.
    """
    spec = _mapping(spec, "keep_or_sell")
    years = spec.get("years", 10)
    if type(years) is not int or not 1 <= years <= 100:
        raise ValueError("Provide 1 to 100 whole years")
    holdings = spec.get("holdings")
    if not isinstance(holdings, list) or not holdings:
        raise ValueError("Missing holdings")
    common = []
    _fields(spec, {"date": "date"}, common)
    rates = {}
    for key in ("inflation", "other_use"):
        data = _mapping(spec.get(key), key)
        prefix = key.replace("_", " ") + " "
        _fields(data, {**EVIDENCE, "rate": "growth"}, common, prefix)
        _evidence(data, spec.get("date"), common, prefix)
        rates[key] = data.get("rate")

    names, currencies = set(), set()
    rows = []
    for index, item in enumerate(holdings, 1):
        h = _mapping(item, "holding")
        issues = common.copy()
        _fields(h, HOLDING, issues)
        _evidence(h, spec.get("date"), issues)
        name = (h.get("name") or "").strip()
        if name:
            if name.casefold() in names:
                raise ValueError("Repeated holding name")
            names.add(name.casefold())
        if not _missing(h.get("currency")):
            check_currency(h["currency"])
            currencies.add(h["currency"])
            if len(currencies) > 1:
                raise ValueError("Compare one currency at a time")
        if h.get("kind") == "deposit":
            _fields(h, {"penalty_today": "fraction"}, issues)
        elif not _missing(h.get("kind")) and h["kind"] not in ("stock", "property", "cash"):
            raise ValueError("Unknown holding type")
        elif not _missing(h.get("kind")) and "penalty_today" in h:
            raise ValueError("Only deposits have an early penalty")
        growth = {}
        for k in CASES:
            h[k] = _mapping(h.get(k), k + " case")
            growth[k] = _case(h[k], k + " ", issues, years, rates["inflation"])
        row = dict(name=name or f"Holding {index}", issues=issues, days_to_cash=h.get("days_to_cash"),
                   base=None, bad=None)
        if not issues:
            if _short(h["loan_payment"], h["debt"] * h["loan_rate"]):
                raise ValueError("Loan payment must cover interest")
            total = h["depreciation_taken"] + years * h["yearly_depreciation"]
            if _short(h["tax_basis"], total):
                raise ValueError("Depreciation exceeds the tax basis")
            for k in CASES:
                row[k] = _calculate(h, h[k], years, growth[k], rates["inflation"], rates["other_use"])
        rows.append(row)

    ranked = all(not r["issues"] and r["base"]["real_return"] is not None for r in rows)
    if ranked:
        rows.sort(key=lambda r: r["base"]["real_return"], reverse=True)
    return dict(years=years, currency=next(iter(currencies), None), ranked=ranked,
                rows=rows, notice=NOTICE)
