"""SYNTHETIC frozen prices and year-end balances for the offline dashboard."""

from datetime import date, datetime, timedelta
import json
from pathlib import Path
import runpy
import sys

import numpy as np
import pytest
import yaml

from assethold import performance

SCRIPT = Path(__file__).parents[2] / "tools/portfolio-analyzer/analyze.py"
START, END = "2020-12-31", "2021-12-31"


def dashboard(
    tmp_path, monkeypatch, balances, prices, flows=(), as_of=END, *, others=()
):
    config = tmp_path / "config.yaml"
    account = {"id": "test", "year_end": balances, "external_flows": list(flows)}
    config.write_text(yaml.safe_dump({
        "portfolio": {"owner": "SYNTHETIC", "as_of": as_of},
        "accounts": [account, *others],
        "benchmark": {"primary": "SYN"},
        "options": {"output": str(tmp_path / "dash.html")},
    }), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), str(config)])
    monkeypatch.setattr(json, "load", lambda file: {"SYN": prices})
    return runpy.run_path(str(SCRIPT))


@pytest.mark.parametrize("identifier", ["test", "combined"])
def test_account_ids_cannot_overwrite_dashboard_entries(tmp_path, monkeypatch, identifier):
    other = {"id": identifier, "year_end": {START: 0, END: 0}}
    with pytest.raises(ValueError, match="account ID"):
        dashboard(tmp_path, monkeypatch, {START: 0, END: 0}, {START: 10, END: 10}, others=[other])
    assert not (tmp_path / "dash.html").exists()


def test_opening_balance_and_date_bounds(tmp_path, monkeypatch):
    # 100 / 10 = 10 units. End 10 × 15 = 150. Opening flows already in balance.
    prices = {START: 10, END: 15, "2022-01-31": 20}
    data = dashboard(tmp_path, monkeypatch, {START: 100, END: 120}, prices)
    for account in data["ACC"].values():
        assert account["clone_end"] == 150
        assert [v for _, v in account["daily"]["clone"]] == [100, 150]
        assert account["net_contributed"] == 100
        assert account["lifetime_xirr"] == 0.2  # 120 / 100 - 1 over 365 days


def test_prior_quote_and_in_period_flows_only(tmp_path, monkeypatch):
    # Jan 30 uses Dec 31 at 10, not Jan 31 at 20. (100 + 20) / 10 × 15 = 180.
    flows = [{"date": START, "amount": 100}, {"date": "2021-01-30", "amount": 20},
             {"date": "2022-01-01", "amount": 50}]
    data = dashboard(tmp_path, monkeypatch, {START: 100, END: 120},
                     {START: 10, "2021-01-31": 20, END: 15}, flows)
    for account in data["ACC"].values():
        assert account["clone_end"] == 180
        assert account["lifetime_xirr"] == 0  # -100 - 20 + 120 = 0


def test_benchmark_nets_same_day_flows(tmp_path, monkeypatch):
    # (100 - 50) / 10 × 15 = 75. Keep both events on the dashboard.
    flows = [{"date": "2021-01-15", "amount": cash} for cash in (100, -50)]
    data = dashboard(tmp_path, monkeypatch, {START: 0, END: 75},
                     {START: 10, END: 15}, flows)
    for account in data["ACC"].values():
        assert account["clone_end"] == 75
        assert account["daily"]["working_capital"][-1][1] == 50
        assert len(account["daily"]["events"]) == 2


def test_benchmark_exact_close_out_and_overdraft(tmp_path, monkeypatch):
    # All three trades use the December close. 4,696,354 + 1,912,209 = 6,608,563 cents.
    flows = [{"date": "2021-01-05", "amount": 46963.54},
             {"date": "2021-01-12", "amount": 19122.09},
             {"date": "2021-01-19", "amount": -66085.63}]
    prices = {START: 269.4147, END: 269.4147}
    data = dashboard(tmp_path, monkeypatch, {START: 0, END: 0}, prices, flows)
    for account in data["ACC"].values():
        assert account["clone_end"] == 0.0
        assert "clone_end" not in account["issues"]
        assert account["daily"]["working_capital"][-1][1] == 0.0

    # Even a one-cent overdraft is real, including at a high price where
    # that cent buys less than a billionth of a share.
    flows[-1]["amount"] = -66085.64
    for quote in (269.4147, 100_000_000):
        data = dashboard(tmp_path, monkeypatch, {START: 0, END: 0},
                         {START: quote, END: quote}, flows)
        for account in data["ACC"].values():
            assert account["clone_end"] is None
            assert "withdrawal exceeds" in account["issues"]["clone_end"]


def test_combined_benchmark_exact_close_out_and_overdraft(tmp_path, monkeypatch):
    # Both members sell at the opening quote. 154,434 + 6,395,546 = 6,549,980 cents.
    day = "2021-01-19"
    prices = {START: 269.4147, END: 269.4147}
    other = {"id": "other", "year_end": {START: 63955.46, END: 0},
             "external_flows": [{"date": day, "amount": -63955.46}]}
    flows = [{"date": day, "amount": -1544.34}]
    data = dashboard(tmp_path, monkeypatch, {START: 1544.34, END: 0},
                     prices, flows, others=[other])
    accounts = data["ACC"]
    assert accounts["test"]["clone_end"] == accounts["other"]["clone_end"] == 0.0
    combined = accounts["combined"]
    assert combined["clone_end"] == 0.0
    assert "clone_end" not in combined["issues"]
    assert [v for _, v in combined["daily"]["working_capital"]] == [65499.80, 0.0]

    flows[0]["amount"] = -1544.35
    combined = dashboard(tmp_path, monkeypatch, {START: 1544.34, END: 0},
                         prices, flows, others=[other])["ACC"]["combined"]
    assert combined["clone_end"] is None
    assert "withdrawal exceeds" in combined["issues"]["clone_end"]


def test_combined_opening_preserves_a_cent_beyond_float_precision(tmp_path, monkeypatch):
    # At 10**15, adjacent floats are 0.125 apart. Their sum would lose the cent.
    day = "2021-01-19"
    other = {"id": "other", "year_end": {START: 0.01, END: 0},
             "external_flows": [{"date": day, "amount": -0.01}]}
    large = 10**15
    data = dashboard(tmp_path, monkeypatch, {START: large, END: 0},
                     {START: 10, END: 10}, [{"date": day, "amount": -large}],
                     others=[other])
    combined = data["ACC"]["combined"]
    assert combined["clone_end"] == 0.0
    assert combined["net_contributed"] == combined["daily"]["events"][-1]["cum"] == 0.0


def test_combined_account_validates_member_inputs(tmp_path, monkeypatch):
    data = dashboard(tmp_path, monkeypatch, {START: 0, END: 0}, {START: 10, END: 15})
    build = data["build_account"]
    day = date(2021, 1, 5)
    member = {"id": "a", "year_end": {START: np.int32(10), END: np.int32(30)},
              "external_flows": [{"date": day, "amount": np.int32(10)}]}
    other = {"id": "b", "year_end": {START: 0, END: 0}}
    group = {"id": "combined", "members": [member, other]}
    assert build(group)["clone_end"] == 30  # (10 + 10) / 10 × 15
    for bad in (True, np.bool_(False), np.ma.masked, np.nan, np.inf, None,
                timedelta(days=1), np.timedelta64(1, "ns"), datetime(2021, 1, 5),
                np.datetime64("2021-01-05"), 1j, np.complex128(1), "bad"):
        for changes in ({"year_end": {START: bad, END: 30}},
                        {"year_end": {START: 10, END: bad}},
                        {"external_flows": [{"date": day, "amount": bad}]},
                        {"external_flows": [{"date": bad, "amount": 10}]},
                        {"external_flows": bad}, {"year_end": bad}):
            invalid = {**group, "members": [other, {**member, **changes}]}
            result = build(invalid)
            assert result["clone_end"] is result["end_value"] is None
            assert "not available" in result["issues"]["end_value"]
        assert build({**group, "members": bad})["end_value"] is None
        assert "2021 cash" in build({**member, "cash": {END: bad}})["issues"]
        with pytest.raises(ValueError, match="not available"):
            build(bad)


def test_benchmark_validates_dates_capital_flows_and_quotes(tmp_path, monkeypatch):
    data = dashboard(tmp_path, monkeypatch, {START: 0, END: 0}, {START: 10, END: 15})
    curve = data["benchmark_curve"]
    start, end = date.fromisoformat(START), date.fromisoformat(END)
    day = date(2021, 1, 5)
    # (10 + 20) / 10 × 15 = 45, even with NumPy integers.
    prices = data["PX"]
    prices[start] = np.int32(10)
    assert curve(start, end, np.int32(10), [(day, np.int32(20))])[0][-1][1] == 45
    for bad in (True, np.bool_(False), np.ma.masked, np.nan, np.inf, None,
                timedelta(days=1), np.timedelta64(1, "ns"), datetime(2021, 1, 5),
                np.datetime64("2021-01-05"), 1j, np.complex128(1), "bad"):
        for args in ((bad, end, 10, []), (start, bad, 10, []),
                     (start, end, bad, []), (start, end, 10, bad),
                     (start, end, 10, [(bad, 10)]), (start, end, 10, [(day, bad)])):
            with pytest.raises(ValueError, match="not available"):
                curve(*args)
        prices[start] = bad
        with pytest.raises(ValueError, match="benchmark price"):
            curve(start, end, 10, [])
        prices[start] = 10
    for invalid in ("", "bad", [(start, 10)], [(day,)], [(day, 10, 20)]):
        with pytest.raises(ValueError, match="not available"):
            curve(start, end, 10, invalid)


def test_quoted_as_of_timestamp_uses_its_calendar_date(tmp_path, monkeypatch):
    data = dashboard(tmp_path, monkeypatch, {START: 100, END: 120},
                     {START: 10, END: 15}, as_of="2021-12-31 00:00:00")
    assert data["DATA"]["meta"]["as_of"] == END
    assert data["ACC"]["test"]["clone_end"] == 150
    for bad in ("00:00:00", "2021-12-31 junk", "2021-12-31X12:00", 20211231):
        with pytest.raises(ValueError):
            dashboard(tmp_path, monkeypatch, {START: 100, END: 120},
                      {START: 10, END: 15}, as_of=bad)


def test_benchmark_nets_transfers_only_when_combined(tmp_path, monkeypatch):
    # The outgoing transfer exceeds the first benchmark's 20. Combined, the
    # transfer cancels and the original 20 / 10 = 2 units are worth 30.
    day = "2021-01-15"
    other = {"id": "other", "year_end": {START: 0, END: 30},
             "external_flows": [{"date": day, "amount": 50}]}
    data = dashboard(tmp_path, monkeypatch, {START: 20, END: 0}, {START: 10, END: 15},
                     [{"date": day, "amount": -50}], others=[other])
    assert "withdrawal exceeds" in data["ACC"]["test"]["issues"]["clone_end"]
    assert data["ACC"]["combined"]["clone_end"] == 30


@pytest.mark.parametrize("prices, reason", [
    ({END: 15}, "prior"), ({START: 10}, "stale"), ({START: 0, END: 15}, "invalid"),
])
def test_unavailable_benchmark(tmp_path, monkeypatch, prices, reason):
    # 100 / unknown or 10 × unknown has no dollar value.
    data = dashboard(tmp_path, monkeypatch, {START: 100, END: 120}, prices)
    for account in data["ACC"].values():
        assert account["clone_end"] is None
        assert account["daily"]["clone"] == []
        assert "not available" in account["issues"]["clone_end"]
        assert reason in account["issues"]["clone_end"]
        assert account["lifetime_xirr"] == 0.2  # independent 120 / 100 - 1


def test_empty_account_returns_are_unavailable(tmp_path, monkeypatch, capsys):
    # 0 / 0 is undefined. Every rate solves 0 = 0, so no unique XIRR exists.
    data = dashboard(tmp_path, monkeypatch, {START: 0, END: 0}, {START: 10, END: 15})
    for account in data["ACC"].values():
        assert account["lifetime_xirr"] is None
        assert account["years"][0]["xirr"] is account["years"][0]["twr"] is None
        assert account["risk"]["max_drawdown"] is None
        assert "not available" in account["issues"]["lifetime_xirr"]
    assert "not available" in capsys.readouterr().out


def test_shared_returns(tmp_path, monkeypatch):
    # 100 -> 120 -> 90. 1.2 × 0.75 - 1 = -10%. Annual XIRR 90 / 120 - 1 = -25%.
    before = "2019-12-31"
    data = dashboard(tmp_path, monkeypatch, {before: 100, START: 120, END: 90},
                     {before: 10, START: 12, END: 9})
    assert data["xirr"] is performance.xirr
    assert data["time_weighted_return"] is performance.time_weighted_return
    assert data["ACC"]["combined"]["lifetime_twr"] == -0.1
    assert data["ACC"]["test"]["years"][-1]["xirr"] == -0.25
    same_day = date.fromisoformat(START)
    with pytest.raises(ValueError, match="not available"):
        performance.xirr([(same_day, -100), (same_day, 100)])


@pytest.mark.parametrize("balances", [{}, {START: 100}, {START: 100, END: None}])
def test_missing_or_stale_valuation(tmp_path, monkeypatch, balances):
    # No ending value at the requested date, so neither end / 100 nor a spread exists.
    data = dashboard(tmp_path, monkeypatch, balances, {START: 10, END: 15})
    for account in data["ACC"].values():
        assert account["end_value"] is None and account["lifetime_xirr"] is None
        assert "not available" in account["issues"]["end_value"]


def test_future_month_end_is_never_used(tmp_path, monkeypatch):
    # 100 on Jan 30 / 10 (Dec 31) × 15 = 150. Using Jan 31 at 20 would give 75.
    data = dashboard(tmp_path, monkeypatch, {START: 0, END: 120},
                     {START: 10, "2021-01-31": 20, END: 15},
                     [{"date": "2021-01-30", "amount": 100}])
    assert data["ACC"]["combined"]["clone_end"] == 150


def test_missing_values_stay_unavailable_in_cards_and_charts(tmp_path, monkeypatch):
    import shutil
    import subprocess

    if not shutil.which("node"):
        pytest.skip("Node required for the render-layer check")
    # SYNTHETIC 0/0 is undefined. A missing benchmark cannot give a $0 spread.
    data = dashboard(tmp_path, monkeypatch, {START: 0, END: 0}, {})
    script = """
    const cardsNode = {}, issuesNode = {}, chartsShown = {};
    const window = {__DATA__: DATA, addEventListener() {}};
    const document = {getElementById: id => id === 'cards' ? cardsNode : issuesNode,
                      addEventListener() {}};
    """.replace("DATA,", json.dumps(data["DATA"]) + ",")
    script += SCRIPT.with_name("app.js").read_text(encoding="utf-8") + """
    for (const id of ['returns', 'drawdown']) {
      charts[id] = {setOption: options => chartsShown[id] = options.series[0].data};
    }
    cards(); returns(); drawdown();
    console.log(JSON.stringify([cardsNode.innerHTML, issuesNode.textContent, chartsShown]));
    """
    rendered = subprocess.run(
        ["node"], input=script, encoding="utf-8", check=True, capture_output=True
    )
    cards, issues, charts = json.loads(rendered.stdout)
    assert "not available" in cards and "prior benchmark" in issues
    assert "+$0" not in cards and "0.0%" not in cards
    assert charts == {"returns": [None], "drawdown": [None]}


def test_prior_month_end_before_weekend(tmp_path, monkeypatch):
    # SYNTHETIC Sunday Dec 31 follows Friday Dec 29. On Jan 30 that Friday is
    # still the latest monthly close. 100 / 10 × 15 = 150, not 100 / 20 × 15.
    data = dashboard(tmp_path, monkeypatch, {"2023-12-31": 0, "2024-12-31": 120},
                     {"2023-12-29": 10, "2024-01-31": 20, "2024-12-31": 15},
                     [{"date": "2024-01-30", "amount": 100}], as_of="2024-12-31")
    assert data["ACC"]["test"]["clone_end"] == 150
