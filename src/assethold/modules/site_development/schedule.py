"""Dated schedule, forecast and recovery search for a small building project.

Time is counted in week lines: line n is the end of week n, and a task runs from one line to another.
Links between tasks are FS (finish to start), SS and FF, with a lag in weeks.

A model is a dict:
    anchor: {"line": 1, "week_ending": "2030-01-06"}            ties one line to a Sunday
    tasks: [{"id", "name", "start", "finish", "links": [[before, kind, lag], ...], "not_before"?}]
    milestones: [[name, line, task id, "start" or "finish"]]    used by check_baseline

Python standard library only.
"""
import datetime as dt
import itertools
import math

EPS = 1e-6


def week_ending(model, line):
    """Sunday that ends the week of this line."""
    a = model["anchor"]
    return dt.date.fromisoformat(a["week_ending"]) + dt.timedelta(days=math.floor(7 * (line - a["line"]) + 0.5))


def start_day(model, line):
    """First working day after this line (Monday for a whole line)."""
    d = week_ending(model, line) + dt.timedelta(days=1)
    return d + dt.timedelta(days=7 - d.weekday()) if d.weekday() > 4 else d


def finish_day(model, line):
    """Last working day (Friday) up to this line."""
    d = week_ending(model, line)
    return d - dt.timedelta(days=max(0, d.weekday() - 4))


def ready_line(model, day):
    """Line after which work can start when something is ready on this day (ISO date)."""
    a = model["anchor"]
    return a["line"] + math.ceil((dt.date.fromisoformat(day) - dt.date.fromisoformat(a["week_ending"])).days / 7)


def durations(model):
    return {t["id"]: t["finish"] - t["start"] for t in model["tasks"]}


def forecast(model, now=None, status=None, change=None):
    """Earliest dates, latest dates and float of every task.

    now: line of the data date; unfinished work cannot lie before it.
    status: {id: {"start": line, "finish": line, "left": weeks}}, all optional.
    change: {"weeks": {id: new duration}, "drop": [[pred, task]], "lag": {"pred>task": lag}, "slip": {id: weeks late},
             "from": {id: line before which it cannot start}, "until": {id: line before which it cannot finish}}.
    """
    status, change = status or {}, change or {}
    dur = {**durations(model), **change.get("weeks", {})}
    drop = {tuple(x) for x in change.get("drop", [])}
    lag_of = change.get("lag", {})
    slip, hold, until = change.get("slip", {}), change.get("from", {}), change.get("until", {})
    tasks = {t["id"]: t for t in model["tasks"]}
    known = set(tasks)
    used = set(dur) | set(status) | set(slip) | set(hold) | set(until) | {x for p in drop for x in p} | {x for k in lag_of for x in k.split(">")}
    if used - known:
        raise ValueError(f"unknown task: {sorted(used - known)}")
    links = {i: [(p, kind, lag_of.get(f"{p}>{i}", lag)) for p, kind, lag, *_ in t["links"] if (p, i) not in drop]
             for i, t in tasks.items()}
    early, done, order = {}, {}, []
    left_to_do = list(tasks)
    while left_to_do:
        ready = [i for i in left_to_do if all(p in early for p, *_ in links[i])]
        if not ready:
            raise ValueError(f"links run in a circle: {left_to_do}")
        for i in ready:
            t, s = tasks[i], status.get(i, {})
            lo = t["start"] if not t["links"] else t.get("not_before", 0)
            for p, kind, lag in links[i]:
                ps, pf = early[p]
                lo = max(lo, {"FS": pf + lag, "SS": ps + lag, "FF": pf + lag - dur[i]}[kind])
            if s.get("finish") is not None:
                early[i] = (s.get("start", s["finish"] - dur[i]), s["finish"]); done[i] = True
            elif s.get("start") is not None:
                left = s.get("left", max(0, dur[i] - ((now or s["start"]) - s["start"])))
                end = max(now or s["start"], s["start"]) + left + slip.get(i, 0)
                for p, kind, lag in links[i]:
                    if kind == "FF":
                        end = max(end, early[p][1] + lag)
                early[i] = (s["start"], max(end, until.get(i, 0)))
            else:
                lo = max(lo, now or 0, hold.get(i, 0), until.get(i, 0) - dur[i]) + slip.get(i, 0)
                early[i] = (lo, lo + dur[i])
            order.append(i)
        left_to_do = [i for i in left_to_do if i not in early]
    end = max(f for _, f in early.values())
    late = {i: [None, end] for i in tasks}
    for i in reversed(order):
        late[i][0] = late[i][1] - (early[i][1] - early[i][0])
        for p, kind, lag in links[i]:
            ps, pf = early[p]
            limit = {"FS": late[i][0] - lag, "SS": late[i][0] - lag + (pf - ps), "FF": late[i][1] - lag}[kind]
            late[p][1] = min(late[p][1], limit)
    rows = {i: {"start": early[i][0], "finish": early[i][1], "float": round(late[i][1] - early[i][1], 3), "done": i in done}
            for i in tasks}
    return {"finish": end, "tasks": rows, "critical": [i for i in order if rows[i]["float"] < EPS and i not in done]}


def merge_changes(changes):
    """Join changes; the shorter duration, the smaller lag and the later hold date win."""
    out = {"weeks": {}, "drop": [], "lag": {}, "slip": {}, "from": {}, "until": {}}
    for c in changes:
        for key in ("from", "until"):
            for k, v in c.get(key, {}).items():
                out[key][k] = max(v, out[key].get(k, v))
        for key in ("weeks", "lag"):
            for k, v in c.get(key, {}).items():
                out[key][k] = min(v, out[key].get(k, v))
        for k, v in c.get("slip", {}).items():
            out["slip"][k] = out["slip"].get(k, 0) + v
        out["drop"] += [x for x in c.get("drop", []) if x not in out["drop"]]
    return out


def slip_table(model, now=None, status=None, weeks=(1, 2, 3, 4), base=None):
    """Weeks the project end moves when one task runs late by 1, 2, 3 or 4 weeks."""
    change = base or {}
    base = forecast(model, now, status, change)
    out = []
    for t in model["tasks"]:
        if base["tasks"][t["id"]]["done"]:
            continue
        moved = [round(forecast(model, now, status, merge_changes([change, {"slip": {t["id"]: w}}]))["finish"] - base["finish"], 2) for w in weeks]
        out.append((t["id"], base["tasks"][t["id"]]["float"], moved))
    return out


def assume(model, rows):
    """One change that holds every row of an assumption table: {"tasks": [...], "weeks": n} or
    {"ready": ISO date, "holds": {task: weeks after}, "holds_finish": {task: weeks after}}. That is: durations, and dates before which work cannot start or finish."""
    out = []
    for a in rows:
        if "weeks" in a:
            out.append({"weeks": {t: a["weeks"] for t in a["tasks"]}})
        elif "ready" in a:
            line = ready_line(model, a["ready"])
            out.append({"from": {t: line + w for t, w in a.get("holds", {}).items()}, "until": {t: line + w for t, w in a.get("holds_finish", {}).items()}})
    return merge_changes(out)


def recovery(model, options, slip=None, now=None, status=None, most=4, base=None):
    """Every set of up to `most` options that helps, on top of the changes in `base`; for each number of weeks won, the sets with the least effort first."""
    late = merge_changes([base or {}, {"slip": slip or {}}])
    plan = forecast(model, now, status)["finish"]
    start = forecast(model, now, status, late)["finish"]
    found = []
    for n in range(1, most + 1):
        for group in itertools.combinations(options, n):
            end = forecast(model, now, status, merge_changes([late] + [o["change"] for o in group]))["finish"]
            won = round(start - end, 2)
            if won > EPS:
                found.append({"ids": [o["id"] for o in group], "won": won, "finish": end, "effort": sum(o["effort"] for o in group)})
    found.sort(key=lambda f: (-f["won"], f["effort"], len(f["ids"])))
    lean = [f for f in found if not any(set(g["ids"]) < set(f["ids"]) and g["won"] >= f["won"] for g in found)]
    return {"plan": plan, "late": start, "sets": lean}


def check_baseline(model):
    """Differences between the model and the bars and milestones it was built from (empty when they agree)."""
    rows, bad = forecast(model)["tasks"], []
    for t in model["tasks"]:
        r = rows[t["id"]]
        if abs(r["start"] - t["start"]) > EPS or abs(r["finish"] - t["finish"]) > EPS:
            bad.append((t["id"], t["start"], t["finish"], r["start"], r["finish"]))
    for name, line, task, edge in model["milestones"]:
        if abs(rows[task][edge] - line) > EPS:
            bad.append((name, line, rows[task][edge]))
    return bad
