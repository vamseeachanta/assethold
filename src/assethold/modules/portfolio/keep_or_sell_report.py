"""One offline page and its machine-readable figures for the portfolio workflow."""
from __future__ import annotations

import json
from datetime import date
from html import escape

from assethold.modules.workflow_io import record_outputs, to_plain_data, write_summary, write_text
from assethold.portfolio.keep_or_sell import CASES, keep_or_sell

METRICS = ("Keep minus sell", "Real return", "Break-even")


def _answer(result):
    rows = result["rows"]
    missing = sum(bool(r["issues"]) for r in rows)
    if missing:
        return f"Missing or stale inputs affect {missing} of {len(rows)} holdings, so there is no ranking."
    # Count at display precision so a rounding residual at break-even is a tie.
    period = "1 year" if result["years"] == 1 else f"{result['years']} years"
    if len(rows) == 1:
        outcomes = []
        for key in CASES:
            amount = round(rows[0][key]["keep_minus_sell"])
            outcomes.append("more" if amount > 0 else "less" if amount < 0 else "the same amount")
        return (f"After {period}, keeping leaves {outcomes[0]} in the base case "
                f"and {outcomes[1]} in the bad case compared with selling now.")
    base, bad = (sum(round(r[k]["keep_minus_sell"]) > 0 for r in rows) for k in CASES)
    return (f"After {period}, keeping beats selling for {base} of {len(rows)} holdings "
            f"in the base case and {bad or 'none'} in the bad case.")


def _money(amount, currency):
    whole = round(amount)
    sign = "+" if whole > 0 else "-" if whole < 0 else ""
    symbol = "$" if currency == "USD" else ""
    return f"{sign}{symbol}{abs(whole):,}"


def _row(row, currency):
    notes = list(row["issues"])
    values = []
    for key in CASES:
        case = row[key]
        if case is None:
            values.append(("—", "—", "—"))
            continue
        amount = _money(case["keep_minus_sell"], currency)
        if case["reason"]:
            notes.append(f"{key.title()} case. {case['reason']}")
            values.append((amount, "—", "—"))
        else:
            values.append((amount, f"{case['real_return']:.1%}", f"{case['break_even']:.1%}"))

    name = escape(row["name"]) + "".join(f"<small>{escape(note)}</small>" for note in notes)
    cells = [f'<th scope="row">{name}</th>']
    for label, pair in zip(METRICS, zip(*values)):
        for key, value in zip(CASES, pair):
            cells.append(f'<td data-label="{label} · {key}">{value}</td>')
    days = row["days_to_cash"]
    cells.append(f'<td data-label="Days to cash">{days if days is not None else "—"}</td>')
    return "<tr>" + "".join(cells) + "</tr>"


def _inputs(data):
    parts = []
    for key, value in data.items():
        label = escape(key.replace("_", " ").capitalize())
        if isinstance(value, dict):
            parts.append(f"<details><summary>{label}</summary>{_inputs(value)}</details>")
        elif isinstance(value, list):
            for i, item in enumerate(value, 1):
                name = (item or {}).get("name") or f"Holding {i}"
                parts.append(f"<details><summary>{escape(name)}</summary>{_inputs(item or {})}</details>")
        else:
            parts.append(f"<div>{label} &nbsp; <b>{escape(str(value)) if value is not None else 'Missing'}</b></div>")
    return "".join(parts)


def _page(result, status):
    """Render a validated comparison with its inputs and screening status."""
    inputs = result["inputs"]
    label = "SYNTHETIC · " if inputs.get("synthetic") is True else ""
    order = "Highest base real return first." if result["ranked"] else "Input order. No ranking."
    groups = "".join(f'<th colspan="2" scope="colgroup">{name}</th>' for name in METRICS)
    cases = "".join(f'<th scope="col">{key.title()}</th>' for _ in METRICS for key in CASES)
    rows = "".join(_row(row, result["currency"]) for row in result["rows"])
    other = (inputs.get("other_use") or {}).get("rate")
    units = "dollars" if result["currency"] == "USD" else result["currency"] or "money"
    comparison = ""
    if isinstance(other, (int, float)):
        comparison = f"Selling now means reinvesting the proceeds at {other:.1%} a year after tax."
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Keep or sell comparison</title>
<style>
body{{margin:auto;padding:1rem;max-width:68rem;font:1rem/1.5 system-ui;color:#172f3c;overflow-wrap:anywhere}}
h1{{font-size:clamp(1.3rem,2.4vw,1.8rem);line-height:1.3;text-wrap:balance}}
h2{{font-size:1.2rem;margin-top:2rem}}
table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}
td,th{{padding:.7rem .6rem;border-bottom:1px solid #b6cbcd;text-align:right}}
thead{{background:#144859;color:white}}thead th[colspan]{{text-align:center}}
thead th:first-child[rowspan]{{text-align:left}}
thead tr:last-child{{background:#e5f3f2;color:#144859;font-size:.9rem}}
tbody th{{text-align:left;max-width:15rem}}tbody tr:nth-child(even){{background:#f6f9fa}}
td:nth-of-type(-n+2){{font-weight:650}}td:nth-of-type(odd){{border-left:1px solid #cbdcdc}}
small{{display:block;color:#834115;font-weight:500}}
summary{{cursor:pointer;color:#144859;font-weight:600}}details{{margin:.5rem;padding-left:.7rem;border-left:2px solid #b6cbcd}}
@media(max-width:56rem){{
thead{{display:none}}table,tbody,tr,th,td{{display:block}}tr{{margin-bottom:1rem}}
tbody th{{max-width:none;background:#144859;color:white}}small{{color:#fff1ca}}
td,th{{padding:.45rem .55rem}}td:nth-of-type(odd){{border-left:0}}
td{{display:grid;grid-template-columns:1fr auto;gap:.25rem}}
td:before{{content:attr(data-label);text-align:left;font-weight:400}}
}}</style>
<h1>{escape(result['answer'])}</h1>
<p>{label}{comparison} A plus means keeping leaves more in today's {units}.</p>
<table><thead><tr><th rowspan="2" scope="col">Holding</th>{groups}
<th rowspan="2" scope="col">Days to cash</th></tr><tr>{cases}</tr></thead><tbody>{rows}</tbody></table>
<p><b>Real return</b> is what you earn each year after costs, tax and inflation.
<b>Break-even</b> is the yearly rate you would need to earn after tax, before inflation,
to match keeping. <b>Days to cash</b> is how long you wait for the money if you sell now.</p>
<p>{order} {result['notice']}</p>
<h2>Inputs and sources</h2>
<p>Calculation check · {status}. Rates are fractions except projection fields marked pct (percent).</p>
{_inputs(inputs)}
<h2>How it is calculated</h2>
<p>Each sale deducts costs, debt and tax. The gain above the basis reduced by depreciation is
taxed first at the recapture rate up to depreciation taken, then at the gain rate.
Losses give no relief. An early deposit penalty reduces only today's proceeds.</p>
<p>Each year ends with income less costs, interest, principal and tax. Tax applies only to
positive income after costs, interest and depreciation. Cash and bonds held to maturity keep their nominal principal
when projected. Other projections close the price gap over the period and compound real price growth
with inflation. Each case supplies its own income.</p>
<p>Both today's proceeds and each year's cash grow at the same after-tax rate until the end.
We adjust the difference for inflation. If no rate or several rates make the two choices
equal, the row explains why there is no single return to show.</p>
<p>Whole years and one rate per tax type. No 1031 exchange, step-up, state tax rules or refinancing.</p>
<h2>Continual improvement</h2><p>Comparing estimated and actual cash flows over time can reveal persistent gaps.</p>
</html>
"""


def write_comparison(cfg: dict, spec: dict, outputs: dict) -> dict:
    """Write a keep_or_sell specification to the workflow's JSON and HTML paths."""
    result = keep_or_sell(spec)
    result["answer"] = _answer(result)
    # YAML dates may be native dates. Preserve them in both outputs as ISO text.
    result["inputs"] = json.loads(json.dumps(to_plain_data(spec), default=date.isoformat, allow_nan=False))
    status = "PASS"
    if any(row["issues"] for row in result["rows"]):
        status = "FAIL"
    elif any(row[k]["reason"] for row in result["rows"] for k in CASES):
        status = "FLAG"
    return record_outputs(cfg, "portfolio", [
        write_summary(outputs["summary_json"], screening_status=status, details=result),
        write_text(outputs["report_html"], _page(result, status)),
    ])
