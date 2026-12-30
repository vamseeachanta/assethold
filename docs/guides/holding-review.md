# Daily holding review

In the SYNTHETIC example, keeping leaves more money after ten years for two of four holdings in the base case and none in the bad case.

A calculation from your own inputs, not investment or tax advice.

## Keep or sell

From the repository root, the offline command is

```sh
python -m assethold examples/workflows/keep-or-sell/input.yml
```

The registered workflow is `keep-or-sell-offline`. Its `outputs` folder holds `report.html` and `summary.json`. The page opens offline. The JSON includes the inputs, annual cash, final proceeds and outstanding loan under `details`. The page rounds money to whole units and returns to one decimal place. The JSON keeps the full figures. A positive **keep minus sell** means keeping leaves more at the end, in today's money. Days to cash measure the wait for proceeds today and do not shift the annual flows.

The table orders complete holdings by base yearly return after inflation, costs and tax. A missing or stale input replaces both cases for that holding with dashes and a reason in the same row. The table then stays in file order. The same order applies if a base return is unavailable. PASS means all rates could be calculated, FLAG means a rate is unavailable and FAIL means inputs are missing or stale. These checks concern the calculation only.

### Inputs

The example's `portfolio.keep_or_sell` block is the complete input. The workflow API also expects that whole block when supplying parameters. The two paths use one valuation `date`, one currency and 1 to 100 whole `years` (default 10). Use finite numbers for amounts and rates. The Python API accepts Python and NumPy integers and floats. Years and day counts must be integers. Missing amounts leave a holding unranked. All rates are fractions, so 0.04 means 4%, except for projection fields marked `pct`.

- `inflation` and `other_use` each have a `rate`, `source`, `as_of` date and `max_age_days`. The other use earns a nominal yearly return after tax. Each holding has its own evidence covering both cases, including any projection. A future date or age above the limit leaves the evidence unusable.
- Each holding has a unique `name`, `kind` (stock, property, deposit or cash), `currency`, `days_to_cash`, today's `value`, original `tax_basis`, `selling_cost` fraction, `debt`, `loan_rate`, annual `loan_payment`, `depreciation_taken`, `yearly_depreciation` and tax rates for income, gain and recapture. Zero amounts and rates need explicit zeros. A deposit also needs `penalty_today`, a fraction of value deducted after today's sale tax.
- Each of `base` and `bad` gives first-year `income` and running `costs` in money, then `income_growth`, `cost_growth` and nominal `price_growth`. Costs include any fees. Interest and principal are separate. The example assumes the deposit rate is fixed in both cases and cash earns no interest in the bad case.
- A case can replace `price_growth` with a `projection` row from `assethold.modules.asset_value.projection.project`. The row identifies `asset_class`, `scenario` and `method`. Cash (`cash_tbill`) and bonds held to maturity (`bond_real_yield`) have zero nominal price growth. Inflation does not increase their principal. For other methods, `real_growth_pct_per_yr` and `price_vs_anchor_pct` are divided by 100. One plus nominal price growth equals `(1 + real growth) × (1 + gap)^(-1 / years) × (1 + inflation)`. Each case supplies its own income and costs. The calculation excludes the projection row's yield, fees, taxes and total return.

### Worked example by hand · SYNTHETIC deposit

1. The deposit is worth 50,000, equal to its basis. With zero debt, costs and penalty, today's proceeds and the final principal are each 50,000.
2. Each year pays 50,000 × 4.5% = 2,250. Income tax is 2,250 × 24% = 540, leaving 1,710 at year end. With unchanged principal, the yearly return is 1,710 / 50,000 = 3.42%. Both paths leave the same amount if the other use earns 3.42% a year after tax.
3. At 2.5% inflation the real return is 1.0342 / 1.025 − 1 = 0.8976%.
4. At 4% elsewhere, the ten payments accumulate to 1,710 × (1.04¹⁰ − 1) / 0.04 = 20,530.44. Including principal gives 70,530.44. Today's proceeds would grow to 50,000 × 1.04¹⁰ = 74,012.21. The difference divided by 1.025¹⁰ is **−2,719.95** in today's money. Rounding is only for display.

### Sale tax, debt and exceptions

Sale proceeds after costs less the basis adjusted for depreciation give the gain. Positive gains up to depreciation taken use the recapture rate. The rest uses the gain rate. Sale tax and outstanding debt reduce proceeds. Annual tax applies to positive income less running costs, interest and depreciation. There is no tax relief on losses. Negative cash still counts. Payments cover at least interest and stop at payoff. Total depreciation cannot exceed the original basis. Both limits allow for floating-point error of one part in 20 trillion of the amount (at least one billionth of a currency unit), so a one-cent shortfall is still refused for amounts below 100 billion. Proceeds today within that allowance of zero count as zero. Principal payments cannot be negative.

The yearly return discounts annual cash and the final sale back to today's proceeds. It is also the nominal break-even return elsewhere. Zero or negative proceeds today, or no later positive flow, leave the return undefined. The sign check starts with the negative of today's proceeds and combines the last year's cash with exit proceeds. One sign change gives a single return, found by bisection. More changes call for counting the distinct positive roots of the balance polynomial in `1 + return`. We remove trailing zeros to exclude a return of −100%. SymPy isolates the remaining roots in disjoint intervals using rational arithmetic. A repeated root counts once. With no positive root or several, the row explains why it shows only the money difference for that case.

In the SYNTHETIC building's bad case, years 8 and 9 are negative before a positive final payment. There is just one break-even rate, **1.6624%** a year, or **−0.8172%** after inflation. At 4% elsewhere, keeping leaves **$109,372 less** in today's dollars.

The calculation uses year-end cash flows and one rate per tax type. It excludes 1031 exchanges, step-ups in basis, state tax rules and refinancing.

## Level cash flows with Holding and compare

Start with changes since the last review and dates that can affect control, cash flow or a sale. Keep private inputs and reports in their authorized record system. This module accepts explicit observations and never fetches prices or submits orders.

```python
from datetime import date
from assethold.portfolio.holding_review import Holding, compare

# SYNTHETIC
day = date(2026, 1, 1)
rows = [
    Holding("Field", "land", "USD", day, "example survey", 90, 100, 0, 4, 109, 90),
    Holding("Unit", "building", "USD", day, "example lease", 30, 100, 10, 4, 109, 120),
    Holding("Basket", "equity", "USD", day, "example close", 3, 100, 2, 0, 109, 2),
]
print(compare(rows, today=day, years=2, rate=0.05))
```

Use consistent before-tax or after-tax inputs. Equity today is what could be released by selling now, net of debt and sale costs. Annual income less recurring costs gives annual cash carry. Include vacancy, reserves, interest and principal payments consistently with terminal debt. For equities, use dividends and fees with an ex-distribution exit price. Avoid counting dividends twice. Include one-time work in upfront capital. Use a dated exit assumption net of selling costs and remaining debt.

The model discounts level annual cash flows and exit proceeds, then subtracts current equity and upfront spending. Compare NPV per capital unit alongside days to cash, concentration, volatility and downside scenarios. It cannot value phased construction, irregular cash flows or unverified rights. Recompute downside cases for delayed sale, higher costs and lower exit proceeds. Use separate currency groups. An explicit zero is different from a missing value.

Review stale or incomplete evidence first. A development scenario requires verified control and approvals. Use the [land workflow](land-subdivision.md) and [daily equity workflow](../api/daily_strategy.md) for deeper work. No output is an execution instruction.

## Continual improvement

- Compare projected costs and time to cash with observed outcomes across future reviews.
- Extend the comparison to irregular payment dates when dated evidence is available.
