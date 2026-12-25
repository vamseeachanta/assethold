# ABOUTME: Multifamily rent roll, going-in cap rate and expense ratios (issue #15).
# ABOUTME: Pure functions over the unit mix and the yearly lists MultiFamily computes.
"""Operating metrics of a multifamily project.

Definitions used here:

* Rent roll: the unit mix (``Type``, ``number``, ``sqft``, ``rent`` per unit
  per month) summed into units, floor area, monthly rent and annual gross
  potential rent (GPR = monthly rent x 12).
* Going-in cap rate: year-0 net operating income divided by the purchase
  price, in percent.
* Expense ratio: operating expenses (the ``expenses`` list plus the property
  management fee) divided by effective gross income (GPR plus other income
  plus the vacancy allowance), in percent, for each year of the hold.

The yearly lists follow the sign convention of ``MultiFamily``: income is
positive, vacancy and expenses are negative.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class RentRollRow:
    """One unit type of the rent roll."""

    unit_type: str
    units: int
    sqft: float
    rent: float
    monthly_rent: float
    rent_per_sqft: Optional[float]
    share_of_units: float
    share_of_rent: float


@dataclass
class RentRoll:
    """The rent roll totals and one row per unit type."""

    total_units: int
    total_sqft: float
    monthly_rent: float
    annual_gpr: float
    average_rent_per_unit: float
    rent_per_sqft_per_month: Optional[float]
    rows: list[RentRollRow] = field(default_factory=list)


def rent_roll(unit_mix: list[dict[str, Any]]) -> RentRoll:
    """Sum a unit mix into a rent roll.

    Args:
        unit_mix: Entries with ``Type``, ``number`` (units), ``rent`` (per
            unit per month) and optionally ``sqft`` (per unit).

    Returns:
        RentRoll with unit-weighted averages. Rent per square foot is None
        when the mix gives no floor area.

    Raises:
        ValueError: If the mix is empty, a unit count is negative, or the
            mix holds no units.
    """
    if not unit_mix:
        raise ValueError("unit_mix is empty")
    if any(unit["number"] < 0 for unit in unit_mix):
        raise ValueError("unit counts must not be negative")
    total_units = sum(unit["number"] for unit in unit_mix)
    if total_units == 0:
        raise ValueError("unit_mix holds no units")

    monthly = [unit["number"] * unit["rent"] for unit in unit_mix]
    total_monthly = sum(monthly)
    total_sqft = sum(unit["number"] * (unit.get("sqft") or 0) for unit in unit_mix)

    rows = []
    for unit, unit_monthly in zip(unit_mix, monthly):
        sqft = unit.get("sqft") or 0
        rows.append(RentRollRow(
            unit_type=str(unit.get("Type", "")),
            units=unit["number"],
            sqft=sqft,
            rent=unit["rent"],
            monthly_rent=unit_monthly,
            rent_per_sqft=unit["rent"] / sqft if sqft else None,
            share_of_units=unit["number"] / total_units,
            share_of_rent=unit_monthly / total_monthly if total_monthly else 0.0,
        ))

    return RentRoll(
        total_units=total_units,
        total_sqft=total_sqft,
        monthly_rent=total_monthly,
        annual_gpr=total_monthly * 12,
        average_rent_per_unit=total_monthly / total_units,
        rent_per_sqft_per_month=total_monthly / total_sqft if total_sqft else None,
        rows=rows,
    )


def going_in_cap_rate(noi_year_0: float, purchase_price: float) -> float:
    """Going-in cap rate in percent: year-0 NOI / purchase price x 100.

    Raises:
        ValueError: If the purchase price is not positive.
    """
    if purchase_price <= 0:
        raise ValueError(f"purchase_price must be positive, got {purchase_price}")
    return 100 * noi_year_0 / purchase_price


def expense_ratios(project: dict[str, Any]) -> list[float]:
    """Operating expenses over effective gross income, percent, per year.

    Args:
        project: A project after ``MultiFamily.add_missing_inputs``, with the
            ``GPR``, ``other_income``, ``vacancy.amount``, ``expenses`` and
            ``property_management_fee.amount`` lists.

    Raises:
        ValueError: If effective gross income is not positive in a year.
    """
    ratios = []
    for gpr, other, vacancy, expenses, management in zip(
        project["GPR"],
        project["other_income"],
        project["vacancy"]["amount"],
        project["expenses"],
        project["property_management_fee"]["amount"],
    ):
        egi = gpr + other + vacancy
        if egi <= 0:
            raise ValueError(f"effective gross income must be positive, got {egi}")
        ratios.append(100 * -(expenses + management) / egi)
    return ratios


def compare_expense_ratios(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Year-0 and mean expense ratio of each project, lowest year-0 first."""
    table = []
    for project in config["projects"]:
        ratios = expense_ratios(project)
        table.append({
            "name": project.get("Name"),
            "year_0_percent": ratios[0],
            "mean_percent": sum(ratios) / len(ratios),
        })
    table.sort(key=lambda row: row["year_0_percent"])
    return table


def operating_summary(project: dict[str, Any]) -> dict[str, Any]:
    """Rent roll, going-in cap rate and yearly expense ratios of one project."""
    return {
        "rent_roll": rent_roll(project["unit_mix"]),
        "going_in_cap_rate_percent": going_in_cap_rate(
            project["NOI"]["amount"][0], project["entry"]["Purchase_Price"]
        ),
        "expense_ratio_percent": expense_ratios(project),
    }
