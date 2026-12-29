# ABOUTME: Building-block 10-year real-return projection under named scenarios (issue #44).
# ABOUTME: Reads a cited input file; returns one row per asset class and scenario.
"""Scenario projections.

Real annual return over the horizon H, in geometric form::

    (1 + income_yield) * (1 + real_growth) * (1 + valuation_gap) ** (-1 / H) - 1

The last factor closes the price gap to the anchor over H years. Classes whose
anchor does not revert (bonds held to maturity, cash) omit it. Ranges, not
point forecasts: the base scenario is the bar, the other scenarios the whiskers.

Fees and tax (issue #45) are caller inputs in an optional ``costs`` block; see
``net_real_return`` and docs/asset_value_method.md, section "Fees and tax".
"""

from __future__ import annotations

import inspect
import math
from pathlib import Path
from typing import Any

import yaml

from assethold.modules.asset_value.anchors import METHODS, _finite

SCENARIOS = ("base", "higher_inflation", "policy_normalised")


def building_block_real_return(
    income_yield: float,
    real_growth: float,
    valuation_gap: float | None,
    horizon_years: float,
) -> float:
    """Annual real return with the valuation gap closed over ``horizon_years``."""
    horizon = _finite("horizon_years", horizon_years)
    if horizon <= 0.0:
        raise ValueError(f"horizon_years must be > 0, got {horizon!r}")
    base = (1.0 + _finite("income_yield", income_yield)) * (1.0 + _finite("real_growth", real_growth))
    if valuation_gap is None:
        return base - 1.0
    gap = _finite("valuation_gap", valuation_gap)
    if gap <= -1.0:
        raise ValueError(f"valuation_gap must be > -1, got {gap!r}")
    return base * (1.0 + gap) ** (-1.0 / horizon) - 1.0


COST_KEYS = ("fee_fraction_per_yr", "tax_rate_fraction")


def net_real_return(
    real_return: float,
    *,
    fee_fraction_per_yr: float = 0.0,
    tax_rate_fraction: float = 0.0,
    inflation_fraction_per_yr: float | None = None,
) -> float:
    """Annual real return after a fee on assets and a tax on the nominal return.

    The fee is a fraction of assets taken once a year. The tax is a rate on the
    whole nominal return after the fee, taken each year as if realised (deferral
    is not modelled), with no relief on a nominal loss::

        g     = (1 + r) (1 - fee)
        N     = g (1 + inflation) - 1
        N_tax = N (1 - tax) if N > 0 else N
        r_net = (1 + N_tax) / (1 + inflation) - 1

    ``inflation_fraction_per_yr`` is required when the tax rate is above zero.
    """
    r = _finite("real_return", real_return)
    fee = _finite("fee_fraction_per_yr", fee_fraction_per_yr)
    tax = _finite("tax_rate_fraction", tax_rate_fraction)
    if not 0.0 <= fee < 1.0:
        raise ValueError(f"fee_fraction_per_yr must be in [0, 1), got {fee!r}")
    if not 0.0 <= tax <= 1.0:
        raise ValueError(f"tax_rate_fraction must be in [0, 1], got {tax!r}")
    if r <= -1.0:
        raise ValueError(f"real_return must be > -1, got {r!r}")
    if fee == 0.0 and tax == 0.0:
        return r
    g = (1.0 + r) * (1.0 - fee)
    if tax == 0.0:
        return g - 1.0
    if inflation_fraction_per_yr is None:
        raise ValueError("inflation_fraction_per_yr is required when tax_rate_fraction > 0: "
                         "the tax falls on the nominal return")
    infl = _finite("inflation_fraction_per_yr", inflation_fraction_per_yr)
    if infl <= -1.0:
        raise ValueError(f"inflation_fraction_per_yr must be > -1, got {infl!r}")
    nominal = g * (1.0 + infl) - 1.0
    if nominal > 0.0:
        nominal *= 1.0 - tax
    return (1.0 + nominal) / (1.0 + infl) - 1.0


def _class_costs(costs: dict[str, Any], cname: str) -> dict[str, float]:
    merged = {"fee_fraction_per_yr": 0.0, "tax_rate_fraction": 0.0}
    merged.update(costs.get("default") or {})
    merged.update((costs.get("classes") or {}).get(cname) or {})
    return merged


def check_costs(spec: dict[str, Any]) -> None:
    """Validate the optional ``costs`` block (layout in docs/asset_value_method.md)."""
    costs = spec.get("costs")
    if costs is None:
        return
    if not isinstance(costs, dict):
        raise ValueError("costs must be a mapping")
    unknown_top = set(costs) - {"basis", "default", "classes", "inflation_fraction_per_yr"}
    if unknown_top:
        raise ValueError(f"costs: unknown key(s) {sorted(unknown_top)}")
    for where, block in [("default", costs.get("default") or {})] + [
            (f"class {c!r}", b or {}) for c, b in (costs.get("classes") or {}).items()]:
        unknown = set(block) - set(COST_KEYS)
        if unknown:
            raise ValueError(f"costs, {where}: unknown key(s) {sorted(unknown)}; allowed {list(COST_KEYS)}")
    for cname in costs.get("classes") or {}:
        if cname not in spec["classes"]:
            raise ValueError(f"costs: unknown class {cname!r}")
    infl = costs.get("inflation_fraction_per_yr")
    taxed = any(_class_costs(costs, c)["tax_rate_fraction"] for c in spec["classes"])
    if taxed:
        if not isinstance(infl, dict) or any(sc not in infl for sc in SCENARIOS):
            raise ValueError("costs: a tax rate above zero needs inflation_fraction_per_yr for every "
                             f"scenario {list(SCENARIOS)}")
    for c in spec["classes"]:
        for sc in SCENARIOS:
            net_real_return(0.0, **_class_costs(costs, c),
                            inflation_fraction_per_yr=(infl or {}).get(sc) if taxed else None)
    if spec.get("synthetic") is not True and not str(costs.get("basis", "")).strip():
        raise ValueError("costs: a 'basis' is required in an input file that is not synthetic (citation)")


def _check_citations(spec: dict[str, Any]) -> None:
    if spec.get("synthetic") is True:
        return
    for name, cls in spec["classes"].items():
        cites = cls.get("citations") or []
        if not cites or not all(isinstance(c, dict) and c.get("source") and c.get("locator") for c in cites):
            raise ValueError(f"class {name!r}: every input file that is not synthetic needs a citation "
                             "with 'source' and 'locator' for each class")
    for name, sc in spec["scenarios"].items():
        if not str(sc.get("basis", "")).strip():
            raise ValueError(f"scenario {name!r}: a cited 'basis' is required (citation)")


def _check_inputs(where: str, method: str, inputs: dict[str, Any]) -> None:
    allowed = set(inspect.signature(METHODS[method]).parameters)
    unknown = set(inputs) - allowed
    if unknown:
        raise ValueError(f"{where}: unknown input(s) {sorted(unknown)} for method {method!r}")


def load_inputs(path: str | Path) -> dict[str, Any]:
    """Read and validate an input file (layout in docs/asset_value_method.md)."""
    spec = yaml.safe_load(Path(path).read_text())
    if not isinstance(spec, dict) or "classes" not in spec or "scenarios" not in spec:
        raise ValueError("input file needs 'classes' and 'scenarios'")
    missing = [s for s in SCENARIOS if s not in spec["scenarios"]]
    if missing:
        raise ValueError(f"missing scenario(s): {missing}")
    for name, cls in spec["classes"].items():
        method = cls.get("method")
        if method not in METHODS:
            raise ValueError(f"class {name!r}: unknown method {method!r}; one of {sorted(METHODS)}")
        _check_inputs(f"class {name!r}", method, cls.get("inputs", {}))
    for sname, sc in spec["scenarios"].items():
        for cname, over in (sc.get("overrides") or {}).items():
            if cname not in spec["classes"]:
                raise ValueError(f"scenario {sname!r}: unknown class {cname!r}")
            _check_inputs(f"scenario {sname!r}, class {cname!r}", spec["classes"][cname]["method"], over)
    _check_citations(spec)
    check_costs(spec)
    return spec


def project(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per (asset class, scenario); rates in percent per year."""
    horizon = spec.get("horizon_years", 10)
    check_costs(spec)
    costs = spec.get("costs")
    rows = []
    for cname, cls in spec["classes"].items():
        for sname in SCENARIOS:
            over = (spec["scenarios"][sname].get("overrides") or {}).get(cname, {})
            inputs = {**cls["inputs"], **over}
            a = METHODS[cls["method"]](**inputs)
            gap = a.valuation_gap if a.reverts else None
            ret = building_block_real_return(a.income_yield, a.real_growth, gap, horizon)
            rows.append({
                "asset_class": cname,
                "scenario": sname,
                "method": cls["method"],
                "real_return_pct_per_yr": ret * 100.0,
                "income_yield_pct_per_yr": a.income_yield * 100.0,
                "real_growth_pct_per_yr": a.real_growth * 100.0,
                "price_vs_anchor_pct": None if a.valuation_gap is None else a.valuation_gap * 100.0,
            })
            if costs is not None:
                cc = _class_costs(costs, cname)
                infl = (costs.get("inflation_fraction_per_yr") or {}).get(sname)
                net = net_real_return(ret, **cc, inflation_fraction_per_yr=infl if cc["tax_rate_fraction"] else None)
                rows[-1].update({
                    "fee_fraction_per_yr": float(cc["fee_fraction_per_yr"]),
                    "tax_rate_fraction": float(cc["tax_rate_fraction"]),
                    "net_real_return_pct_per_yr": net * 100.0,
                })
    return rows


def project_from_file(path: str | Path) -> list[dict[str, Any]]:
    return project(load_inputs(path))


GROSS = "real_return_pct_per_yr"
NET = "net_real_return_pct_per_yr"


def return_key(rows: list[dict[str, Any]], *, costs: bool = False) -> str:
    """Select one basis for every scenario, refusing incomplete comparisons."""
    if not rows:
        raise ValueError("not available: missing projection rows")
    net = costs or any(NET in row or "fee_fraction_per_yr" in row or "tax_rate_fraction" in row
                       for row in rows)
    key = NET if net else GROSS
    for row in rows:
        if row.get(key) is None or not math.isfinite(row[key]):
            raise ValueError(f"not available: missing or invalid {key}")
    return key


def summarise(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per class: base return (bar), low/high over all scenarios (whiskers), base price gap."""
    key = return_key(rows)
    out: dict[str, dict[str, Any]] = {}
    for cname in dict.fromkeys(r["asset_class"] for r in rows):
        mine = [r for r in rows if r["asset_class"] == cname]
        if len(mine) != len(SCENARIOS) or {r["scenario"] for r in mine} != set(SCENARIOS):
            raise ValueError(f"not available: incomplete or duplicate scenarios for {cname}")
        base = next(r for r in mine if r["scenario"] == "base")
        vals = [r[key] for r in mine]
        out[cname] = {
            "base_pct_per_yr": base[key],
            "low_pct_per_yr": min(vals),
            "high_pct_per_yr": max(vals),
            "price_vs_anchor_pct": base["price_vs_anchor_pct"],
        }
    return out
