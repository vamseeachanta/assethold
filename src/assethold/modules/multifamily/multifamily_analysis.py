import math
import os
import numpy as np
import yaml
from yaml.loader import SafeLoader
import numpy_financial as npf
import plotly.graph_objects as go

from assethold.modules.multifamily.operating_metrics import going_in_cap_rate


class MultiFamily:

    def __init__(self) -> None:
        pass

    def get_config_data(self, config_filename=None):
        if config_filename is None:
            config_filename = 'multifamily_2.yaml'
        if not os.path.exists(config_filename):
            config_filename = os.path.join(os.path.dirname(__file__),
                                           config_filename)

        with open(config_filename) as f:
            config = yaml.load(f, Loader=SafeLoader)

        return config

    @staticmethod
    def _check_inputs(value, path="project", *, scalar=False):
        """Validate project records, numeric lists and finite real scalars in place.

        Convert NumPy integers and floats before arithmetic and JSON output.
        Nullable fields in a record are resolved by the model, never by
        coercing a missing list element or a required number to zero.
        """
        if not scalar and isinstance(value, dict):
            if value.get("stale"):
                raise ValueError(f"stale input at {path}")
            for key, item in value.items():
                if item is None or (key == "stale" and item is False):
                    continue
                if key in ("Name", "Date", "Type", "name") and isinstance(item, str):
                    continue
                value[key] = MultiFamily._check_inputs(item, f"{path}.{key}")
        elif not scalar and isinstance(value, list):
            for index, item in enumerate(value):
                value[index] = MultiFamily._check_inputs(item, f"{path}[{index}]")
        else:
            # timedelta64 is an np.integer but its dtype kind is 'm'.
            if isinstance(value, np.generic) and value.dtype.kind in "iuf":
                value = float(value) if value.dtype.kind == "f" else int(value)
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError(f"{path} must be a finite real number")
        return value

    def add_missing_inputs(self, config, *, noi_growth_change=0, base_price=None):
        """Build raw projects for positive integer holds and a finite NOI shock.

        A single stress case may reuse its positive unstressed purchase price.
        Null price in the raw record means the entry cap values operating NOI.
        """
        noi_growth_change = self._check_inputs(noi_growth_change, "NOI growth percent", scalar=True)
        if base_price is not None:
            base_price = self._check_inputs(base_price, "base_price", scalar=True)
            if len(config['projects']) != 1 or base_price <= 0:
                raise ValueError("base_price requires one project and a positive price")
        for project in config['projects']:
            self._check_inputs(project)
            years = project['hold_years']
            if type(years) is not int or years < 1:
                raise ValueError("hold_years must be a positive integer")
            # A previous run's lists would bypass calculation or get appended
            # to. Only NOI may be supplied as an explicit input schedule.
            derived = ('GPR', 'other_income', 'expenses', 'renovation_costs')
            if (any(project[key] for key in derived)
                    or project['property_management_fee']['amount']
                    or any(project['cash_flow'].values())):
                raise ValueError("stale project or derived fields supplied, use raw inputs")
            loan = project['finance']['loan']
            for field in ('Amount', 'Amortization', 'r', 'loan_fee_percent'):
                if loan.get(field) is None:
                    raise ValueError(f"missing loan {field}")
            if loan['Amount'] <= 0 or loan['Amortization'] <= 0:
                raise ValueError("loan Amount and Amortization must be positive")
            if (loan.get('annual_loan_payment') is not None
                    and loan['annual_loan_payment'] != self._annual_payment(loan)):
                raise ValueError("stale annual_loan_payment disagrees with loan terms")
            if project['entry']['closing_cost']['amount'] is None:
                raise ValueError("missing entry closing_cost amount")
            if project['exit']['Cap_Rate'] is None or project['exit']['Cap_Rate'] <= 0:
                raise ValueError("exit Cap_Rate must be positive")

        config = self.add_average_rent_per_unit(config)
        config = self.add_GPR(config)
        config = self.add_other_income(config)
        config = self.add_expenses(config)
        config = self.add_vacancy(config)
        config = self.add_property_management(config)
        config = self.add_NOI(config)
        # Setting a derived price earlier would make add_NOI treat price and
        # cap as fixed inputs, suppressing the operating expense shock.
        if base_price is not None:
            entry = config['projects'][0]['entry']
            if entry.get('Purchase_Price') not in (None, base_price):
                raise ValueError("base_price disagrees with Purchase_Price")
            entry['Purchase_Price'] = base_price
        config = self.add_Purchase_Price(config)
        if noi_growth_change:
            for project in config['projects']:
                self._stress_implied_growth(project['NOI']['amount'], noi_growth_change)
        config = self.add_acquisition_and_disposition_fees(config)
        config = self.add_asset_management(config)
        config = self.add_renovation_costs(config)

        return config

    def get_metrics(self, config):
        config = self.add_annual_loan_payment(config)
        config = self.add_interest_and_principle_pmts(config)
        config = self.add_cash_flows(config)
        config = self.add_cash_flow_metrics(config)
        config = self.add_partnership_waterfall_structure(config)
        config = self.add_irr(config)
        config = self.add_equity_multiple(config)
        config = self.add_loan_metrics(config)

        return config

    def add_other_income(self, config):
        for proj_num in range(0, len(config['projects'])):
            project = config['projects'][proj_num]
            if len(project['other_income']) == 0:
                other_income_dict = project['entry']['other_income_per_month']
                other_income_per_month = sum(other_income_dict.values())
                other_income_per_year = other_income_per_month * project[
                    'entry']['total_units'] * 12
                project['other_income'].append(round(other_income_per_year, 0))
                for years in range(0, project['hold_years']):
                    other_income_per_year = other_income_per_year * (
                        1 + project['rent_growth_rate'] / 100)
                    project['other_income'].append(
                        round(other_income_per_year, 0))

        return config

    # Per-unit-per-year expense categories summed by add_expenses(), in the
    # historical evaluation order. Each name maps to the field(s) inside its
    # `expenses_breakdown[category]` dict that contribute to per-unit opex.
    EXPENSE_CATEGORIES = (
        ('personnel', ('per_unit_per_year',)),
        ('general_and_administration', ('per_unit_per_year',)),
        ('marketing', ('per_unit_per_year',)),
        ('turnover', ('per_unit_per_year',)),
        ('repair_and_maintenance', ('per_unit_per_year',)),
        ('contract_servies', ('per_unit_per_year',)),
        ('utilities',
         ('per_unit_per_year', 'reimbursments_per_unit_per_year')),
        ('property_taxes', ('per_unit_per_year',)),
        ('insurance', ('per_unit_per_year',)),
        ('capital_expense_reserve', ('per_unit_per_year',)),
    )

    def _category_base_per_unit(self, category_dict, fields):
        """Sum the per-unit-per-year contribution of a single expense category."""
        return sum(category_dict[field] for field in fields)

    def _category_growth_rate(self, category_dict, project):
        """Per-category annual expense growth rate (percent).

        Falls back to the project-level blended ``expense_growth_rate`` when a
        category does not declare its own ``growth_rate`` (backward compatible).
        """
        rate = category_dict.get('growth_rate')
        if rate is None:
            return project['expense_growth_rate']
        return rate

    def _has_per_category_growth(self, expense_dict):
        """True if any expense category declares its own ``growth_rate``."""
        return any(
            isinstance(expense_dict.get(category), dict)
            and expense_dict[category].get('growth_rate') is not None
            for category, _ in self.EXPENSE_CATEGORIES
        )

    def add_expenses(self, config):
        for proj_num in range(0, len(config['projects'])):
            project = config['projects'][proj_num]
            expense_dict = project['entry']['expenses_breakdown']
            total_units = project['entry']['total_units']

            if not self._has_per_category_growth(expense_dict):
                # Backward-compatible path: single blended growth rate applied to
                # the summed expense total (identical to the historical model).
                expenses_per_unit_per_year = sum(
                    self._category_base_per_unit(expense_dict[category], fields)
                    for category, fields in self.EXPENSE_CATEGORIES
                )
                expenses_per_year = -1 * expenses_per_unit_per_year * total_units
                project['expenses'].append(round(expenses_per_year, 0))
                for years in range(0, project['hold_years']):
                    expenses_per_year = expenses_per_year * (
                        1 + project['expense_growth_rate'] / 100)
                    project['expenses'].append(round(expenses_per_year, 0))
                continue

            # Per-category growth path (issue #36 item b): each category carries
            # its own annual growth rate (or the blended fallback), so categories
            # such as property taxes / insurance can outpace the blended rate.
            base_amounts = []  # signed year-0 dollars per category
            growth_factors = []
            for category, fields in self.EXPENSE_CATEGORIES:
                category_dict = expense_dict[category]
                base = -1 * self._category_base_per_unit(
                    category_dict, fields) * total_units
                base_amounts.append(base)
                rate = self._category_growth_rate(category_dict, project)
                growth_factors.append(1 + rate / 100)

            for year in range(0, project['hold_years'] + 1):
                year_total = sum(
                    base * factor ** year
                    for base, factor in zip(base_amounts, growth_factors)
                )
                project['expenses'].append(round(year_total, 0))

        return config

    def add_vacancy(self, config):
        for proj_num in range(0, len(config['projects'])):
            project = config['projects'][proj_num]
            GPR = project['GPR']
            other_income = project['other_income']
            vacancy_percent = project['vacancy']['percent']
            project['vacancy']['amount'] = [
                -(gpr_item + other_income_item) * vacancy_percent / 100
                for gpr_item, other_income_item in zip(GPR, other_income)
            ]

        return config

    def add_property_management(self, config):
        for proj_num in range(0, len(config['projects'])):
            project = config['projects'][proj_num]
            GPR = project['GPR']
            other_income = project['other_income']
            vacancy = project['vacancy']['amount']
            expenses = project['expenses']
            percent_of_EGR = project['property_management_fee'][
                'percent_of_EGR']
            for years in range(0, project['hold_years'] + 1):
                property_management = -1 * (
                    GPR[years] + other_income[years] +
                    vacancy[years]) * percent_of_EGR / 100
                project['property_management_fee']['amount'].append(
                    round(property_management, 0))

        return config

    def add_acquisition_and_disposition_fees(self, config):
        for proj_num in range(0, len(config['projects'])):
            project = config['projects'][proj_num]
            Purchase_Price = project['entry']['Purchase_Price']
            NOI = project['NOI']['amount']
            sale_proceeds = NOI[-1] / project['exit']['Cap_Rate'] * 100

            if project['entry']['acquisition_fee']['amount'] is None:
                entry_acquisition_costs = Purchase_Price * project['entry'][
                    'acquisition_fee']['percentage'] / 100
                project['entry']['acquisition_fee'][
                    'amount'] = entry_acquisition_costs
            if project['exit']['disposition_fee']['amount'] is None:
                exit_disposition_fee = sale_proceeds * project['exit'][
                    'disposition_fee']['percentage'] / 100
                project['exit']['disposition_fee'][
                    'amount'] = exit_disposition_fee

        return config

    def add_asset_management(self, config):
        for proj_num in range(0, len(config['projects'])):
            project = config['projects'][proj_num]
            cash_flow = project['cash_flow']
            Purchase_Price = project['entry']['Purchase_Price']
            entry_closing_costs = project['entry']['closing_cost']['amount']
            entry_acquisition_costs = project['entry']['acquisition_fee'][
                'amount']

            if len(cash_flow['leveraged_cash_flow']) == 0:
                unleveraged_cash_flow_item = -Purchase_Price - entry_closing_costs - entry_acquisition_costs

            else:
                unleveraged_cash_flow_item = cash_flow['leveraged_cash_flow'][0]

            loan_amount = project['finance']['loan']['Amount']
            loan_origination_fee = loan_amount * project['finance']['loan'][
                'loan_fee_percent'] / 100
            leveraged_cash_flow_item = unleveraged_cash_flow_item + loan_amount - loan_origination_fee
            asset_management_fee_percent = project['asset_management_fee'][
                'percent']
            asset_management_fee_amount = -leveraged_cash_flow_item * asset_management_fee_percent / 100
            project['asset_management_fee']['amount'] = [
                asset_management_fee_amount
            ] * project['hold_years']

        return config

    def add_NOI(self, config):
        for project in config['projects']:
            entry = project['entry']
            cap = entry.get('Cap_Rate')
            price = entry.get('Purchase_Price')
            noi = project['NOI']
            amounts = noi['amount']
            years = project['hold_years']
            if cap is not None and (not math.isfinite(cap) or cap <= 0):
                raise ValueError("entry Cap_Rate must be positive")
            if len(amounts) not in (0, 1, years + 1) or any(
                    v is None or not math.isfinite(v) for v in amounts):
                raise ValueError("stale or incomplete NOI schedule for hold_years")
            if len(amounts) == years + 1 and amounts:
                continue
            if amounts:
                initial = amounts[0]
            elif price is not None and cap is not None:
                initial = price * cap / 100
            else:
                # Without a price, the cap can value the operating NOI but
                # cannot establish that NOI itself.
                operating = [
                    round(sum(items), 0) for items in zip(
                        project['GPR'], project['other_income'],
                        project['vacancy']['amount'], project['expenses'],
                        project['property_management_fee']['amount'])
                ]
                if cap is None or noi.get('growth_rate') is None:
                    amounts.extend(operating)
                    continue
                initial = operating[0]

            rate = noi.get('growth_rate')
            if rate is None or not math.isfinite(rate):
                raise ValueError("NOI growth_rate required to project entry NOI")
            amounts[:] = [round(initial * (1 + rate / 100) ** year, 2)
                          for year in range(years + 1)]
        return config

    @staticmethod
    def _stress_implied_growth(amounts, change):
        """Scale each implied annual NOI growth rate, keeping entry NOI fixed."""
        stressed = [amounts[0]]
        for previous, current in zip(amounts, amounts[1:]):
            if previous <= 0:
                raise ValueError("NOI growth is undefined for nonpositive prior NOI")
            growth = current / previous - 1
            stressed.append(round(stressed[-1] * (1 + growth * (1 + change / 100)), 2))
        if stressed == amounts:
            raise ValueError("NOI growth shock leaves the schedule unchanged")
        amounts[:] = stressed

    def add_renovation_costs(self, config):
        for proj_num in range(0, len(config['projects'])):
            project = config['projects'][proj_num]

            renovation_costs_amount = project['entry']['renovation_costs'][
                'amount']

            cost_percentage_array = project['entry']['renovation_costs'][
                'yearly_percent']
            if renovation_costs_amount and not math.isclose(
                    sum(cost_percentage_array[:project['hold_years']]), 100):
                raise ValueError("renovation yearly_percent must total 100 during the hold")
            cost_percentage_array = cost_percentage_array + [0] * (
                project['hold_years'] - len(cost_percentage_array))

            fee_percentage_array = project['entry']['renovation_costs'][
                'construction_management_fee']['yearly_percent']
            fee_percentage_array = fee_percentage_array + [0] * (
                project['hold_years'] - len(fee_percentage_array))

            if len(project['renovation_costs']) == 0:
                project['renovation_costs'] = [
                    renovation_costs_amount * cost_percentage_array[years] *
                    (1 + fee_percentage_array[years] / 100) / 100
                    for years in range(project['hold_years'])
                ]

        return config

    def add_partnership_waterfall_structure(self, config):
        """Allocate finite purchase and annual cash over a positive integer hold.

        Partner percentages are finite, with GP ownership strictly between
        zero and 100. Tier amounts cover all years, sale cash only the last.
        """
        for project in config['projects']:
            equity = self._check_inputs(project['finance']['equity'], "equity")
            leveraged_cash_flow = self._check_inputs(
                project['cash_flow']['leveraged_cash_flow'], "leveraged_cash_flow")
            years = self._check_inputs(project['hold_years'], "hold_years")
            if type(years) is not int or years < 1:
                raise ValueError("hold_years must be a positive integer")
            if not isinstance(leveraged_cash_flow, list) or len(leveraged_cash_flow) != years + 1:
                raise ValueError("stale cash flow schedule for hold_years")
            gp = equity['general_partner']
            lp = equity['limited_partner']
            gp_pct = self._check_inputs(
                gp['equity_percent'], 'general_partner.equity_percent', scalar=True)
            if not 0 < gp_pct < 100 or lp.get('equity_percent') not in (None, 100 - gp_pct):
                raise ValueError("positive partner equity percentages must sum to 100")
            lp['equity_percent'] = 100 - gp_pct
            pref = self._check_inputs(
                equity['preferred_return_percent'], 'preferred_return_percent', scalar=True)
            default = [dict(equity_percent_of_lp=100, preferred_return_percent=pref)]
            classes = default
            if 'share_classes' in lp:
                classes = self._validated_share_classes(lp['share_classes'])

            # Split once at cent precision. The LP gets the rounding remainder.
            gp_cash = [round(cash * gp_pct / 100, 2) for cash in leveraged_cash_flow]
            lp_cash = [round(cash - share, 2)
                       for cash, share in zip(leveraged_cash_flow, gp_cash)]
            lp_classes = self._accrue_share_classes(classes, lp_cash)
            for partner, accounts in ((gp, self._accrue_share_classes(default, gp_cash)),
                                      (lp, lp_classes)):
                for key in ('contributions', 'preferred_interest',
                            'distributions', 'beginning_balance'):
                    partner['equity_contributions' if key == 'contributions' else key] = [
                        round(sum(items), 2) for items in zip(*(a[key] for a in accounts))
                    ]
                partner['cash_flow'] = [partner['equity_contributions'][0]]

            tiers = None
            if 'waterfall_tiers' in equity:
                tiers = self._validated_waterfall_tiers(equity['waterfall_tiers'], pref)
                totals = [dict(tier, lp_amount=0.0, gp_amount=0.0) for tier in tiers]
                equity['waterfall_tier_results'] = totals
            else:
                promote = self._check_inputs(
                    equity['promotion_over_preferred_return_percent'],
                    'promotion_over_preferred_return_percent', scalar=True)
            splits = []
            for year, cash in enumerate(leveraged_cash_flow[1:], 1):
                for partner in (gp, lp):
                    partner['cash_flow'].append(round(
                        partner['equity_contributions'][year]
                        + partner['distributions'][year - 1], 2))
                # Distribute surplus in the year it arises. A shortfall has
                # already been funded and cannot also be a negative sale split.
                residual = round(cash - gp['cash_flow'][-1] - lp['cash_flow'][-1], 2)
                lp_share = residual * lp['equity_percent'] / 100
                if tiers:
                    results = self._allocate_waterfall_tiers(tiers, lp['cash_flow'], lp_share)
                    for total, band in zip(totals, results):
                        total['lp_amount'] += band['lp_amount']
                        total['gp_amount'] += band['gp_amount']
                    split = sum(item['lp_amount'] for item in results)
                else:
                    split = lp_share * (1 - promote / 100)
                splits.append(round(split, 2))
                lp['cash_flow'][-1] = round(lp['cash_flow'][-1] + splits[-1], 2)
                gp['cash_flow'][-1] = round(cash - lp['cash_flow'][-1], 2)
            equity['sale_cash_for_final_split'] = residual
            if 'share_classes' in lp:
                equity['share_class_results'] = self._share_class_results(lp_classes, splits)

        return config

    @staticmethod
    def _validated_share_classes(classes):
        """Check a ``finance.equity.limited_partner.share_classes`` list.

        Each class is ``{name, equity_percent_of_lp, preferred_return_percent,
        priority}``. Names and priorities must be unique, each share must lie
        in (0, 100] and the shares must sum to 100. Returns the classes sorted
        by ``priority`` (1 is paid first). Raises ``ValueError`` otherwise.
        """
        if not isinstance(classes, list) or not classes:
            raise ValueError("share_classes must be a non-empty list")
        checked = []
        for index, item in enumerate(classes):
            if not isinstance(item, dict):
                raise ValueError(f"share_classes[{index}] must be a mapping")
            for key in ("equity_percent_of_lp", "preferred_return_percent",
                        "priority"):
                value = item.get(key)
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise ValueError(
                        f"share_classes[{index}].{key} must be a number")
            if not 0 < item["equity_percent_of_lp"] <= 100:
                raise ValueError(
                    f"share_classes[{index}].equity_percent_of_lp must lie "
                    "in (0, 100]")
            checked.append({
                "name": str(item.get("name", index)),
                "equity_percent_of_lp": float(item["equity_percent_of_lp"]),
                "preferred_return_percent": float(
                    item["preferred_return_percent"]),
                "priority": item["priority"],
            })
        if len({item["name"] for item in checked}) != len(checked):
            raise ValueError("share_classes names must be unique")
        if len({item["priority"] for item in checked}) != len(checked):
            raise ValueError("share_classes priorities must be unique")
        if abs(sum(item["equity_percent_of_lp"] for item in checked)
               - 100) > 1e-9:
            raise ValueError(
                "share_classes equity_percent_of_lp must sum to 100")
        return sorted(checked, key=lambda item: item["priority"])

    @staticmethod
    def _split_classes(amount, classes):
        """Use cumulative shares so the class amounts add up to the cent."""
        allocated = percent = 0
        for item in classes:
            percent += item['equity_percent_of_lp']
            total = round(amount * percent / 100, 2)
            yield round(total - allocated, 2)
            allocated = total

    def _accrue_share_classes(self, classes, cash_by_year):
        """Accrue preferred return on opening capital, then book year-end calls."""
        results = [dict(item, contributions=[share], preferred_interest=[],
                        distributions=[], beginning_balance=[-share])
                   for item, share in zip(classes, self._split_classes(cash_by_year[0], classes))]
        for cash in cash_by_year[1:]:
            available = max(cash, 0)
            calls = self._split_classes(min(cash, 0), classes)
            for item, call in zip(results, calls):
                balance = item['beginning_balance'][-1]
                interest = round(balance * item['preferred_return_percent'] / 100, 2)
                paid = round(min(available, balance + interest), 2)
                available = round(available - paid, 2)
                item['contributions'].append(call)
                item['preferred_interest'].append(interest)
                item['distributions'].append(paid)
                item['beginning_balance'].append(round(balance + interest - paid - call, 2))
        return results

    def _share_class_results(self, classes, splits):
        for item in classes:
            item['cash_flow'] = list(item['contributions'])
        for year, split in enumerate(splits, 1):
            for item, share in zip(classes, self._split_classes(split, classes)):
                item['cash_flow'][year] = round(
                    item['cash_flow'][year] + item['distributions'][year - 1] + share, 2)
        for item in classes:
            item['irr'] = self._irr(item['cash_flow'], 2)
            item['equity_multiple'] = self._multiple(item['cash_flow'], 2)
        return classes

    @staticmethod
    def _validated_waterfall_tiers(tiers, preferred_return_percent):
        """Check a ``finance.equity.waterfall_tiers`` schedule and return it.

        Each tier is ``{irr_hurdle_percent, gp_promote_percent}``. Hurdles must
        rise strictly and the first must equal ``preferred_return_percent``;
        promotes lie in [0, 100]. Raises ``ValueError`` otherwise.
        """
        if not isinstance(tiers, list) or not tiers:
            raise ValueError("waterfall_tiers must be a non-empty list")
        checked = []
        for index, tier in enumerate(tiers):
            if not isinstance(tier, dict):
                raise ValueError(f"waterfall_tiers[{index}] must be a mapping")
            values = []
            for key in ("irr_hurdle_percent", "gp_promote_percent"):
                value = tier.get(key)
                if isinstance(value, bool) or not isinstance(
                        value, (int, float)):
                    raise ValueError(
                        f"waterfall_tiers[{index}].{key} must be a number")
                values.append(float(value))
            hurdle, promote = values
            if not 0 <= promote <= 100:
                raise ValueError(
                    f"waterfall_tiers[{index}].gp_promote_percent must lie "
                    "in [0, 100]")
            if checked and hurdle <= checked[-1]["irr_hurdle_percent"]:
                raise ValueError(
                    "waterfall_tiers hurdles must increase strictly")
            checked.append({
                "irr_hurdle_percent": tier["irr_hurdle_percent"],
                "gp_promote_percent": tier["gp_promote_percent"],
            })
        if float(checked[0]["irr_hurdle_percent"]) != float(
                preferred_return_percent):
            raise ValueError(
                "the first waterfall_tiers hurdle must equal "
                "preferred_return_percent")
        return checked

    @staticmethod
    def _allocate_waterfall_tiers(tiers, lp_cash_flow, lp_residual):
        """Split the LP pro-rata share of the current surplus band by band.

        ``lp_cash_flow`` includes all calls and distributions before this split.
        ``lp_residual`` is the LP percentage of the surplus. In tier k the
        LP receives ``(100 - gp_promote_percent_k) %`` and the GP
        ``gp_promote_percent_k %`` of the residual consumed, until the LP IRR
        reaches the next hurdle; the top tier takes whatever is left.

        The amount the LP needs to reach hurdle h is solved in closed form:
        adding x at period n raises the NPV at rate h by ``x / (1 + h)^n``,
        so ``x = max(0, -NPV_h) (1 + h)^n``.

        Returns ``[{irr_hurdle_percent, gp_promote_percent, lp_amount,
        gp_amount}]``; the amounts sum to ``lp_residual``.
        """
        results = [dict(tier, lp_amount=0.0, gp_amount=0.0) for tier in tiers]
        if lp_residual <= 0:
            promote = results[0]["gp_promote_percent"] / 100
            results[0]["lp_amount"] = lp_residual * (1 - promote)
            results[0]["gp_amount"] = lp_residual * promote
            return results

        flows = [float(value) for value in lp_cash_flow]
        n = len(flows) - 1
        remaining = lp_residual
        for index, item in enumerate(results):
            if remaining <= 0:
                break
            promote = item["gp_promote_percent"] / 100
            is_top = index == len(results) - 1
            band_total = remaining
            if not is_top and promote < 1:
                rate = results[index + 1]["irr_hurdle_percent"] / 100
                npv = sum(value / (1 + rate) ** t
                          for t, value in enumerate(flows))
                lp_needed = max(0.0, -npv) * (1 + rate) ** n
                band_total = min(remaining, lp_needed / (1 - promote))
            lp_amount = band_total * (1 - promote)
            item["lp_amount"] = lp_amount
            item["gp_amount"] = band_total * promote
            flows[-1] += lp_amount
            remaining -= band_total
        return results

    def add_average_rent_per_unit(self, config):
        for proj_num in range(0, len(config['projects'])):
            project = config['projects'][proj_num]
            if project['entry']['average_rent_per_unit'] is None:
                unit_mix = project['unit_mix']
                total_units = sum([unit['number'] for unit in unit_mix])
                average_rent_per_unit = sum([
                    unit['number'] * unit['rent'] for unit in unit_mix
                ]) / total_units

                project['entry']['total_units'] = total_units
                project['entry'][
                    'average_rent_per_unit'] = average_rent_per_unit

        return config

    def add_GPR(self, config):
        for proj_num in range(0, len(config['projects'])):
            project = config['projects'][proj_num]
            if len(project['GPR']) == 0:
                GPR = project['entry']['total_units'] * project['entry'][
                    'average_rent_per_unit'] * 12
                project['GPR'].append(round(GPR, 0))
                for years in range(0, project['hold_years']):
                    GPR = GPR * (1 + project['rent_growth_rate'] / 100)
                    project['GPR'].append(round(GPR, 0))

        return config

    def add_Purchase_Price(self, config):
        for project in config['projects']:
            entry = project['entry']
            if entry.get('Purchase_Price') is None:
                cap = entry.get('Cap_Rate')
                amounts = project['NOI']['amount']
                if not cap or cap <= 0 or not math.isfinite(cap):
                    raise ValueError("positive entry Cap_Rate required to derive Purchase_Price")
                if not amounts or not amounts[0] or amounts[0] <= 0:
                    raise ValueError("positive entry NOI required to derive Purchase_Price")
                entry['Purchase_Price'] = amounts[0] * 100 / cap
            if not math.isfinite(entry['Purchase_Price']) or entry['Purchase_Price'] <= 0:
                raise ValueError("Purchase_Price must be positive")
        return config

    def add_Cap_Rate(self, config):
        """Fill a missing entry cap rate with year-0 NOI / purchase price (%).

        Run after ``add_missing_inputs`` so the NOI list exists. A cap rate
        the input gives is kept.
        """
        for project in config['projects']:
            if project['entry']['Cap_Rate'] is None and project['NOI']['amount']:
                project['entry']['Cap_Rate'] = going_in_cap_rate(
                    project['NOI']['amount'][0],
                    project['entry']['Purchase_Price'])

        return config

    @staticmethod
    def _annual_payment(loan):
        monthly = -npf.pmt(loan['r'] / 1200, loan['Amortization'] * 12, loan['Amount'])
        return round(monthly * 12, 2)

    def add_annual_loan_payment(self, config):
        for project in config['projects']:
            if 'finance' in project:
                loan = project['finance']['loan']
                if loan.get('annual_loan_payment') is None:
                    loan['annual_loan_payment'] = self._annual_payment(loan)
        return config

    def add_interest_and_principle_pmts(self, config):
        for proj_num in range(0, len(config['projects'])):
            project = config['projects'][proj_num]
            if 'finance' in project and 'cash_flow' in project:
                monthly_rate = project['finance']['loan']['r'] / 12 / 100
                terms = project['finance']['loan']['Amortization'] * 12
                loan_amount = project['finance']['loan']['Amount']
                n_per = np.arange(project['hold_years'] * 12) + 1
                monthly_ipmt = npf.ipmt(monthly_rate, n_per, terms, loan_amount)
                monthly_ppmt = npf.ppmt(monthly_rate, n_per, terms, loan_amount)

                for years in range(0, project['hold_years']):
                    start_index = 12 * (years)
                    end_index = start_index + 12
                    project['cash_flow']['interest_payment'].append(
                        round(monthly_ipmt[start_index:end_index].sum(), 2))
                    project['cash_flow']['principle_payment'].append(
                        round(monthly_ppmt[start_index:end_index].sum(), 2))

        return config

    def add_cash_flow_metrics(self, config):
        for proj_num in range(0, len(config['projects'])):
            project = config['projects'][proj_num]

            NOI = project['NOI']['amount']
            renovation_costs = project['renovation_costs']
            principle_payment = project['cash_flow']['principle_payment']
            interest_payment = project['cash_flow']['interest_payment']
            asset_management_fee_amount = project['asset_management_fee'][
                'amount']

            equity_capital_and_fees = -project['cash_flow'][
                'leveraged_cash_flow'][0]

            if equity_capital_and_fees <= 0:
                raise ValueError("purchase must require positive initial equity")
            if len(project['cash_flow']['free_cash_flow']) == 0:
                free_cash_flow = [
                    NOI[i] - renovation_costs[i] + principle_payment[i] +
                    interest_payment[i] - asset_management_fee_amount[i]
                    for i in range(project['hold_years'])
                ]
                project['cash_flow']['free_cash_flow'] = free_cash_flow

            if len(project['cash_flow']['cash_on_cash_return']) == 0:
                cash_on_cash_return = [
                    round(item / equity_capital_and_fees * 100, 2)
                    for item in free_cash_flow
                ]

                project['cash_flow'][
                    'cash_on_cash_return'] = cash_on_cash_return

        return config

    def add_cash_flows(self, config):
        for proj_num in range(0, len(config['projects'])):
            project = config['projects'][proj_num]
            cash_flow = project['cash_flow']

            Purchase_Price = project['entry']['Purchase_Price']
            entry_closing_costs = project['entry']['closing_cost']['amount']
            entry_acquisition_costs = project['entry']['acquisition_fee'][
                'amount']
            loan_amount = project['finance']['loan']['Amount']

            NOI = project['NOI']['amount']
            renovation_costs = project['renovation_costs']
            asset_management_fee_amount = project['asset_management_fee'][
                'amount']

            sale_proceeds = NOI[-1] / project['exit']['Cap_Rate'] * 100
            sale_closing_cost = sale_proceeds * project['exit'][
                'closing_cost_percentage'] / 100

            exit_disposition_fee = project['exit']['disposition_fee']['amount']

            principle_payment = project['cash_flow']['principle_payment']
            interest_payment = project['cash_flow']['interest_payment']
            loan_payoff = sum(project['cash_flow']['principle_payment']
                             ) + project['finance']['loan']['Amount']

            if len(cash_flow['unleveraged_cash_flow']) == 0:
                unleveraged_cash_flow = []
                unleveraged_cash_flow_item = -Purchase_Price - entry_closing_costs - entry_acquisition_costs
                unleveraged_cash_flow.append(unleveraged_cash_flow_item)
                for years in range(0, project['hold_years']):
                    unleveraged_cash_flow_item = NOI[years] - renovation_costs[
                        years] - asset_management_fee_amount[years]
                    unleveraged_cash_flow.append(
                        round(unleveraged_cash_flow_item, 1))

                unleveraged_cash_flow[-1] = unleveraged_cash_flow[
                    -1] + sale_proceeds - sale_closing_cost - exit_disposition_fee
                cash_flow['unleveraged_cash_flow'] = unleveraged_cash_flow

            if len(cash_flow['leveraged_cash_flow']) == 0:
                leveraged_cash_flow = []
                loan_origination_fee = loan_amount * project['finance']['loan'][
                    'loan_fee_percent'] / 100
                leveraged_cash_flow_item = unleveraged_cash_flow[
                    0] + loan_amount - loan_origination_fee
                leveraged_cash_flow.append(round(leveraged_cash_flow_item, 1))

                annual_cash = [
                    unleveraged_cash_flow[i + 1] + principle_payment[i] +
                    interest_payment[i] for i in range(project['hold_years'])
                ]
                leveraged_cash_flow = leveraged_cash_flow + annual_cash
                leveraged_cash_flow[-1] = leveraged_cash_flow[-1] - loan_payoff
                cash_flow['leveraged_cash_flow'] = [round(value, 2) for value in leveraged_cash_flow]

        return config

    @staticmethod
    def _irr(flows, digits):
        rate = npf.irr(flows)
        if not math.isfinite(rate):
            return "not available: no finite IRR for these cash flows"
        return round(rate * 100, digits)

    @staticmethod
    def _multiple(flows, digits):
        contributions = -sum(value for value in flows if value < 0)
        if not contributions:
            return "not available: no equity contributions"
        return round(sum(value for value in flows if value > 0) / contributions, digits)

    def add_irr(self, config):
        for project in config['projects']:
            cash = project['cash_flow']
            cash['irr'] = self._irr(cash['leveraged_cash_flow'], 4)
            for key in ('general_partner', 'limited_partner'):
                partner = project['finance']['equity'][key]
                partner['irr'] = self._irr(partner['cash_flow'], 2)
        return config

    def add_equity_multiple(self, config):
        for project in config['projects']:
            cash = project['cash_flow']
            cash['equity_multiple'] = self._multiple(cash['leveraged_cash_flow'], 4)
            for key in ('general_partner', 'limited_partner'):
                partner = project['finance']['equity'][key]
                partner['equity_multiple'] = self._multiple(partner['cash_flow'], 2)
        return config

    def add_loan_metrics(self, config):
        for proj_num in range(0, len(config['projects'])):
            project = config['projects'][proj_num]

            loan_amount = project['finance']['loan']['Amount']
            Purchase_Price = project['entry']['Purchase_Price']
            ltv = loan_amount / Purchase_Price * 100
            project['finance']['loan']['ltv'] = round(ltv, 2)

            renovation_costs = sum(project['renovation_costs'])
            # Acquisition and improvement cost excludes financing and sale costs.
            closing = project['entry'].get('closing_cost', {}).get('amount')
            fee = project['entry'].get('acquisition_fee', {}).get('amount')
            if closing is None or fee is None:
                ltc = "not available: missing entry closing cost or acquisition fee"
            else:
                cost = Purchase_Price + closing + fee + renovation_costs
                ltc = round(100 * loan_amount / cost, 2)
            project['finance']['loan']['ltc'] = ltc

            NOI_amount = project['NOI']['amount']
            dscr = NOI_amount[0] / project['finance']['loan'][
                'annual_loan_payment']
            project['finance']['loan']['dscr'] = round(dscr, 2)

            debt_ratio = NOI_amount[0] / loan_amount * 100
            project['finance']['loan']['debt_ratio'] = round(debt_ratio, 2)

        return config


class MultiFamilyCharts:

    def __init__(self) -> None:
        self.hold_years = []
        self.Name = []
        self.irr = []
        self.equity_multiple = []
        self.cash_flow_return = []
        self.free_cash_flow = []
        self.principle_payment = []
        self.interest_payment = []
        self.unleveraged_cash_flow = []
        self.leveraged_cash_flow = []

    def get_common_chart_data(self, outputs=None):
        for output in outputs:
            proj = output['projects'][0]
            self.hold_years.append(proj['hold_years'])
            self.Name.append(proj['Name'])
            self.irr.append(proj['cash_flow']['irr'])
            self.equity_multiple.append(proj['cash_flow']['equity_multiple'])
            self.cash_flow_return.append(
                proj['cash_flow']['cash_on_cash_return'])
            self.free_cash_flow.append([0] +
                                       proj['cash_flow']['free_cash_flow'])
            self.principle_payment.append(
                [0] + proj['cash_flow']['principle_payment'])
            self.interest_payment.append([0] +
                                         proj['cash_flow']['interest_payment'])
            self.unleveraged_cash_flow.append(
                proj['cash_flow']['unleveraged_cash_flow'])
            self.leveraged_cash_flow.append(
                proj['cash_flow']['leveraged_cash_flow'])

        self.plot_years = list(range(1, max(self.hold_years) + 1))
        # Cash-flow series run from year 0 (purchase) to the hold year.
        self.cash_flow_years = list(range(0, max(self.hold_years) + 1))

    def get_all_charts(self, output_folder):
        self.get_irr_chart(output_folder)
        self.get_equity_multiple_chart(output_folder)
        self.get_cash_flow_chart(output_folder)
        self.get_cash_flow_return_chart(output_folder)

    def get_irr_chart(self, output_folder):

        data = []
        layout = {
            'xaxis': {
                'title': 'Project'
            },
            'yaxis': {
                'range': [0, 20],
                'title': 'IRR (%)'
            },
            'title': 'Comparison of Project IRR'
        }
        data.append(go.Bar(name="IRR", x=self.Name, y=self.irr))
        self.fig_irr = go.Figure(data=data, layout=layout)
        self.fig_irr.write_html(
            os.path.join(output_folder, self.Name[0] + "irr.html"))

    def get_equity_multiple_chart(self, output_folder):

        data = []
        layout = {
            'xaxis': {
                'title': 'Project'
            },
            'yaxis': {
                'range': [0, 5],
                'title': 'Equity Multiple (#)'
            },
            'title': 'Comparison of Project Equity Multiple'
        }
        data.append(
            go.Bar(name="Equity Multiple", x=self.Name, y=self.equity_multiple))
        self.fig_equity_multiple = go.Figure(data=data, layout=layout)
        self.fig_equity_multiple.write_html(
            os.path.join(output_folder, self.Name[0] + "equity_multiple.html"))

    def get_cash_flow_return_chart(self, output_folder):

        data = []
        layout = {
            'xaxis': {
                'title': 'Project Year #'
            },
            'yaxis': {
                'title': 'Cash on Cash Return (%)'
            },
            'title': 'Comparison of Project Cash Flow Return (%)'
        }

        for proj_num in range(0, len(self.Name)):
            data.append(
                go.Bar(name=self.Name[proj_num],
                       x=self.plot_years,
                       y=self.cash_flow_return[proj_num]))

        self.fig_cash_flow_return = go.Figure(data=data, layout=layout)
        barmode = 'group'
        self.fig_cash_flow_return.update_layout(barmode=barmode)

        self.fig_cash_flow_return.write_html(
            os.path.join(output_folder, self.Name[0] + "cash_flow_return.html"))

    def get_cash_flow_chart(self, output_folder):

        for proj_num in range(0, len(self.Name)):
            data = []
            layout = {
                'xaxis': {
                    'title': 'Project Year #'
                },
                'yaxis': {
                    'title': 'Cash Flow (USD)'
                },
                'title': 'Project Cashflows (USD)'
            }

            data.append(
                go.Bar(name='unleveraged_cash_flow',
                       x=self.cash_flow_years,
                       y=self.unleveraged_cash_flow[proj_num]))
            data.append(
                go.Bar(name='principle_payment',
                       x=self.cash_flow_years,
                       y=self.principle_payment[proj_num]))
            data.append(
                go.Bar(name='interest_payment',
                       x=self.cash_flow_years,
                       y=self.interest_payment[proj_num]))
            data.append(
                go.Bar(name='leveraged_cash_flow',
                       x=self.cash_flow_years,
                       y=self.leveraged_cash_flow[proj_num]))

            self.fig_cash_flow = go.Figure(data=data, layout=layout)
            barmode = 'group'
            self.fig_cash_flow.update_layout(barmode=barmode)

            self.fig_cash_flow.write_html(
                os.path.join(output_folder,
                             self.Name[proj_num] + "cash_flow.html"))
