#!/usr/bin/env python3
"""stories.py EXPORT.csv [MORE.csv ...] | --brief: the stories in a Jira CSV export (Jira: a filter or search, then
Export, CSV (all fields); over 1,000 issues Jira exports in batches, so give them all), into
$HOBKIN_WORK/weaver/stories.jsonl, one story a line, with a census. Read-only but for that file.

  --brief  print the stories already read, a line each, for reading them all at once (and how big that is)
  --short  the same without the descriptions: a third the size, for a smaller context

Jira's CSV repeats a column for each value of a many-valued field (Labels, Component/s, Fix Version/s, issue links),
names custom fields "Custom field (Story Points)", and puts links in columns like "Outward issue link (Blocks)": all
handled. The team and points columns are found by name ($CHORE_TEAM_FIELD, $CHORE_POINTS_FIELD), and so are the
start and due dates ($CHORE_START_FIELD, $CHORE_DUE_FIELD: the first of each comma-separated list the export has),
in Jira's date format or the usual others. A file saved again
by Excel (Windows encoding, semicolons) reads too. Descriptions are trimmed to DESC_MAX characters, so a few hundred
stories fit in one context."""
import csv
import json
import os
import sys
from datetime import datetime

DESC_MAX = 1500
# How Jira writes dates in its CSV (its default first, then what admins and Excel tend to change it to)
DATE_FORMATS = ("%d/%b/%y %I:%M %p", "%d/%b/%y %H:%M", "%d/%b/%y", "%d/%b/%Y %I:%M %p", "%d/%b/%Y", "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%m/%d/%Y %I:%M %p", "%m/%d/%Y %H:%M", "%m/%d/%Y",
                "%d.%m.%Y %H:%M", "%d.%m.%Y", "%b %d, %Y")
WORK = os.path.join(os.environ.get("HOBKIN_WORK", "."), "weaver")
OUT = os.path.join(WORK, "stories.jsonl")
csv.field_size_limit(10 ** 8)                         # descriptions can be long


def rows_of(path):
    """(header, rows) of a CSV export, whatever it was saved as: UTF-8 (with or without a BOM) or Windows-1252,
    commas or semicolons."""
    for enc in ("utf-8-sig", "cp1252", "latin-1"):   # (latin-1 reads anything)
        try:
            with open(os.path.expanduser(path), encoding=enc, newline="") as f:
                text = f.read()
            break
        except UnicodeDecodeError:
            continue
    first = text.split("\n", 1)[0]
    delim = ";" if first.count(";") > first.count(",") else ","
    rows = list(csv.reader(text.splitlines(keepends=True), delimiter=delim))
    if not rows:
        sys.exit(f"stories: {path} is empty")
    return [h.strip() for h in rows[0]], rows[1:]


def as_date(text):
    """A Jira CSV date as YYYY-MM-DD, or None (empty, or a format it doesn't know)."""
    text = (text or "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def first_columns(header, names):
    """The columns of the first of `names` (comma-separated) that the export has."""
    for name in [n.strip() for n in names.split(",") if n.strip()]:
        cols = columns(header, name)
        if cols:
            return cols
    return []


def columns(header, name):
    """Every column with this name, or this custom field's ("Custom field (Team)"), in any case."""
    want = {name.lower(), f"custom field ({name.lower()})"}
    return [i for i, h in enumerate(header) if h.lower() in want]


def values(row, cols):
    return [row[i].strip() for i in cols if i < len(row) and row[i].strip()]


def read(paths):
    team_name, points_name = os.environ.get("CHORE_TEAM_FIELD") or "Team", os.environ.get("CHORE_POINTS_FIELD") or "Story Points"
    stories, notes = {}, []
    for path in paths:
        try:
            header, rows = rows_of(path)
        except OSError as e:
            sys.exit(f"stories: can't read {path}: {e}")
        col = {k: columns(header, k) for k in ("Issue key", "Summary", "Description", "Status", "Issue Type", "Labels",
                                               "Component/s", "Fix Version/s", "Assignee", "Reporter", "Created",
                                               "Resolved", "Sprint", "Epic Link", "Parent", "Parent summary",
                                               "Project name", "Resolution")}
        if not col["Issue key"] or not col["Summary"]:
            sys.exit(f"stories: {path} has no 'Issue key' and 'Summary' columns: is it a Jira CSV export? "
                     f"(its columns: {', '.join(header[:12])}...)")
        team, points = columns(header, team_name), columns(header, points_name)
        starts = first_columns(header, os.environ.get("CHORE_START_FIELD") or "Target start, Start date")
        dues = first_columns(header, os.environ.get("CHORE_DUE_FIELD") or "Due Date, Due date, Target end")
        for what, name, cols in (("team", team_name, team), ("points", points_name, points)):
            if not cols:
                close = [h for h in header if name.lower().split()[0] in h.lower()][:5]
                notes.append(f"{path}: no {name!r} column" + (f" (close: {', '.join(close)})" if close else "")
                             + f", so no {what} (set {what}_field to the right name)")
        blocks = [i for i, h in enumerate(header) if h.lower().startswith("outward issue link (block")]
        blocked_by = [i for i, h in enumerate(header) if h.lower().startswith("inward issue link (block")]
        for row in rows:
            key = (values(row, col["Issue key"]) or [""])[0]
            if not key:
                continue
            desc = " ".join(" ".join(values(row, col["Description"])).split())
            pts = (values(row, points) or [""])[0].replace(",", ".")
            try:
                pts = float(pts) if pts else None
            except ValueError:
                pts = None
            stories[key] = {"key": key, "summary": (values(row, col["Summary"]) or [""])[0],
                            "description": desc[:DESC_MAX] + ("…" if len(desc) > DESC_MAX else ""),
                            "team": ", ".join(values(row, team)), "points": pts,
                            "status": (values(row, col["Status"]) or [""])[0], "type": (values(row, col["Issue Type"]) or [""])[0],
                            "labels": values(row, col["Labels"]), "components": values(row, col["Component/s"]),
                            "fix_versions": values(row, col["Fix Version/s"]),
                            "blocks": values(row, blocks), "blocked_by": values(row, blocked_by),
                            "start": as_date((values(row, starts) or [""])[0]), "due": as_date((values(row, dues) or [""])[0]),
                            # thin stories: who, when and where are clues to what goes with what
                            "assignee": (values(row, col["Assignee"]) or [""])[0], "reporter": (values(row, col["Reporter"]) or [""])[0],
                            "created": as_date((values(row, col["Created"]) or [""])[0]),
                            "resolved": as_date((values(row, col["Resolved"]) or [""])[0]),
                            "resolution": (values(row, col["Resolution"]) or [""])[0],
                            "sprints": values(row, col["Sprint"]), "project": (values(row, col["Project name"]) or [""])[0],
                            "old_epic": (values(row, col["Epic Link"]) or values(row, col["Parent summary"]) or values(row, col["Parent"]) or [""])[0]}
            for when in ("start", "due"):
                raw = (values(row, starts if when == "start" else dues) or [""])[0]
                if raw and not stories[key][when]:
                    notes.append(f"{path}: {when} dates it can't read (like {raw!r}, on {key})")
    shown = set()
    for n in notes:
        kind = n.split(" (like ")[0]
        if kind in shown:
            continue
        shown.add(kind)
        print(f"stories: {n}", file=sys.stderr)
    return list(stories.values())


def census(stories):
    teams = {}
    for s in stories:
        teams[s["team"] or "(no team)"] = teams.get(s["team"] or "(no team)", 0) + 1
    pts = sum(s["points"] or 0 for s in stories)
    unpointed = sum(1 for s in stories if s["points"] is None)
    dated = [d for s in stories for d in (s.get("start"), s.get("due")) if d]
    print(f"{len(stories)} stories, {pts:g} points ({unpointed} without), {len(teams)} teams: "
          + ", ".join(f"{t} {n}" for t, n in sorted(teams.items(), key=lambda x: -x[1])))
    has = lambda k: sum(1 for s in stories if s.get(k))
    print(f"to go on: {has('description')} with a description, {has('labels')} labels, {has('components')} components, "
          f"{has('fix_versions')} fix versions, {has('assignee')} an assignee, {has('sprints')} a sprint, "
          f"{has('old_epic')} an old epic, {has('resolved')} resolved")
    print(f"dates: {sum(1 for s in stories if s.get('start'))} with a start, {sum(1 for s in stories if s.get('due'))} with a due date"
          + (f", from {min(dated)} to {max(dated)}" if dated else ""))


def brief(short=False):
    """Every story on one line (key, team, points, status, dates, summary, the start of its description, its blocks
    links), for reading them all at once; then the census, and about how many tokens this listing is."""
    try:
        stories = [json.loads(ln) for ln in open(OUT, encoding="utf-8") if ln.strip()]
    except OSError:
        sys.exit(f"stories: nothing read yet ({OUT}): run stories.py EXPORT.csv first")
    size = 0
    for s in stories:
        when = (s.get("start") or "") + ("→" + s["due"] if s.get("due") else "")
        done = f"done {s['resolved']}" if s.get("resolved") else ""
        who = s.get("assignee") or ""
        sprint = (s.get("sprints") or [""])[-1]
        tags = ", ".join(x for x in [s["team"], who, f"{s['points']:g}pt" if s["points"] is not None else "", s["status"], when,
                                     done, sprint, f"was in {s['old_epic']}" if s.get("old_epic") else ""] if x)
        links = (" | blocks " + " ".join(s["blocks"]) if s["blocks"] else "") + (" | blocked by " + " ".join(s["blocked_by"]) if s["blocked_by"] else "")
        desc = "" if short or not s["description"] else " — " + s["description"][:160] + ("…" if len(s["description"]) > 160 else "")
        line = f"{s['key']} [{tags}] {s['summary']}{desc}{links}"
        size += len(line) + 1
        print(line)
    census(stories)
    print(f"(this listing is about {size // 4:,} tokens" + ("" if short else "; --short leaves the descriptions out") + ")")


def main(argv):
    if "--brief" in argv or "--short" in argv:
        return brief(short="--short" in argv)
    if not argv:
        sys.exit(__doc__)
    stories = read(argv)
    if not stories:
        sys.exit("stories: no stories in " + ", ".join(argv))
    os.makedirs(WORK, exist_ok=True)
    with open(OUT + ".new", "w", encoding="utf-8") as f:
        f.writelines(json.dumps(s, ensure_ascii=False) + "\n" for s in stories)
    os.replace(OUT + ".new", OUT)
    print(f"wrote {OUT}")
    census(stories)


if __name__ == "__main__":
    main(sys.argv[1:])
