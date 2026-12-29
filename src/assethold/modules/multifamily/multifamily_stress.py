# ABOUTME: Financial stress-test / sensitivity engine for the multifamily model (issue #36 item e).
# ABOUTME: Sweeps the percent-change arrays under `sensitivity:` in multifamily_2.yaml and re-runs the
# ABOUTME: existing underwriting pipeline to tabulate stressed IRR / equity-multiple / DSCR.

import copy
import itertools
from collections.abc import Mapping
from typing import Any

from assethold.modules.multifamily.multifamily_analysis import MultiFamily


# Mapping from the sensitivity-array key in the YAML config to the raw input it
# perturbs. Each entry describes how a percent-change value is applied to the
# *raw* project inputs that `add_missing_inputs` / `get_metrics` derive from, so
# the existing underwriting math is reused verbatim (nothing is re-implemented).
#
# All sensitivity values are percent changes: a value `d` scales the base input
# by `(1 + d/100)`.
SENSITIVITY_PARAMETERS = {
    # Operating expenses: scale every per-unit-per-year line in the expense
    # breakdown. add_expenses() sums these, so scaling them scales total opex.
    "entry_Operating_Expenses": {
        "label": "Operating Expenses",
        "kind": "operating_expenses",
    },
    # Renovation costs: scale the lump-sum renovation amount that
    # add_renovation_costs() spreads over the hold period.
    "entry_Renovation_Costs": {
        "label": "Renovation Costs",
        "kind": "renovation_costs",
    },
    # Loan interest rate: scale the annual loan rate `r`.
    "finance_Loan_r": {
        "label": "Loan Interest Rate",
        "kind": "loan_rate",
    },
    # Use the explicit growth assumption or the implied annual NOI rates.
    "entry_NOI_growth_rate": {
        "label": "NOI Growth Rate",
        "kind": "noi_growth_rate",
    },
    # Exit cap rate: scale the disposition cap rate used for sale proceeds.
    "exit_cap_rate": {
        "label": "Exit Cap Rate",
        "kind": "exit_cap_rate",
    },
}


def _apply_percent_change(project: dict[str, Any], kind: str, percent: float) -> float:
    """Scale a known raw project driver by a finite real percentage."""
    percent = MultiFamily._check_inputs(percent, f"{kind} percent change", scalar=True)
    # Check before scaling. A boolean rate multiplied by a float looks numeric.
    MultiFamily._check_inputs(project)
    if not percent:
        return 0
    factor = 1 + percent / 100
    entry, noi = project["entry"], project["NOI"]
    fixed_entry = entry.get("Cap_Rate") is not None and entry.get("Purchase_Price") is not None
    if kind == "operating_expenses":
        if fixed_entry or noi["amount"]:
            raise ValueError("operating expenses do not drive fixed cap-rate or supplied NOI")
        breakdown = entry["expenses_breakdown"]
        total = 0
        for category, fields in MultiFamily.EXPENSE_CATEGORIES:
            for field in fields:
                total += breakdown[category][field]
                breakdown[category][field] *= factor
        if not total:
            raise ValueError("operating expenses have a zero base")
        return 0
    if kind == "noi_growth_rate":
        if len(noi["amount"]) > 1:
            raise ValueError("supplied NOI schedule overrides NOI growth")
        if not noi["amount"] and not (entry.get("Cap_Rate") and noi.get("growth_rate") is not None):
            return percent
        driver, key = noi, "growth_rate"
    elif kind == "renovation_costs":
        driver, key = entry["renovation_costs"], "amount"
    elif kind == "loan_rate":
        driver, key = project["finance"]["loan"], "r"
        if driver.get("annual_loan_payment") is not None:
            if driver["annual_loan_payment"] != MultiFamily._annual_payment(driver):
                raise ValueError("stale annual_loan_payment disagrees with loan terms")
            driver["annual_loan_payment"] = None
    elif kind == "exit_cap_rate":
        driver, key = project["exit"], "Cap_Rate"
    else:
        raise ValueError(f"unknown sensitivity kind {kind}")
    if not driver.get(key):
        raise ValueError(f"{kind} has a missing or zero base")
    driver[key] *= factor
    return 0


def calculate_project(
    raw_project: object, changes: Mapping[str, float | None] | None = None,
    *, base_price: float | None = None,
) -> dict[str, Any]:
    """Price a raw project dict with optional finite percent changes by driver.

    Sweeps pass the positive baseline price. A standalone stress with a
    missing purchase price values the unstressed NOI before changing inputs.
    """
    if not isinstance(raw_project, dict):
        return {"status": "not available", "reason": "missing project inputs"}
    project = copy.deepcopy(raw_project)
    model = MultiFamily()
    try:
        if changes is not None and not isinstance(changes, Mapping):
            raise ValueError("changes must map sensitivity keys to percentages")
        get_sensitivity_arrays(project)
        if (changes and base_price is None
                and project["entry"].get("Purchase_Price") is None):
            baseline = copy.deepcopy(project)
            model.add_missing_inputs({"projects": [baseline]})
            base_price = baseline["entry"]["Purchase_Price"]
        implied_change = 0.0
        for key, percent in (changes or {}).items():
            kind = SENSITIVITY_PARAMETERS[key]["kind"]
            if percent is None:
                raise ValueError(f"missing percent change for {key}")
            change = _apply_percent_change(project, kind, percent)
            if change:
                implied_change = change
        config = {"projects": [project]}
        model.add_missing_inputs(
            config, noi_growth_change=implied_change, base_price=base_price
        )
        model.get_metrics(config)
    except KeyError as exc:
        return {"status": "not available", "reason": f"missing input {exc}"}
    except (ValueError, TypeError, ArithmeticError, AttributeError) as exc:
        return {"status": "not available", "reason": f"invalid project input: {exc}"}
    return project


def _metrics(project: dict[str, Any]) -> dict[str, Any]:
    """NOI index 1 follows entry NOI (index 0), which funds the first cash flow."""
    if project.get("status") == "not available":
        return project
    return {
        "irr": project["cash_flow"]["irr"],
        "equity_multiple": project["cash_flow"]["equity_multiple"],
        "dscr": project["finance"]["loan"]["dscr"],
        "noi_year_1": project["NOI"]["amount"][1],
    }


def get_sensitivity_arrays(project: dict[str, Any]) -> dict[str, list[float]]:
    """Read known nonempty lists of finite real percentages from a project dict."""
    if not isinstance(project, dict):
        raise ValueError("expected a project mapping")
    sensitivity = project.get("sensitivity", {})
    if not isinstance(sensitivity, dict):
        raise ValueError("sensitivity must map parameters to lists of percentages")
    arrays: dict[str, list[float]] = {}
    for key, deltas in sensitivity.items():
        if key not in SENSITIVITY_PARAMETERS:
            continue
        if not isinstance(deltas, list):
            raise ValueError(f"sensitivity.{key} must be a list of percentages")
        if deltas:
            arrays[key] = [
                MultiFamily._check_inputs(delta, f"{key} percent change", scalar=True)
                for delta in deltas
            ]
    return arrays


def run_one_way_sensitivity(
    raw_project: dict[str, Any], *, base_price: float | None = None
) -> list[dict[str, Any]]:
    """Sweep finite percent lists at one positive, unstressed purchase price.

    Each requested case gets a row even when the purchase cannot be priced.
    """
    arrays = get_sensitivity_arrays(raw_project)
    if base_price is None:
        baseline = calculate_project(raw_project)
        if baseline.get("status") != "not available":
            base_price = baseline["entry"]["Purchase_Price"]
    rows: list[dict[str, Any]] = []
    for key, deltas in arrays.items():
        label = SENSITIVITY_PARAMETERS[key]["label"]
        for percent in deltas:
            case = (
                calculate_project(raw_project, {key: percent}, base_price=base_price)
                if base_price is not None else baseline
            )
            rows.append({
                "parameter": key,
                "label": label,
                "percent_change": percent,
                **_metrics(case),
            })
    return rows


def run_stress_tests(config_filename: str = "multifamily_2.yaml", project_index: int = 0,
                     mode: str = "grid") -> dict[str, Any]:
    """Run financial stress tests for a multifamily project (issue #36 item e).

    Consumes the percent-change arrays under the project's ``sensitivity:`` block
    in the YAML config and re-runs the existing underwriting pipeline for each
    parameter combination, producing a stressed IRR / equity-multiple / DSCR
    matrix.

    Parameters
    ----------
    config_filename : str
        YAML config to load (resolved relative to the module dir if not found).
    project_index : int
        Which project in the config to stress-test.
    mode : {"grid", "one_way"}
        ``"grid"`` sweeps the full Cartesian product of all sensitivity arrays
        (combined stress). ``"one_way"`` varies one parameter at a time (tornado).

    Returns
    -------
    dict
        {
          "base": {irr, equity_multiple, dscr},          # unstressed metrics
          "parameters": {key: [percent, ...]},           # arrays consumed
          "parameter_order": [key, ...],                  # column order for grid
          "shape": (n0, n1, ...),                          # dims of the grid
          "rows": [ {<deltas...>, irr, equity_multiple, dscr}, ... ],
          "mode": mode,
        }
    """
    mf = MultiFamily()
    try:
        config = mf.get_config_data(config_filename) or {}
    except FileNotFoundError:
        return {"status": "not available", "reason": "missing project file"}
    settings = config.get("multifamily", config)
    if settings.get("stale"):
        return {"status": "not available", "reason": "stale project inputs"}
    projects = settings.get("projects") or []
    if not 0 <= project_index < len(projects):
        return {"status": "not available", "reason": "missing project"}
    raw_project = projects[project_index]
    return stress_project(raw_project, calculate_project(raw_project), mode)


def stress_project(
    raw_project: dict[str, Any], project: dict[str, Any], mode: str = "one_way"
) -> dict[str, Any]:
    """Sweep a raw project and its priced baseline in one_way or grid mode."""
    if not isinstance(project, dict) or not isinstance(raw_project, dict):
        return {"status": "not available", "reason": "missing project inputs"}
    if project.get("status") == "not available":
        return project
    if not isinstance(mode, str) or mode not in ("one_way", "grid"):
        return {"status": "not available", "reason": "expected one_way or grid mode"}
    try:
        price = MultiFamily._check_inputs(
            project["entry"]["Purchase_Price"], "Purchase_Price", scalar=True
        )
        if price <= 0:
            raise ValueError("Purchase_Price must be positive")
        base = _metrics(project)
        arrays = get_sensitivity_arrays(raw_project)
    except (KeyError, ValueError, TypeError, IndexError) as exc:
        return {"status": "not available", "reason": f"invalid stress inputs: {exc}"}
    if not arrays:
        return {"status": "not available", "reason": "no sensitivity changes supplied"}
    parameter_order = list(arrays.keys())

    result: dict[str, Any] = {
        "base": base,
        "parameters": arrays,
        "parameter_order": parameter_order,
        "mode": mode,
    }

    if mode == "one_way":
        result["rows"] = run_one_way_sensitivity(raw_project, base_price=price)
        result["shape"] = (len(result["rows"]),)
        return result

    # mode == "grid": full Cartesian product of the percent-change arrays
    shape = tuple(len(arrays[k]) for k in parameter_order)
    result["shape"] = shape

    rows: list[dict[str, Any]] = []
    delta_lists = [arrays[k] for k in parameter_order]
    for combo in itertools.product(*delta_lists):
        row = dict(zip(parameter_order, combo))
        row.update(_metrics(calculate_project(raw_project, row, base_price=price)))
        rows.append(row)

    result["rows"] = rows
    return result


def stress_matrix_to_dataframe(result: dict[str, Any]) -> Any:
    """Convert a run_stress_tests result into a pandas DataFrame (optional
    convenience for report tables). Imported lazily so pandas stays optional."""
    import pandas as pd

    return pd.DataFrame(result["rows"])
