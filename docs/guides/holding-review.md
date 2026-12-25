# Daily holding review

Start with changes since the last review and dates that can affect control, cash flow or a sale. Keep private inputs and reports in their authorized record system. This module accepts explicit observations and never fetches prices or submits orders.

```python
from datetime import date
from assethold.portfolio.holding_review import Holding, compare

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
