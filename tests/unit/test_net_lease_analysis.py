# SYNTHETIC test fixtures.
# ABOUTME: Unit tests for net lease analysis: expiration timeline and tenant credit summary.
# ABOUTME: Synthetic tenants and rents only.

from datetime import date

import pytest

from assethold.modules.net_lease import (
    ExpenseEstimates,
    LeaseInput,
    cap_rate_sensitivity,
    compare_nnn_vs_modified_gross,
    lease_expiration_timeline,
    tenant_credit_summary,
)


def _leases() -> list[LeaseInput]:
    return [
        LeaseInput("Tenant A", date(2020, 1, 1), 10, 600_000.0, "investment_grade"),
        LeaseInput("Tenant B", date(2022, 7, 1), 5, 300_000.0, "non_investment_grade"),
        LeaseInput("Tenant C", date(2023, 1, 1), 15, 100_000.0),
    ]


class TestLeaseExpirationTimeline:
    def test_events_sorted_and_rolled_up_by_year(self) -> None:
        tl = lease_expiration_timeline(_leases())
        assert [e.expiration_date for e in tl.events] == [
            date(2027, 7, 1),
            date(2030, 1, 1),
            date(2038, 1, 1),
        ]
        assert [y.year for y in tl.yearly_summary] == [2027, 2030, 2038]
        assert tl.total_annual_rent == pytest.approx(1_000_000.0)

    def test_leap_day_start_expires_on_28_february(self) -> None:
        lease = LeaseInput("Tenant L", date(2024, 2, 29), 5, 1.0)
        tl = lease_expiration_timeline([lease])
        assert tl.events[0].expiration_date == date(2029, 2, 28)

    def test_leap_day_start_keeps_29_february_in_a_leap_year(self) -> None:
        lease = LeaseInput("Tenant L", date(2024, 2, 29), 4, 1.0)
        tl = lease_expiration_timeline([lease])
        assert tl.events[0].expiration_date == date(2028, 2, 29)


class TestTenantCreditSummary:
    def test_rent_share_by_credit_profile(self) -> None:
        s = tenant_credit_summary(_leases(), as_of=date(2025, 1, 1))
        shares = {p.credit_profile: p.rent_share for p in s.by_profile}
        assert shares == pytest.approx(
            {"investment_grade": 0.6, "non_investment_grade": 0.3, "not stated": 0.1}
        )
        assert [p.credit_profile for p in s.by_profile] == [
            "investment_grade",
            "non_investment_grade",
            "not stated",
        ]
        assert s.total_annual_rent == pytest.approx(1_000_000.0)
        assert s.largest_tenant == "Tenant A"
        assert s.largest_tenant_share == pytest.approx(0.6)

    def test_rent_weighted_remaining_term(self) -> None:
        as_of = date(2025, 1, 1)
        s = tenant_credit_summary(_leases(), as_of=as_of)
        rem_a = (date(2030, 1, 1) - as_of).days / 365.25
        rem_b = (date(2027, 7, 1) - as_of).days / 365.25
        rem_c = (date(2038, 1, 1) - as_of).days / 365.25
        expected = (600_000 * rem_a + 300_000 * rem_b + 100_000 * rem_c) / 1_000_000
        assert s.walt_years == pytest.approx(expected)
        by = {p.credit_profile: p for p in s.by_profile}
        assert by["investment_grade"].walt_years == pytest.approx(rem_a)
        assert by["not stated"].tenants == ["Tenant C"]

    def test_expired_leases_are_listed_not_counted(self) -> None:
        s = tenant_credit_summary(_leases(), as_of=date(2028, 1, 1))
        assert s.expired_tenants == ["Tenant B"]
        assert s.total_annual_rent == pytest.approx(700_000.0)
        shares = {p.credit_profile: p.rent_share for p in s.by_profile}
        assert "non_investment_grade" not in shares
        assert shares["investment_grade"] == pytest.approx(600_000 / 700_000)

    def test_no_rent_in_place_raises(self) -> None:
        with pytest.raises(ValueError, match="no rent in place"):
            tenant_credit_summary(_leases(), as_of=date(2040, 1, 1))

    def test_negative_rent_raises(self) -> None:
        bad = [LeaseInput("Tenant X", date(2024, 1, 1), 5, -1.0, "investment_grade")]
        with pytest.raises(ValueError, match="annual_rent"):
            tenant_credit_summary(bad, as_of=date(2025, 1, 1))


class TestCapRateSensitivity:
    def test_implied_value_is_noi_over_cap_rate(self) -> None:
        rows = cap_rate_sensitivity(100_000.0, low=5.0, high=6.0, step=0.5)
        assert [r.cap_rate_pct for r in rows] == [5.0, 5.5, 6.0]
        assert [r.implied_value for r in rows] == pytest.approx(
            [2_000_000.0, 1_818_181.82, 1_666_666.67]
        )

    @pytest.mark.parametrize(
        "kwargs, match",
        [
            ({"noi": -1.0}, "noi"),
            ({"noi": 1.0, "low": 6.0, "high": 5.0}, "low"),
            ({"noi": 1.0, "step": 0.0}, "step"),
        ],
    )
    def test_invalid_inputs_raise(self, kwargs: dict, match: str) -> None:
        with pytest.raises(ValueError, match=match):
            cap_rate_sensitivity(**kwargs)


class TestNNNvsModifiedGross:
    def test_landlord_absorbs_share_under_modified_gross(self) -> None:
        exp = ExpenseEstimates(cam=10_000.0, insurance=5_000.0, taxes=15_000.0)
        c = compare_nnn_vs_modified_gross(200_000.0, exp, modified_gross_landlord_share_pct=40.0)
        assert c.nnn.net_effective_rent_to_landlord == pytest.approx(200_000.0)
        assert c.nnn.gross_occupancy_cost_to_tenant == pytest.approx(230_000.0)
        assert c.modified_gross.landlord_expense_share == pytest.approx(12_000.0)
        assert c.modified_gross.tenant_expense_share == pytest.approx(18_000.0)
        assert c.modified_gross.net_effective_rent_to_landlord == pytest.approx(188_000.0)
        assert c.landlord_advantage_nnn == pytest.approx(12_000.0)

    @pytest.mark.parametrize("rent, pct", [(-1.0, 50.0), (1.0, 101.0), (1.0, -1.0)])
    def test_invalid_inputs_raise(self, rent: float, pct: float) -> None:
        with pytest.raises(ValueError):
            compare_nnn_vs_modified_gross(rent, ExpenseEstimates(), pct)


def test_future_lease_is_outside_rent_in_place():
    as_of = date(2026, 1, 1)
    current = LeaseInput("SYNTHETIC-1", as_of, 1, 100)
    future = LeaseInput("SYNTHETIC-2", date(2030, 1, 1), 2, 900)
    result = tenant_credit_summary([current, future], as_of)
    # Only 100 is in place. Its share is 100/100 and 365 days remain.
    assert result.total_annual_rent == 100
    assert result.largest_tenant_share == 1
    assert result.walt_years == pytest.approx(365 / 365.25)
    assert result.expired_tenants == []
    with pytest.raises(ValueError, match="not available.*no rent in place"):
        tenant_credit_summary([future], as_of)
