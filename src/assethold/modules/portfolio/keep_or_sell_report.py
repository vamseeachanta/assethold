"""One offline page and its machine-readable figures for the portfolio workflow."""
from __future__ import annotations

import json
from datetime import date
from html import escape

from assethold.modules.workflow_io import record_outputs, write_summary, write_text
from assethold.portfolio.keep_or_sell import CASES, keep_or_sell

HEADINGS = ("Holding", "Real return · base", "Real return · bad",
            "Keep minus sell · base", "Keep minus sell · bad", "Break-even", "Days to cash")


def _answer(result):
    rows = result["rows"]
    missing = sum(bool(r["issues"]) for r in rows)
    if missing:
        return f"Missing or stale inputs affect {missing} of {len(rows)} holdings, so there is no ranking."
    # Count at display precision so a rounding residual at break-even is a tie.
    counts = [sum(round(r[k]["keep_minus_sell"], 2) > 0 for r in rows) for k in CASES]
    period = "1 year" if result["years"] == 1 else f"{result['years']} years"
    if len(rows) == 1:
        outcomes = []
        for key in CASES:
            amount = round(rows[0][key]["keep_minus_sell"], 2)
            outcomes.append("more" if amount > 0 else "less" if amount < 0 else "the same amount")
        return (f"After {period}, keeping leaves {outcomes[0]} in the base case "
                f"and {outcomes[1]} in the bad case compared with the other use.")
    return (f"After {period}, keeping leaves more money for {counts[0]} of "
            f"{len(rows)} holdings in the base case and {counts[1]} in the bad case.")


def _row(row):
    notes = list(row["issues"])
    returns, differences, rates = [], [], []
    for key in CASES:
        case = row[key]
        if case and case["reason"]:
            notes.append(f"{key.title()} case. {case['reason']}")
        if case and case["real_return"] is not None:
            returns.append(f"{case['real_return']:.4%}")
            rates.append(f"{case['break_even']:.4%} in the {key} case")
        else:
            returns.append("—")
        if case:
            amount = round(case["keep_minus_sell"], 2)
            differences.append(f"{amount:+,.2f}" if amount else "0.00")
        else:
            differences.append("—")
    equal = "—"
    if rates:
        equal = "Both paths match if the other use earns " + " and ".join(rates) + " after tax."
    days = row["days_to_cash"]
    cells = [*returns, *differences, equal, str(days) if days is not None else "—"]
    name = escape(row["name"]) + "".join(f"<small>{escape(note)}</small>" for note in notes)
    return (f'<tr><th scope="row">{name}</th>' +
            "".join(f'<td data-label="{label}">{cell}</td>' for label, cell in zip(HEADINGS[1:], cells))
            + "</tr>")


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
            parts.append(f"<div>{label} &nbsp; <b>{escape(str(value)) if value is not None else '—'}</b></div>")
    return "".join(parts)


def _page(result, status):
    inputs = result["inputs"]
    label = "SYNTHETIC · " if inputs.get("synthetic") is True else ""
    order = "Highest base real return first." if result["ranked"] else "Input order. No ranking."
    header = "".join(f'<th scope="col">{h}</th>' for h in HEADINGS)
    rows = "".join(_row(row) for row in result["rows"])
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Keep or sell comparison</title>
<style>
body{{margin:auto;padding:1rem;max-width:72rem;font:1rem/1.5 system-ui;color:#172f3c;overflow-wrap:anywhere}}
h1{{font-size:1.45rem}}h2{{font-size:1.2rem;margin-top:2rem}}
table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}
td,th{{padding:.6rem;border-bottom:1px solid #b6cbcd;text-align:right}}
th:first-child,td:nth-child(6){{text-align:left;max-width:16rem}}
thead{{background:#144859;color:white}}small{{display:block;color:#834115}}
summary{{cursor:pointer;color:#144859;font-weight:600}}details{{margin:.5rem;padding-left:.7rem;border-left:2px solid #b6cbcd}}
@media(max-width:56rem){{
thead{{display:none}}table,tbody,tr,th,td{{display:block}}tr{{margin-bottom:1rem}}
th:first-child,td:nth-child(6){{max-width:none}}th{{background:#e5f3f2}}
td{{display:grid;grid-template-columns:48% 1fr;gap:.25rem}}td:before{{content:attr(data-label);text-align:left}}
}}</style>
<h1>{escape(result['answer'])}</h1>
<p>{label}{result['notice']}</p>
<p>Real returns are yearly after inflation, costs and tax. Differences are in today's
{result['currency'] or 'money'} at year {result['years']}. Positive means more from keeping. {order}</p>
<table><thead><tr>{header}</tr></thead><tbody>{rows}</tbody></table>
<h2>Inputs and sources</h2>
<p>Calculation check · {status}. Rates are fractions except projection fields marked pct (percent).
Days to cash measure the wait for today's proceeds.</p>
{_inputs(inputs)}
<h2>How it is calculated</h2>
<p>Each sale deducts costs, debt and tax. The gain above the basis reduced by depreciation is
taxed first at the recapture rate up to depreciation taken, then at the gain rate.
Losses give no relief. An early deposit penalty reduces only today's proceeds.</p>
<p>Each year ends with income less costs, interest, principal and tax. Tax applies only to
positive income after costs, interest and depreciation. Projected prices use real growth,
close any reverting price gap over the period and add inflation. Income is counted separately.</p>
<p>The yearly return equates today's proceeds to discounted cash and the final sale.
Dividing one plus this return by one plus inflation and subtracting one gives the real return.
The nominal return is also the break-even rate. Both today's proceeds and each year's cash
grow at the other after-tax rate until the end. The difference is divided by cumulative inflation.</p>
<p>Whole years and one rate per tax type. No 1031 exchange, step-up, state tax rules or refinancing.</p>
<h2>Continual improvement</h2><p>Comparing estimated and actual cash flows over time can reveal persistent gaps.</p>
</html>
"""


def write_comparison(cfg, spec, outputs):
    result = keep_or_sell(spec)
    result["answer"] = _answer(result)
    # YAML dates may be native dates. Preserve them in both outputs as ISO text.
    result["inputs"] = json.loads(json.dumps(spec, default=date.isoformat, allow_nan=False))
    status = "PASS"
    if any(row["issues"] for row in result["rows"]):
        status = "FAIL"
    elif any(row[k]["reason"] for row in result["rows"] for k in CASES):
        status = "FLAG"
    return record_outputs(cfg, "portfolio", [
        write_summary(outputs["summary_json"], screening_status=status, details=result),
        write_text(outputs["report_html"], _page(result, status)),
    ])
