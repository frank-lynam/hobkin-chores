#!/usr/bin/env python3
"""stories.py EXPORT.csv [MORE.csv ...] | --brief: the stories in a Jira CSV export (Jira: a filter or search, then
Export, CSV (all fields); over 1,000 issues Jira exports in batches, so give them all), into
$HOBKIN_WORK/weaver/stories.jsonl, one story a line, with a census. Read-only but for that file.

  --brief  print the stories already read, a line or two each, for reading them all at once

Jira's CSV repeats a column for each value of a many-valued field (Labels, Component/s, Fix Version/s, issue links),
names custom fields "Custom field (Story Points)", and puts links in columns like "Outward issue link (Blocks)": all
handled. The team and points columns are found by name ($CHORE_TEAM_FIELD, $CHORE_POINTS_FIELD). A file saved again
by Excel (Windows encoding, semicolons) reads too. Descriptions are trimmed to DESC_MAX characters, so a few hundred
stories fit in one context."""
import csv
import json
import os
import sys

DESC_MAX = 1500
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
                                               "Component/s", "Fix Version/s")}
        if not col["Issue key"] or not col["Summary"]:
            sys.exit(f"stories: {path} has no 'Issue key' and 'Summary' columns: is it a Jira CSV export? "
                     f"(its columns: {', '.join(header[:12])}...)")
        team, points = columns(header, team_name), columns(header, points_name)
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
                            "blocks": values(row, blocks), "blocked_by": values(row, blocked_by)}
    for n in dict.fromkeys(notes):
        print(f"stories: {n}", file=sys.stderr)
    return list(stories.values())


def census(stories):
    teams = {}
    for s in stories:
        teams[s["team"] or "(no team)"] = teams.get(s["team"] or "(no team)", 0) + 1
    pts = sum(s["points"] or 0 for s in stories)
    unpointed = sum(1 for s in stories if s["points"] is None)
    print(f"{len(stories)} stories, {pts:g} points ({unpointed} without), {len(teams)} teams: "
          + ", ".join(f"{t} {n}" for t, n in sorted(teams.items(), key=lambda x: -x[1])))


def brief():
    try:
        stories = [json.loads(ln) for ln in open(OUT, encoding="utf-8") if ln.strip()]
    except OSError:
        sys.exit(f"stories: nothing read yet ({OUT}): run stories.py EXPORT.csv first")
    for s in stories:
        tags = ", ".join(x for x in [s["team"], f"{s['points']:g}pt" if s["points"] is not None else "", s["status"]] if x)
        links = (" blocks " + " ".join(s["blocks"]) if s["blocks"] else "") + (" blocked by " + " ".join(s["blocked_by"]) if s["blocked_by"] else "")
        print(f"{s['key']} [{tags}] {s['summary']}{links}")
        if s["description"]:
            print(f"    {s['description'][:300]}")
    census(stories)


def main(argv):
    if "--brief" in argv:
        return brief()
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
