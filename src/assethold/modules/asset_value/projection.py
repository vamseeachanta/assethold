# ABOUTME: Building-block 10-year real-return projection under named scenarios (issue #44).
# ABOUTME: Reads a cited input file; returns one row per asset class and scenario.
"""Scenario projections.

Real annual return over the horizon H, in geometric form::

    (1 + income_yield) * (1 + real_growth) * (1 + valuation_gap) ** (-1 / H) - 1

The last factor closes the price gap to the anchor over H years. Classes whose
anchor does not revert (bonds held to maturity, cash) omit it. Ranges, not
point forecasts: the base scenario is the bar, the other scenarios the whiskers.
"""

from __future__ import annotations

import inspect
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
    return spec


def project(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per (asset class, scenario); rates in percent per year."""
    horizon = spec.get("horizon_years", 10)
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
    return rows


def project_from_file(path: str | Path) -> list[dict[str, Any]]:
    return project(load_inputs(path))


def summarise(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per class: base return (bar), low/high over all scenarios (whiskers), base price gap."""
    out: dict[str, dict[str, Any]] = {}
    for cname in dict.fromkeys(r["asset_class"] for r in rows):
        mine = [r for r in rows if r["asset_class"] == cname]
        base = next(r for r in mine if r["scenario"] == "base")
        vals = [r["real_return_pct_per_yr"] for r in mine]
        out[cname] = {
            "base_pct_per_yr": base["real_return_pct_per_yr"],
            "low_pct_per_yr": min(vals),
            "high_pct_per_yr": max(vals),
            "price_vs_anchor_pct": base["price_vs_anchor_pct"],
        }
    return out
