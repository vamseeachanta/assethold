#!/usr/bin/env python3
"""Build the deterministic, offline returns dashboard from frozen inputs.

Run python analyze.py [config.yaml]. Only PyYAML is needed beyond the
standard library and the repository's shared return calculations.
"""
import bisect
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction
import json
import math
from pathlib import Path
import statistics
import sys

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
from assethold.returns import amount, modified_dietz, time_weighted_return, xirr


def to_date(value):
    """Accept a calendar date or ISO date string without a time component."""
    if type(value) is date:
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    raise ValueError("not available: invalid calendar date")


def ms(day):
    return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp() * 1000)


cfg_path = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "config.example.yaml"
CFG = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
# PyYAML parses unquoted timestamps itself. Give quoted ISO timestamps
# the same calendar date, without converting to a different time zone.
as_of = CFG["portfolio"]["as_of"]
if isinstance(as_of, str) and as_of[10:11] in ("T", " "):
    as_of = datetime.fromisoformat(as_of)
if not isinstance(as_of, (date, str)):
    raise ValueError("not available: invalid report date")
AS_OF = to_date(as_of.date() if isinstance(as_of, datetime) else as_of)
BENCH = CFG["benchmark"]["primary"]
try:
    with (HERE / "benchmark_prices.json").open(encoding="utf-8") as file:
        PRICES = json.load(file)
except FileNotFoundError:
    PRICES = {}
PX = {to_date(k): v for k, v in PRICES.get(BENCH, {}).items()}
PXD = sorted(PX)


def price_at(day):
    """Use a current close or the latest completed month-end, allowing weekends."""
    i = bisect.bisect_right(PXD, day)
    if not i:
        raise ValueError(f"not available: no prior benchmark price for {day}")
    quoted = PXD[i - 1]
    month_end = day.replace(day=1) - timedelta(days=1)
    if (day + timedelta(days=1)).month != day.month:
        month_end = day
    # Monthly closes can precede calendar month-end when markets are closed.
    if quoted < month_end - timedelta(days=3):
        raise ValueError(f"not available: stale benchmark price for {day}")
    price = amount(PX[quoted], f"benchmark price for {quoted}")
    if price <= 0:
        raise ValueError(f"not available: invalid benchmark price for {quoted}")
    return price


def benchmark_curve(start, end, opening, flows):
    """Replay nonnegative capital and signed flows between two calendar dates.

    Amounts must be finite reals. Flow pairs (date, amount) follow the opening
    date and include the end date. The opening balance already includes day one.
    """
    if type(start) is not date or type(end) is not date or start >= end:
        raise ValueError("not available: invalid benchmark interval")
    validated = amount(opening, "opening balance")
    # A combined opening is already exact. A float round trip can lose cents.
    capital = opening if isinstance(opening, Fraction) else Fraction(str(validated))
    if capital < 0:
        raise ValueError("not available: negative opening balance")
    # Use the decimal amounts and closes as exact ratios. Rounding each trade
    # to binary shares can leave a short position after an exact withdrawal.
    if isinstance(flows, (str, bytes, dict)):
        raise ValueError("not available: expected dated cash flows")
    by_day = defaultdict(Fraction)
    try:
        for day, cash in flows:
            if type(day) is not date or not start < day <= end:
                raise ValueError("invalid flow date")
            by_day[day] += Fraction(str(amount(cash, "cash flow")))
    except (TypeError, ValueError):
        raise ValueError("not available: invalid dated cash flow") from None

    shares = capital / Fraction(str(price_at(start))) if capital else Fraction()
    curve, working = [], []
    dates = {d for d in PXD if start < d < end} | {start, end}
    for day in sorted(dates | by_day.keys()):
        cash = by_day.get(day)
        if cash:
            shares += cash / Fraction(str(price_at(day)))
            if shares < 0:
                raise ValueError("not available: withdrawal exceeds benchmark value")
            capital += cash
        if day not in dates:
            continue
        value = shares * Fraction(str(price_at(day))) if shares or day == end else Fraction()
        curve.append([ms(day), float(round(value, 2))])
        working.append([ms(day), float(round(capital, 2))])
    return curve, working


def read_account(acc):
    """Read a member's dated year-end mapping and optional list of signed flows.

    Dates are calendar dates or ISO date strings. Amounts must be finite reals.
    """
    if not isinstance(acc, dict) or not isinstance(acc.get("year_end"), dict):
        raise ValueError("not available: missing or invalid year-end values")
    balances = {}
    for key, value in acc["year_end"].items():
        day = to_date(key)
        if day <= AS_OF:
            balances[day] = amount(value, "year-end value")
    dates = sorted(balances)
    if not dates or dates[-1] != AS_OF:
        raise ValueError("not available: missing or stale valuation at the report date")
    if len(dates) < 2 or any(b.year != a.year + 1 for a, b in zip(dates, dates[1:])):
        raise ValueError("not available: missing opening or intermediate year-end value")
    flows = []
    external = acc.get("external_flows", [])
    if not isinstance(external, list):
        raise ValueError("not available: expected a list of cash flows")
    for flow in external:
        if not isinstance(flow, dict):
            raise ValueError("not available: invalid cash flow")
        day = to_date(flow.get("date"))
        if dates[0] < day <= dates[-1]:
            flows.append((day, amount(flow.get("amount"), "cash flow")))
    return balances, sorted(flows)


def measure(issues, key, calculation, *args):
    try:
        return calculation(*args)
    except ValueError as exc:
        issues[key] = str(exc)
        return None


def rounded(value):
    return round(value, 4) if value is not None else None


def build_account(acc):
    """Build a named account or a nonempty list of members with matching dates.

    Each member follows read_account. Optional cash maps calendar dates to
    finite real balances. Invalid cash affects only the cash figures.
    """
    if (not isinstance(acc, dict) or not isinstance(acc.get("id"), str)
            or not acc["id"].strip() or not isinstance(acc.get("type", ""), str)):
        raise ValueError("not available: invalid account or identifier")
    issues = {}
    daily = {"clone": [], "working_capital": [], "events": [], "actual": []}
    risk = {"max_drawdown": None, "vol_annual": None}
    result = {"id": acc["id"], "type": acc.get("type", ""), "years": [],
              "risk": risk, "lifetime_xirr": None, "lifetime_twr": None,
              "net_contributed": None, "clone_end": None, "end_value": None,
              "daily": daily, "issues": issues}
    try:
        members = acc.get("members", [acc])
        if not isinstance(members, list):
            raise ValueError("not available: expected a list of accounts")
        accounts = [read_account(a) for a in members]
        if not accounts or any(b.keys() != accounts[0][0].keys() for b, _ in accounts):
            raise ValueError("not available: combined valuations need matching dates")
        dates = sorted(accounts[0][0])
        # Sum the same decimal amounts used to settle the benchmark flows.
        totals = {d: sum(Fraction(str(b[d])) for b, _ in accounts) for d in dates}
        balances = {d: amount(total, "account balance") for d, total in totals.items()}
        flows = sorted(flow for _, account_flows in accounts for flow in account_flows)
    except (ValueError, KeyError) as exc:
        reason = str(exc)
        issues["end_value"] = reason if reason.startswith("not available") else "not available: invalid account date"
        return result

    cash = acc.get("cash", {})
    try:
        if not isinstance(cash, dict):
            raise ValueError
        cash = {to_date(k): v for k, v in cash.items()}
    except ValueError:
        issues["cash"] = "not available: invalid dated cash balances"
        cash = {}
    returns = []
    wealth = peak = 1.0
    drawdowns = []
    for d0, d1 in zip(dates, dates[1:]):
        start, end = balances[d0], balances[d1]
        period = [(d, a) for d, a in flows if d0 < d <= d1]
        net = math.fsum(a for _, a in period)
        cf = [(d0, -start)] + [(d, -a) for d, a in period] + [(d1, end)]
        rate = measure(issues, f"{d1.year} TWR", modified_dietz, start, end, period, d0, d1)
        xr = measure(issues, f"{d1.year} XIRR", xirr, cf)
        returns.append(rate)
        if rate is not None and len(drawdowns) == len(returns) - 1:
            wealth *= 1 + rate
            peak = max(peak, wealth)
            drawdowns.append(wealth / peak - 1)
        row = {"year": d1.year, "start": round(start, 2), "end": round(end, 2),
               "net_flow": round(net, 2), "gain": round(end - start - net, 2),
               "twr": rounded(rate), "xirr": rounded(xr),
               "drawdown": rounded(drawdowns[-1]) if len(drawdowns) == len(returns) else None}
        if d1 in cash:
            c = measure(issues, f"{d1.year} cash", amount, cash[d1], "cash balance")
            if c is not None:
                row.update(cash=round(c, 2), invested=round(end - c, 2),
                           cash_pct=round(c / end, 4) if end else None)
        result["years"].append(row)

    twr = measure(issues, "lifetime_twr", time_weighted_return, returns)
    result["lifetime_twr"] = rounded(twr)
    if twr is not None:
        risk["max_drawdown"] = rounded(min(drawdowns))
        if len(returns) > 1:
            risk["vol_annual"] = rounded(statistics.pstdev(returns))
        else:
            issues["vol_annual"] = "not available: need two annual returns"
    else:
        issues["risk"] = "not available: incomplete annual returns"

    first, last = dates[0], dates[-1]
    opening, closing = balances[first], balances[last]
    cf = [(first, -opening)] + [(d, -a) for d, a in flows] + [(last, closing)]
    result["lifetime_xirr"] = rounded(measure(issues, "lifetime_xirr", xirr, cf))
    result["end_value"] = round(closing, 2)
    capital = totals[first]
    for day, value in flows:
        capital += Fraction(str(value))
        daily["events"].append({"t": ms(day), "amt": round(value, 2),
                                "cum": float(round(capital, 2)), "type": "in" if value >= 0 else "out"})
    result["net_contributed"] = float(round(capital, 2))
    daily["actual"] = [[ms(d), round(balances[d], 2)] for d in dates]
    clone = measure(issues, "clone_end", benchmark_curve, first, last, totals[first], flows)
    if clone is not None:
        daily["clone"], daily["working_capital"] = clone
        result["clone_end"] = daily["clone"][-1][1]
    return result


ACC = {}
for member in CFG["accounts"]:
    account = build_account(member)
    aid = account["id"]
    if aid == "combined" or aid in ACC:
        raise ValueError("not available: duplicate or reserved account ID")
    ACC[aid] = account
ACC["combined"] = build_account({"id": "combined", "type": "all", "members": CFG["accounts"]})
DATA = {"meta": {"owner": CFG["portfolio"]["owner"], "as_of": str(AS_OF),
                 "benchmark": BENCH, "cash_rate": CFG["benchmark"].get("cash_rate_apy")},
        "order": list(ACC), "accounts": ACC}

html = ((HERE / "template.html").read_text(encoding="utf-8")
        .replace("/*__ECHARTS__*/", (HERE / "echarts.min.js").read_text(encoding="utf-8"))
        .replace("/*__DATA__*/", json.dumps(DATA, sort_keys=True, allow_nan=False))
        .replace("/*__APP__*/", (HERE / "app.js").read_text(encoding="utf-8"))
        .replace("__OWNER__", str(DATA["meta"]["owner"]))
        .replace("__ASOF__", str(AS_OF))
        .replace("__BENCH__", BENCH))
out = HERE / CFG.get("options", {}).get("output", "dashboard.html")
with out.open("w", encoding="utf-8", newline="\n") as file:
    file.write(html)
print(f"wrote {out} ({round(len(html)/1024)} KB)")


def display(value, fmt):
    return "not available" if value is None else fmt.format(value)


for aid, account in ACC.items():
    print(f"  {aid:12} end {display(account['end_value'], '${:,.0f}')}  "
          f"vs benchmark-clone {display(account['clone_end'], '${:,.0f}')}  "
          f"lifetime XIRR {display(account['lifetime_xirr'], '{:.1%}')}  "
          f"MDD {display(account['risk']['max_drawdown'], '{:.1%}')}")
    for label, issue in account["issues"].items():
        print(f"    {label}: {issue}")
