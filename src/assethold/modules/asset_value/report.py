# ABOUTME: One-page asset-class contrast report (Markdown, HTML built from it) from the projection rows.
# ABOUTME: General education only (issue #45); every practice point is tied to a number in the report.
"""Asset-class contrast report.

``build_report(spec, rows)`` takes a validated input file (``projection.load_inputs``)
and its rows (``projection.project``) and returns the Markdown report and the HTML
built from it. The report opens with the answer: which classes sit above or below
their fundamental anchors, and which class has the highest real return in each
scenario. Nothing is fetched and no value is built in: every figure comes from the
caller's input file. Method: ``docs/asset_value_method.md``.
"""

from __future__ import annotations

import html as _html
import re
from dataclasses import dataclass, field
from typing import Any

from assethold.modules.asset_value.projection import GROSS, NET, SCENARIOS, return_key, summarise
from assethold.returns import amount

EDUCATION_LINE = (
    "General education only, not personalised financial advice: no security is named "
    "and no real holdings are used."
)
SCENARIO_LABELS = {
    "base": "base",
    "higher_inflation": "higher inflation",
    "policy_normalised": "policy normalised",
}
_AT_ANCHOR_TOL_PCT = 1e-9  # a gap this close to zero is reported as "at its anchor"


@dataclass
class Report:
    markdown: str
    html: str
    above_anchor: list[str] = field(default_factory=list)
    below_anchor: list[str] = field(default_factory=list)
    at_anchor: list[str] = field(default_factory=list)
    no_anchor: list[str] = field(default_factory=list)
    best_by_scenario: dict[str, str] = field(default_factory=dict)
    lowest: tuple[str, str] | None = None


def _pct(value: float) -> str:
    return f"{value:.3f}"


def _gap(value: float | None) -> str:
    return "no anchor" if value is None else f"{value:+.3f}"


def _names(items: list[tuple[str, float]]) -> str:
    return ", ".join(f"{n} ({v:+.3f} %)" for n, v in items)


def _table(rows: list[dict[str, Any]], summary: dict[str, dict[str, Any]]) -> list[str]:
    by = {(r["asset_class"], r["scenario"]): r for r in rows}
    key = return_key(rows)
    net = key == NET
    out = [
        "| Class | Base | Higher inflation | Policy normalised | Low | High | Price vs anchor (%) |"
        + (" Base gross |" if net else ""),
        "|---|---|---|---|---|---|---|" + ("---|" if net else ""),
    ]
    for name, s in summary.items():
        cells = [_pct(by[(name, sc)][key]) for sc in SCENARIOS]
        out.append(
            f"| {name} | {' | '.join(cells)} | {_pct(s['low_pct_per_yr'])} | "
            f"{_pct(s['high_pct_per_yr'])} | {_gap(s['price_vs_anchor_pct'])} |"
            + (f" {_pct(by[(name, 'base')][GROSS])} |" if net else "")
        )
    return out


def _practice(rows: list[dict[str, Any]], summary: dict[str, dict[str, Any]], horizon: float,
              lowest: tuple[str, str, float]) -> list[str]:
    """Use the report's validated rows, matching summary and minimum, and positive horizon."""
    by = {(r["asset_class"], r["scenario"]): r for r in rows}
    key = return_key(rows)
    ret = {k: r[key] for k, r in by.items()}
    names = list(summary)
    delta = {n: ret[(n, "higher_inflation")] - ret[(n, "base")] for n in names}
    drop = min(names, key=lambda n: delta[n])
    rise = max(names, key=lambda n: delta[n])
    base = {n: ret[(n, "base")] for n in names}
    best, worst = max(names, key=base.get), min(names, key=base.get)
    gb, gw = (1 + base[best] / 100) ** horizon, (1 + base[worst] / 100) ** horizon
    w_best = gb / (gb + gw)
    inc = {n: by[(n, "base")]["income_yield_pct_per_yr"] for n in names}
    with_income = [n for n in names if inc[n] > 0]
    negative_income = [n for n in names if inc[n] < 0]
    # Cash and bonds held to maturity have no price component, even at zero yield.
    price_only = [n for n in names if inc[n] == 0
                  and by[(n, "base")]["method"] not in ("cash_tbill", "bond_real_yield")]
    h = f"{horizon:g}"
    if key == NET:
        gross = {n: by[(n, "base")][GROSS] for n in names}
        cost = {n: gross[n] - base[n] for n in names}
        most = max(names, key=lambda n: cost[n])
        least = min(names, key=lambda n: cost[n])
        fees_ev = (f" The base return after fees and tax is lower by {_pct(cost[least])} ({least}) to "
                   f"{_pct(cost[most])} %/yr ({most}): {most} goes from {_pct(gross[most])} gross to "
                   f"{_pct(base[most])} %/yr net (Table 1).")
    else:
        fees_ev = " Fees and tax are not modelled here."

    if "cash" in summary:
        cash = summary["cash"]
        cash_basis = ("its net return is its real yield less fees and tax" if key == NET
                      else "its return is its real yield and no more")
        cash_ev = (f"cash returns {_pct(cash['low_pct_per_yr'])} to {_pct(cash['high_pct_per_yr'])} %/yr "
                   f"real across the three scenarios. Cash has no price anchor, so {cash_basis} (Table 1).")
    else:
        cash_ev = "not established; the input file has no cash class."

    if with_income:
        income_ev = ("base real income yields before fees and tax include " if key == NET
                     else "classes with real income in the base case: ")
        income_ev += ", ".join(f"{n} ({_pct(inc[n])} %/yr)" for n in with_income) + "."
    else:
        income_ev = "no class in the input file has positive real income."
    if price_only:
        income_ev += (" For classes with no income, price changes less fees and tax explain the returns on "
                      if key == NET
                      else " Classes with none rest on the price alone: ")
        income_ev += ", ".join(f"{n} ({_pct(base[n])} %/yr base)" for n in price_only) + "."
    if negative_income:
        income_ev += (" Negative real income yields before fees and tax include " if key == NET
                      else " Real income below zero (inflation above the yield): ")
        income_ev += ", ".join(f"{n} ({_pct(inc[n])} %/yr)" for n in negative_income) + "."

    lname, lscen, lval = lowest
    # Half the position borrowed at no real cost and held, not rebalanced, for the horizon:
    # equity at the end is 2 x (asset growth) - 1 of the starting equity.
    equity_end = 2.0 * (1.0 + lval / 100.0) ** horizon - 1.0
    if equity_end > 0.0:
        lev_ev = (f"borrowing half the position at no real cost and holding it for {h} years leaves "
                  f"equity of {equity_end:.3f} of the start, {_pct((equity_end ** (1.0 / horizon) - 1.0) * 100.0)} "
                  "%/yr; the cost of the loan comes off on top.")
    else:
        lev_ev = (f"borrowing half the position at no real cost and holding it for {h} years loses all the "
                  "equity: the loan is larger than the asset at the end.")
    return [
        "- **Inflation, fees and tax.** Evidence: from the base to the "
        f"higher-inflation scenario the largest change is {drop}, {_pct(base[drop])} to "
        f"{_pct(ret[(drop, 'higher_inflation')])} %/yr real (Table 1).{fees_ev}",
        "- **Compounding costs.** Evidence: a cost of 1 %/yr comes off the real return almost point for "
        f"point; over {h} years it leaves {0.99 ** horizon:.3f} of the ending wealth the same return "
        "would give without it.",
        "- **Sensitivity to inflation.** Evidence: from the base "
        f"to the higher-inflation scenario the change runs from {delta[drop]:+.3f} %/yr ({drop}) to "
        f"{delta[rise]:+.3f} %/yr ({rise}) (Table 1).",
        f"- **Cash returns.** Evidence: {cash_ev}",
        "- **Changes in weights.** Evidence: base real returns run from "
        f"{_pct(base[worst])} %/yr ({worst}) to {_pct(base[best])} %/yr ({best}); left alone for {h} "
        f"years, an even split of the two drifts to {w_best:.3f} / {1 - w_best:.3f}.",
        f"- **Sources of real income.** Evidence: {income_ev}",
        "- **Borrowing in the lowest-return scenario.** Evidence: the lowest real "
        f"return in Table 1 is {_pct(lval)} %/yr ({lname}, {SCENARIO_LABELS[lscen]}); {lev_ev}",
    ]


def build_report(spec: dict[str, Any], rows: list[dict[str, Any]], *, chart_path: str | None = None,
                 title: str = "Asset classes in real terms: anchors and 10-year ranges") -> Report:
    """Render a validated spec and one projection row per class and scenario.

    Rates, yields and the positive horizon are finite real scalars. Only cash
    has a null price gap. The title and optional chart path are single-line text.
    """
    if not isinstance(spec, dict) or not isinstance(spec.get("classes"), dict):
        raise ValueError("not available: expected an asset class specification")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("not available: expected a list of projection rows")
    for label, text in (("title", title), ("chart_path", chart_path)):
        if label == "chart_path" and text is None:
            continue
        if not isinstance(text, str) or not text.strip() or "\n" in text or "\r" in text:
            raise ValueError(f"not available: invalid {label}")
    horizon = amount(spec.get("horizon_years", 10), "horizon_years")
    if horizon <= 0:
        raise ValueError("not available: horizon_years must be positive")

    # Validate before ranking or formatting. Keep the caller's projection intact.
    rows = [row.copy() for row in rows]
    for row in rows:
        name = row.get("asset_class")
        if not isinstance(name, str) or not name.strip() or name not in spec["classes"]:
            raise ValueError("not available: invalid asset_class")
        if not isinstance(row.get("scenario"), str) or row["scenario"] not in SCENARIOS:
            raise ValueError("not available: invalid scenario")
        method = spec["classes"][name]["method"]
        if not isinstance(row.get("method"), str) or row["method"] != method:
            raise ValueError("not available: projection method does not match inputs")
        for field_name in (GROSS, "income_yield_pct_per_yr"):
            row[field_name] = amount(row.get(field_name), field_name)
        for field_name in (NET, "real_growth_pct_per_yr", "fee_fraction_per_yr", "tax_rate_fraction"):
            if field_name in row:
                row[field_name] = amount(row[field_name], field_name)
        gap = "price_vs_anchor_pct"
        if gap not in row or row[gap] is not None or method != "cash_tbill":
            row[gap] = amount(row.get(gap), gap)

    costs = spec.get("costs")
    key = return_key(rows, costs=costs is not None)
    basis = "net of fees and tax" if key == NET else "gross before fees and tax"
    summary = summarise(rows)
    if set(summary) != set(spec["classes"]):
        raise ValueError("not available: class projections do not match inputs")
    gaps = [(n, s["price_vs_anchor_pct"]) for n, s in summary.items()]
    no_anchor = [n for n, g in gaps if g is None]
    anchored = [(n, g) for n, g in gaps if g is not None]
    at = [(n, g) for n, g in anchored if abs(g) <= _AT_ANCHOR_TOL_PCT]
    above = sorted([(n, g) for n, g in anchored if g > _AT_ANCHOR_TOL_PCT], key=lambda t: (-t[1], t[0]))
    below = sorted([(n, g) for n, g in anchored if g < -_AT_ANCHOR_TOL_PCT], key=lambda t: (t[1], t[0]))

    best: dict[str, str] = {}
    best_val: dict[str, float] = {}
    for sc in SCENARIOS:
        mine = [r for r in rows if r["scenario"] == sc]
        top = max(mine, key=lambda r: r[key])
        best[sc], best_val[sc] = top["asset_class"], top[key]
    low_row = min(rows, key=lambda r: r[key])
    lowest = (low_row["asset_class"], low_row["scenario"], low_row[key])

    synthetic = spec.get("synthetic") is True
    md: list[str] = [f"# {title}", "", EDUCATION_LINE, ""]
    if synthetic:
        md += ["**SYNTHETIC inputs: the figures exercise the method and describe no market.** "
               "No class is rich or cheap in fact on these numbers.", ""]

    md += ["## Executive summary", "", f"All return rankings and ranges are **{basis}**.", ""]
    if above:
        md.append(f"- Above {'their anchors' if len(above) > 1 else 'its anchor'}: {_names(above)}; "
                  "rich on this measure.")
    if below:
        md.append(f"- Below {'their anchors' if len(below) > 1 else 'its anchor'}: {_names(below)}; "
                  "cheap on this measure.")
    if at:
        md.append(f"- At {'their anchors' if len(at) > 1 else 'its anchor'}: {', '.join(n for n, _ in at)}.")
    if no_anchor:
        md.append(f"- No price anchor: {', '.join(no_anchor)}.")
    md.append("- Highest real return in each scenario: "
              + "; ".join(f"{SCENARIO_LABELS[sc]}, {best[sc]} ({_pct(best_val[sc])} %/yr)" for sc in SCENARIOS)
              + ".")
    md.append(f"- Lowest real return: {lowest[0]}, {_pct(lowest[2])} %/yr ({SCENARIO_LABELS[lowest[1]]}).")
    md += [f"- These are ranges, not forecasts: each price gap is assumed to close in full within "
           f"{horizon:g} years, which published work does not establish.", ""]

    md += ["## Chart", ""]
    if chart_path:
        md += [f"![Base real return with scenario whiskers, and price against anchor]({chart_path})", ""]
    else:
        md += ["Not built with this report; `scripts/data/build_asset_value_report.py` writes it.", ""]

    md += ["## Real returns", ""]
    md += _table(rows, summary)
    md += ["", f"Table 1. Annual real returns {basis} over {horizon:g} years (%/yr). "
           "Low and high span all three scenarios. Price gaps use base inputs."
           + (" The last column shows the gross base return." if key == NET else ""), ""]

    md += ["## Method in brief", "",
           "The gross annual real return over horizon H follows this formula.", "",
           "    (1 + income yield) x (1 + real growth) x (1 + price gap) ^ (-1/H) - 1", "",
           "Bonds held to maturity and cash omit the last factor. Anchors, sources and assumptions: "
           "`docs/asset_value_method.md`. Scenario bases:", ""]
    for sc in SCENARIOS:
        md.append(f"- {SCENARIO_LABELS[sc]}: {spec['scenarios'][sc].get('basis', '')}")
    md += ["", "## Inputs and sources", ""]
    for name, cls in spec["classes"].items():
        cites = cls.get("citations") or []
        if cites:
            text = "; ".join(f"{c.get('source')}, {c.get('locator')}"
                             + (f", retrieved {c['retrieved']}" if c.get("retrieved") else "") for c in cites)
        else:
            text = "not established; the input file cites no source for this class"
        md.append(f"- {name} ({cls['method']}): {text}.")
    if costs is not None:
        md.append(f"- fees and tax: {costs.get('basis') or 'not established; the input file gives no basis'}.")
    if spec.get("source_note"):
        md += ["", f"Input file note: {spec['source_note']}"]

    md += ["", "## Good practice for any holder", "",
           "Each calculation uses the figures above.", ""]
    md += _practice(rows, summary, horizon, lowest)

    md += ["", "## Continual improvement", "",
           "- [ ] Cited inputs for every class from the #43 tables, with retrieval dates, in place of "
           "SYNTHETIC values." if synthetic else
           "- [ ] Refresh the inputs when the #43 tables are rebuilt, with retrieval dates.",
           *([] if costs is not None else
             ["- [ ] Fees and tax as scenario inputs, so the first practice point carries a number."]),
           *(["- [ ] Tax deferral on unrealised gains and relief on losses: the net return taxes the "
              "whole nominal return each year."] if costs is not None else []),
           "- [ ] Partial reversion of the price gap once a published reversion speed is cited.",
           "- [ ] Ranges from the historical dispersion of 10-year real returns beside the scenario ranges.",
           ""]
    markdown = "\n".join(md)
    return Report(
        markdown=markdown,
        html=markdown_to_html(markdown, title=title),
        above_anchor=[n for n, _ in above],
        below_anchor=[n for n, _ in below],
        at_anchor=[n for n, _ in at],
        no_anchor=no_anchor,
        best_by_scenario=best,
        lowest=(lowest[0], lowest[1]),
    )


_IMG = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)$")


def _inline(text: str) -> str:
    out = _html.escape(text, quote=False)
    out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", out)


def markdown_to_html(markdown: str, *, title: str = "Report") -> str:
    """HTML for the Markdown subset this report writes (headings, lists, tables, images, code)."""
    body: list[str] = []
    mode: str | None = None

    def close() -> None:
        nonlocal mode
        if mode:
            body.append({"ul": "</ul>", "table": "</tbody></table>", "pre": "</pre>"}[mode])
        mode = None

    for line in markdown.splitlines():
        if line.startswith("    "):
            if mode != "pre":
                close()
                body.append("<pre>")
                mode = "pre"
            body.append(_html.escape(line[4:], quote=False))
            continue
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(set(c) <= {"-"} and c for c in cells):
                continue
            if mode != "table":
                close()
                body.append("<table><thead><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in cells)
                            + "</tr></thead><tbody>")
                mode = "table"
                continue
            body.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in cells) + "</tr>")
            continue
        if line.startswith("- "):
            if mode != "ul":
                close()
                body.append("<ul>")
                mode = "ul"
            item = line[2:]
            if item.startswith("[ ] "):
                item = "&#9744; " + _inline(item[4:])
            else:
                item = _inline(item)
            body.append(f"<li>{item}</li>")
            continue
        close()
        if not line.strip():
            continue
        m = re.match(r"^(#{1,3}) (.*)$", line)
        img = _IMG.match(line)
        if m:
            n = len(m.group(1))
            body.append(f"<h{n}>{_inline(m.group(2))}</h{n}>")
        elif img:
            body.append(f'<p><img src="{_html.escape(img.group(2))}" alt="{_html.escape(img.group(1))}"></p>')
        else:
            body.append(f"<p>{_inline(line)}</p>")
    close()
    style = ("body{font-family:system-ui,sans-serif;max-width:52rem;margin:2rem auto;padding:0 1rem;"
             "line-height:1.5;color:#1a1a1a}table{border-collapse:collapse}th,td{border:1px solid #bbb;"
             "padding:.25rem .5rem;text-align:right}th:first-child,td:first-child{text-align:left}"
             "img{max-width:100%}pre{background:#f4f4f4;padding:.5rem}")
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<title>{_html.escape(title)}</title><style>{style}</style></head><body>\n"
            + "\n".join(body) + "\n</body></html>\n")
