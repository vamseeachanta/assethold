"""A small development-finance model for a retail shell: cost, rent, income, yield on cost, loan interest and the cost of delay.

Python standard library only. All money in dollars, all rates as fractions. It shows numbers; it gives no advice.
"""


def appraise(x):
    """x: area_sf, anchor_sf, anchor_rent (per year), rent_sf, vacancy, owner_cost, land, hard_sf, soft, contingency, ti_sf,
    ltc, rate, build_months, lease_months, cap, site_cost_week."""
    shop_rent = (x["area_sf"] - x["anchor_sf"]) * x["rent_sf"] * (1 - x["vacancy"])
    income = (shop_rent + x["anchor_rent"]) * (1 - x["owner_cost"])
    hard = x["area_sf"] * x["hard_sf"]
    before = {"land": x["land"], "construction": hard, "design, permits, fees": hard * x["soft"], "contingency": hard * x["contingency"], "tenant allowance and leasing": x["area_sf"] * x["ti_sf"]}
    # The loan is drawn evenly while the work runs (half of it on average) and is fully drawn until the rent starts.
    years = (0.5 * x["build_months"] + x["lease_months"]) / 12
    total = sum(before.values()) / (1 - x["ltc"] * x["rate"] * years)
    loan = x["ltc"] * total
    cost = {**before, "loan interest": loan * x["rate"] * years}
    week = income / 52
    return {"shop_rent": shop_rent, "income": income, "cost": cost, "total": total, "loan": loan, "own_money": total - loan,
            "yield_on_cost": income / total, "value": income / x["cap"], "margin": income / x["cap"] - total,
            "income_week": week, "interest_week": loan * x["rate"] / 52, "delay_week": week + x["site_cost_week"]}


def sensitivity(base, low, high, key="yield_on_cost"):
    """One input at a time from its low to its high value; widest effect first."""
    out = [(k, appraise({**base, k: low[k]})[key], appraise({**base, k: high[k]})[key]) for k in base if low[k] != high[k]]
    return sorted(out, key=lambda r: -abs(r[2] - r[1]))
