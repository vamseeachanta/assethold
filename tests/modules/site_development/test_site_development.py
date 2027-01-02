"""SYNTHETIC example project: dates, slips, recovery and finance, each checked against hand arithmetic."""

import copy
import datetime as dt
import json
from pathlib import Path

import pytest

from assethold.modules.site_development import appraise, assume, check_baseline, forecast, merge_changes, recovery, sensitivity, slip_table
from assethold.modules.site_development.schedule import finish_day, ready_line, start_day

CASE = json.loads((Path(__file__).resolve().parents[3] / "examples" / "site_development" / "example_plaza.json").read_text(encoding="utf-8"))
MODEL, OPTIONS, MONEY = CASE["model"], CASE["options"], CASE["finance"]


def end(change=None, now=None, status=None):
    return forecast(MODEL, now, status, change)["finish"]


def test_model_gives_back_its_own_bars():
    assert check_baseline(MODEL) == []
    assert forecast(MODEL)["critical"] == ["pad", "slab", "frame", "roof", "walls", "paving", "checks"]


def test_lines_are_weeks_from_monday_to_friday():
    assert start_day(MODEL, 1) == dt.date(2030, 1, 7)
    assert finish_day(MODEL, 2) == dt.date(2030, 1, 11)
    assert ready_line(MODEL, "2030-01-11") == 2
    assert finish_day(MODEL, 2.5) == dt.date(2030, 1, 17)


def test_room_is_the_delay_that_moves_nothing():
    for task, row in forecast(MODEL)["tasks"].items():
        assert end({"slip": {task: row["float"]}}) == 15
        assert end({"slip": {task: row["float"] + 1}}) == 16


def test_assumptions_move_the_end():
    # frame on site at line 6, so 6 to 9; roof 9 to 12; walls 12 to 15; paving 13 to 16; inspections 17.
    # Power on Friday 29 March is line 13, plus two weeks is 15, which does not hold the end.
    assert end(assume(MODEL, CASE["assumptions"])) == 17
    assert end({"until": {"checks": 20}}) == 20


def test_started_work_uses_the_weeks_left():
    status = {"pad": {"start": 0, "finish": 2}, "slab": {"start": 2, "finish": 4}, "frame": {"start": 5, "left": 3}}
    assert end(now=7, status=status) == 17


def test_slip_table_and_recovery_agree_with_the_forecast():
    table = {task: moved for task, _, moved in slip_table(MODEL, weeks=(1, 2))}
    assert table["glass"] == [0, 1]
    found = recovery(MODEL, OPTIONS, {"frame": 2})
    assert (found["plan"], found["late"]) == (15, 17)
    change = {o["id"]: o["change"] for o in OPTIONS}
    for s in found["sets"]:
        assert end(merge_changes([{"slip": {"frame": 2}}] + [change[i] for i in s["ids"]])) == pytest.approx(s["finish"])
    assert found["sets"][0]["won"] == pytest.approx(2.5)     # frame 7 to 9.5, roof 11.5, walls from 10.5, paving 11.5 to 13.5, end 14.5


def test_bad_models_are_refused():
    with pytest.raises(ValueError, match="unknown task"):
        end({"slip": {"nothing": 1}})
    loop = copy.deepcopy(MODEL)
    loop["tasks"][0]["links"] = [["checks", "FS", 0]]
    with pytest.raises(ValueError, match="circle"):
        forecast(loop)


def test_finance_by_hand():
    r = appraise(MONEY)
    assert r["income"] == pytest.approx((8000 * 30 * 0.9 + 100000) * 0.95)              # 300,200
    before = 500000 + 1500000 + 300000 + 75000 + 200000                                  # 2,575,000
    assert r["total"] == pytest.approx(before / (1 - 0.6 * 0.08 * 8 / 12))               # half of 8 months plus 4
    assert sum(r["cost"].values()) == pytest.approx(r["total"])
    assert r["delay_week"] == pytest.approx(300200 / 52 + 3000)


def test_sensitivity_puts_the_widest_effect_first():
    rows = sensitivity(MONEY, {**MONEY, "rent_sf": 20, "rate": 0.07}, {**MONEY, "rent_sf": 40, "rate": 0.09})
    assert [k for k, *_ in rows] == ["rent_sf", "rate"]
    assert rows[0][1] < rows[0][2] and rows[1][1] > rows[1][2]
