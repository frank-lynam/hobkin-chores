#!/usr/bin/env python3
"""project.py [--dry-run]: the approved epics ($HOBKIN_WORK/weaver/epics.json) and their stories (stories.jsonl) as a
Microsoft Project plan, in Project's own XML (MSPDI: File, Open in Project, pick the .xml), at
$HOBKIN_WORK/weaver/<plan_name>.xml. Epics are summary tasks with their stories under them, teams are resources.

$CHORE_SCHEDULE says where the dates come from:
- jira (the default): the stories' own dates from the export. A story with a start and a due date spans them; one
  with a start only starts no earlier than it; one with a due date only must finish by it (Project flags it if it
  can't). The rest are scheduled as with points. The plan starts at $CHORE_START, else the earliest start date.
- points: dates ignored; a story takes its points / $CHORE_POINTS_PER_DAY days ($CHORE_UNPOINTED_DAYS without points),
  a team's stories in an epic come one after another, and an epic starts when the epics it depends on are done.
- none: the structure only (every story a day, estimated, no links).
Also keeps the epics as approved-epics.json, so the next run keeps their ids.

  --dry-run  what it would write (epics, stories, teams, where the plan ends); nothing written"""
import json
import os
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

WORK = os.path.join(os.environ.get("HOBKIN_WORK", "."), "weaver")
NS = "http://schemas.microsoft.com/project"


def setting(name, default):
    return os.environ.get(f"CHORE_{name}") or default


def next_monday():
    d = date.today() + timedelta(days=1)
    while d.weekday() != 0:
        d += timedelta(days=1)
    return d


def add_workdays(d, n):
    """The date n working days (Monday to Friday) after d (fractions round up)."""
    n = int(-(-n // 1))
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def workdays(a, b):
    """Working days (Monday to Friday) from date a to date b, counting both: at least one."""
    n, d = 0, a
    while d <= b:
        n += d.weekday() < 5
        d += timedelta(days=1)
    return max(1, n)


def offset(start, d):
    """Working days from the plan's start to date d (0 on the start, negative before it)."""
    return workdays(start, d) - 1 if d >= start else -(workdays(d, start) - 1)


def when(s):
    """A story's own (start, due) dates, as dates (None where it has none)."""
    pick = lambda k: datetime.strptime(s[k], "%Y-%m-%d").date() if s.get(k) else None
    return pick("start"), pick("due")


def resolved(s):
    """When the story was done (Jira's Resolved), as a date, or None."""
    return datetime.strptime(s["resolved"], "%Y-%m-%d").date() if s.get("resolved") else None


def back_workdays(d, n):
    """The working day n - 1 working days before d (n rounded up): where an n-day task finishing on d starts."""
    n = int(-(-n // 1))
    while n > 1:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def began(s, days, dated):
    """When a story starts in the plan, if its own dates say: its start, else (done) its length back from when it was
    resolved; None when it has neither (it's scheduled)."""
    if not dated:
        return None
    a, _ = when(s)
    r = resolved(s)
    return a or (back_workdays(r, days) if r else None)


def plan(epics, stories, per_day, unpointed, start, dated):
    """(days per story, the predecessor of each undated story within its epic and team, and each epic's (start,
    finish) in working days from the plan's start): the schedule Project will work out from this file. With `dated`,
    a story's own dates win: start and due fix it; a start alone fixes when it begins."""
    days, fixed = {}, {}
    for k, s in stories.items():
        a, d = when(s) if dated else (None, None)
        days[k] = workdays(a, d) if a and d and d >= a else (s["points"] / per_day if s["points"] else unpointed)
        b = began(s, days[k], dated)
        if b:
            fixed[k] = offset(start, b)
    prev, span = {}, {}
    order, done = [], set()
    by_id = {e["id"]: e for e in epics}

    def visit(i):
        if i in done:
            return
        done.add(i)
        for d in by_id[i].get("depends_on") or []:
            if d in by_id:
                visit(d)
        order.append(i)
    for e in epics:
        visit(e["id"])
    for i in order:
        e = by_id[i]
        begin = max([span[d][1] for d in e.get("depends_on") or [] if d in span] or [0])
        lanes, ends = {}, []
        for k in e.get("stories") or []:
            if k in fixed:                              # its own dates: no lane, no waiting on the epic before
                ends.append(fixed[k] + days.get(k, unpointed))
                continue
            team = (stories.get(k) or {}).get("team") or ""
            if team in lanes:
                prev[k] = lanes[team][0]
            lanes[team] = (k, lanes.get(team, (None, 0))[1] + days.get(k, unpointed))
        ends += [begin + t for _, t in lanes.values()]
        starts = [fixed[k] for k in e.get("stories") or [] if k in fixed] + ([begin] if lanes else [])
        span[i] = (min(starts or [begin]), max(ends or [begin]))
    return days, prev, span


def sub(parent, tag, text=None):
    el = ET.SubElement(parent, tag)
    if text is not None:
        el.text = str(text)
    return el


def main(argv):
    try:
        stories = {s["key"]: s for s in (json.loads(ln) for ln in open(os.path.join(WORK, "stories.jsonl"), encoding="utf-8") if ln.strip())}
        approved = json.load(open(os.path.join(WORK, "epics.json"), encoding="utf-8"))
    except (OSError, ValueError) as e:
        sys.exit(f"project: {e} (fetch the stories, write epics.json and run check.py first)")
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from check import resolve                       # the same stories the draft showed: named, and taken by rules
    members, problems = resolve(approved, stories)
    if problems:
        sys.exit("project: run check.py and settle these first:\n" + "\n".join(problems[:20]))
    epics = [{**e, "stories": members.get(e["id"]) or []} for e in approved.get("epics") or []]
    name = setting("PLAN_NAME", "Project plan")
    mode = setting("SCHEDULE", "jira").lower()
    scheduled, dated = mode != "none", mode == "jira"
    per_day, unpointed = float(setting("POINTS_PER_DAY", "1")), float(setting("UNPOINTED_DAYS", "3"))
    own = sorted(d for s in stories.values()
                 for d in [began(s, (s["points"] / per_day if s.get("points") else unpointed), dated)] if d) if dated else []
    start = (datetime.strptime(setting("START", ""), "%Y-%m-%d").date() if setting("START", "")
             else own[0] if own else next_monday())
    if start.weekday() >= 5:                            # a plan starts on a working day
        start = add_workdays(start, 1)
    days, prev, span = plan(epics, stories, per_day, unpointed, start, dated)
    teams = sorted({(stories.get(k) or {}).get("team") for e in epics for k in e.get("stories") or []} - {None, ""})
    n_stories = sum(len(e.get("stories") or []) for e in epics)
    last = max([f for _, f in span.values()] or [0])
    dues = [when(stories[k])[1] for e in epics for k in e.get("stories") or [] if k in stories and when(stories[k])[1]] if dated else []
    end = max([add_workdays(start, last)] + dues) if scheduled else None
    summary = (f"{len(epics)} epics, {n_stories} stories, {len(teams)} teams as resources; starts {start}"
               + (f", ends about {end} ({workdays(start, end)} working days)" if end else ", structure only")
               + (f"; {sum(1 for k in stories if any(when(stories[k])))} stories with their own dates" if dated else ""))
    if "--dry-run" in argv:
        print("would write " + os.path.join(WORK, f"{name}.xml") + ": " + summary)
        for e in epics:
            s, f = span[e["id"]]
            print(f"- {e['id']} {e['name']}: {len(e.get('stories') or [])} stories"
                  + (f", working days {s:.0f}-{f:.0f}" if scheduled else ""))
        return

    ET.register_namespace("", NS)
    proj = ET.Element(f"{{{NS}}}Project")
    q = lambda tag: f"{{{NS}}}{tag}"
    for tag, val in (("SaveVersion", 14), ("Name", f"{name}.xml"), ("Title", name), ("Author", "weaver (hobkin)"),
                     ("CreationDate", datetime.now().strftime("%Y-%m-%dT%H:%M:%S")), ("ScheduleFromStart", 1),
                     ("StartDate", f"{start}T08:00:00"), ("CalendarUID", 1), ("DefaultStartTime", "08:00:00"),
                     ("DefaultFinishTime", "17:00:00"), ("MinutesPerDay", 480), ("MinutesPerWeek", 2400), ("DaysPerMonth", 20)):
        sub(proj, q(tag), val)
    cal = sub(sub(proj, q("Calendars")), q("Calendar"))
    for tag, val in (("UID", 1), ("Name", "Standard"), ("IsBaseCalendar", 1), ("BaseCalendarUID", -1)):
        sub(cal, q(tag), val)
    week = sub(cal, q("WeekDays"))
    for day in range(1, 8):                             # 1 Sunday ... 7 Saturday: Monday to Friday, 8-12 and 13-17
        wd = sub(week, q("WeekDay"))
        sub(wd, q("DayType"), day)
        sub(wd, q("DayWorking"), 1 if 2 <= day <= 6 else 0)
        if 2 <= day <= 6:
            times = sub(wd, q("WorkingTimes"))
            for a, b in (("08:00:00", "12:00:00"), ("13:00:00", "17:00:00")):
                t = sub(times, q("WorkingTime"))
                sub(t, q("FromTime"), a)
                sub(t, q("ToTime"), b)
    tasks = sub(proj, q("Tasks"))
    url = (os.environ.get("CHORE_JIRA_URL") or "").rstrip("/")

    def task(uid, title, outline, level, *, summary=False, dur_days=None, notes=None, link=None, preds=(),
             begins=None, due=None, done=None):
        t = sub(tasks, q("Task"))
        sub(t, q("UID"), uid)
        sub(t, q("ID"), uid)
        sub(t, q("Name"), title)
        sub(t, q("OutlineNumber"), outline)
        sub(t, q("OutlineLevel"), level)
        sub(t, q("Start"), f"{begins or start}T08:00:00")
        if dur_days is not None:
            hours = max(1, round(dur_days * 8))
            sub(t, q("Duration"), f"PT{hours}H0M0S")
            sub(t, q("DurationFormat"), 7)
            sub(t, q("Estimated"), 0 if scheduled else 1)
        sub(t, q("Summary"), 1 if summary else 0)
        if done:                                        # resolved in Jira: finished, on the day it was
            sub(t, q("PercentComplete"), 100)
            sub(t, q("ActualStart"), f"{begins}T08:00:00")
            sub(t, q("ActualFinish"), f"{done}T17:00:00")
        if begins or due:                               # Jira's own dates: start no earlier than, finish no later than
            sub(t, q("ConstraintType"), 4 if begins else 7)
            sub(t, q("ConstraintDate"), f"{begins}T08:00:00" if begins else f"{due}T17:00:00")
        if begins and due:
            sub(t, q("Deadline"), f"{due}T17:00:00")
        if link:
            sub(t, q("Hyperlink"), link[0])
            sub(t, q("HyperlinkAddress"), link[1])
        if notes:
            sub(t, q("Notes"), notes)
        for p in preds:
            pl = sub(t, q("PredecessorLink"))
            sub(pl, q("PredecessorUID"), p)
            sub(pl, q("Type"), 1)                       # finish to start
        sub(t, q("Manual"), 0)

    task(0, name, "0", 0, summary=True)
    uid, epic_uid, story_uid, assignments = 1, {}, {}, []
    for e in epics:                                     # uids first, so links can point forwards
        epic_uid[e["id"]] = uid
        uid += 1
        for k in e.get("stories") or []:
            story_uid[k] = uid
            uid += 1
    res_uid = {t: i for i, t in enumerate(teams, 1)}
    for n, e in enumerate(epics, 1):
        task(epic_uid[e["id"]], e["name"], str(n), 1, summary=True,
             notes=f"{e['id']}: {e.get('goal', '')}",
             preds=[epic_uid[d] for d in e.get("depends_on") or [] if d in epic_uid] if scheduled else ())
        for m, k in enumerate(e.get("stories") or [], 1):
            s = stories.get(k) or {"summary": "(not fetched)", "points": None, "team": ""}
            a, d = when(s) if dated else (None, None)
            r = resolved(s) if dated else None
            b = began(s, days.get(k, unpointed), dated) if dated else None
            unsure = k in (e.get("unsure") or [])
            task(story_uid[k], f"{k} {s['summary']}", f"{n}.{m}", 2, dur_days=days.get(k, unpointed) if scheduled else 1,
                 begins=b, due=d if not r else None, done=r if b else None,
                 notes=", ".join(x for x in [s.get("team") or "", s.get("assignee") or "",
                                             f"{s['points']:g} points" if s.get("points") is not None else "no points",
                                             "placed in this epic by a guess" if unsure else ""] if x),
                 link=(k, f"{url}/browse/{k}") if url else None,
                 preds=[story_uid[prev[k]]] if scheduled and k in prev else ())
            if s.get("team") in res_uid:
                assignments.append((story_uid[k], res_uid[s["team"]]))
    res = sub(proj, q("Resources"))
    for t, i in res_uid.items():
        r = sub(res, q("Resource"))
        sub(r, q("UID"), i)
        sub(r, q("ID"), i)
        sub(r, q("Name"), t)
        sub(r, q("Type"), 1)                            # work
    asg = sub(proj, q("Assignments"))
    for i, (t, r) in enumerate(assignments, 1):
        a = sub(asg, q("Assignment"))
        sub(a, q("UID"), i)
        sub(a, q("TaskUID"), t)
        sub(a, q("ResourceUID"), r)
        sub(a, q("Units"), 1)
    ET.indent(proj) if hasattr(ET, "indent") else None
    out = os.path.join(WORK, re.sub(r"[^\w .-]+", "-", name) + ".xml")
    ET.ElementTree(proj).write(out + ".new", encoding="UTF-8", xml_declaration=True)
    os.replace(out + ".new", out)
    shutil.copyfile(os.path.join(WORK, "epics.json"), os.path.join(WORK, "approved-epics.json"))
    print(f"wrote {out}: {summary}")


if __name__ == "__main__":
    main(sys.argv[1:])
