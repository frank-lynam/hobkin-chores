#!/usr/bin/env python3
"""check.py: checks the epics drafted in $HOBKIN_WORK/weaver/epics.json against the stories (stories.jsonl), and writes
the draft people read, DRAFT.md. Read-only but for DRAFT.md. Exit code 1 when something needs fixing.

Checks: every story is in exactly one epic or an orphan (none twice, none missing, none unknown); every epic has a
name, a goal and stories; dependencies name real epics and don't go round in a loop; and, against the plan approved
last time (approved-epics.json), that no approved epic has gone and which stories moved."""
import json
import os
import sys

WORK = os.path.join(os.environ.get("HOBKIN_WORK", "."), "weaver")


def load(name, default=None):
    try:
        with open(os.path.join(WORK, name), encoding="utf-8") as f:
            return json.load(f) if name.endswith(".json") else [json.loads(ln) for ln in f if ln.strip()]
    except FileNotFoundError:
        if default is not None:
            return default
        sys.exit(f"check: no {os.path.join(WORK, name)} yet")
    except ValueError as e:
        sys.exit(f"check: {name} isn't valid JSON: {e}")


def loops(epics):
    """Each dependency loop, as a list of epic ids (empty: none)."""
    deps = {e["id"]: list(e.get("depends_on") or []) for e in epics}
    found, state = [], {}

    def visit(n, path):
        state[n] = "on"
        for m in deps.get(n, []):
            if state.get(m) == "on":
                found.append(path[path.index(m):] + [m])
            elif m in deps and not state.get(m):
                visit(m, path + [m])
        state[n] = "done"
    for n in deps:
        if not state.get(n):
            visit(n, [n])
    return found


def main():
    stories = {s["key"]: s for s in load("stories.jsonl")}
    plan = load("epics.json")
    epics, orphans = plan.get("epics") or [], plan.get("orphans") or []
    problems, warnings, seen = [], [], {}
    ids = [e.get("id") for e in epics]
    for i in {x for x in ids if ids.count(x) > 1}:
        problems.append(f"epic id {i} is used twice")
    for e in epics:
        for k in ("id", "name", "goal"):
            if not e.get(k):
                problems.append(f"epic {e.get('id') or e.get('name') or '?'} has no {k}")
        if not e.get("stories"):
            problems.append(f"epic {e.get('id')} has no stories")
        for key in e.get("stories") or []:
            seen.setdefault(key, []).append(e.get("id"))
        for d in e.get("depends_on") or []:
            if d not in ids:
                problems.append(f"epic {e.get('id')} depends on {d}, which isn't an epic")
    for o in orphans:
        key = o.get("key") if isinstance(o, dict) else o
        seen.setdefault(key, []).append("orphans")
        if isinstance(o, dict) and not o.get("why"):
            warnings.append(f"orphan {key} has no reason given")
    for key, where in seen.items():
        if key not in stories:
            problems.append(f"{key} isn't one of the stories fetched (in {', '.join(where)})")
        elif len(where) > 1:
            problems.append(f"{key} is in more than one place: {', '.join(where)}")
    missing = [k for k in stories if k not in seen]
    if missing:
        problems.append(f"{len(missing)} stories are in no epic and not orphans: " + ", ".join(missing[:30])
                        + (" ..." if len(missing) > 30 else ""))
    for loop in loops(epics):
        problems.append("a dependency loop: " + " -> ".join(loop))
    approved = load("approved-epics.json", {})
    if approved:
        was = {e["id"]: e for e in approved.get("epics") or []}
        now = {e.get("id"): e for e in epics}
        for i, e in was.items():
            if i not in now:
                warnings.append(f"approved epic {i} ({e.get('name')}) is gone: keep it (and its id), or say why it went")
        moved = [f"{k} ({i} -> {seen[k][0]})" for i, e in was.items() for k in e.get("stories") or []
                 if k in seen and seen[k][0] != i and seen[k][0] in now]
        if moved:
            warnings.append(f"{len(moved)} stories moved since the approved plan: " + ", ".join(moved[:20]))
    write_draft(epics, orphans, stories)
    for w in warnings:
        print(f"warning: {w}")
    for p in problems:
        print(f"problem: {p}")
    print(f"{len(epics)} epics, {len(orphans)} orphans, {len(stories)} stories; draft: {os.path.join(WORK, 'DRAFT.md')}"
          + ("" if problems else " (all accounted for)"))
    sys.exit(1 if problems else 0)


def write_draft(epics, orphans, stories):
    """DRAFT.md: the epics at a glance (a table), then each with its goal, teams, size, dependencies and stories."""
    def size(keys):
        pts = sum(stories[k]["points"] or 0 for k in keys if k in stories)
        none = sum(1 for k in keys if k in stories and stories[k]["points"] is None)
        return f"{pts:g} pts" + (f" (+{none} unpointed)" if none else "")

    def teams(keys):
        t = {}
        for k in keys:
            name = (stories.get(k) or {}).get("team") or "no team"
            t[name] = t.get(name, 0) + 1
        return ", ".join(f"{n} ({c})" for n, c in sorted(t.items(), key=lambda x: -x[1]))
    def dates(keys):
        """The span of the stories' own dates in Jira (earliest start or due to latest), or '-'."""
        ds = [d for k in keys for d in ((stories.get(k) or {}).get("start"), (stories.get(k) or {}).get("due")) if d]
        return f"{min(ds)} to {max(ds)}" if ds else "-"
    lines = ["# Epics: draft", "", "| Epic | Goal | Stories | Size | Teams | Dates (Jira) | Depends on |",
             "|---|---|---|---|---|---|---|"]
    for e in epics:
        keys = e.get("stories") or []
        lines.append(f"| {e.get('id')} {e.get('name')} | {e.get('goal')} | {len(keys)} | {size(keys)} | {teams(keys)} | "
                     f"{dates(keys)} | {', '.join(e.get('depends_on') or []) or '-'} |")
    for e in epics:
        keys = e.get("stories") or []
        lines += ["", f"## {e.get('id')}: {e.get('name')}", "", f"**Goal:** {e.get('goal')}", "",
                  f"**Size:** {size(keys)} · **Teams:** {teams(keys)} · **Dates (Jira):** {dates(keys)} · "
                  f"**Depends on:** {', '.join(e.get('depends_on') or []) or 'nothing'}", ""]
        lines += [f"- {k} [{(stories.get(k) or {}).get('team') or 'no team'}] {(stories.get(k) or {}).get('summary', '(not fetched)')}" for k in keys]
    if orphans:
        lines += ["", "## Orphans", ""]
        for o in orphans:
            key = o.get("key") if isinstance(o, dict) else o
            lines.append(f"- {key} {(stories.get(key) or {}).get('summary', '')}: {o.get('why', '') if isinstance(o, dict) else ''}")
    os.makedirs(WORK, exist_ok=True)
    with open(os.path.join(WORK, "DRAFT.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
