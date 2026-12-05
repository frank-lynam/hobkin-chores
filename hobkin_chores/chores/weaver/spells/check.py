#!/usr/bin/env python3
"""check.py: checks the epics drafted in $HOBKIN_WORK/weaver/epics.json against the stories (stories.jsonl), and writes
the draft people read, DRAFT.md. Read-only but for DRAFT.md. Exit code 1 when something needs fixing.

An epic takes the stories it names ("stories"), and any others its rules match ("match", any one of them:
{"field": "labels", "is": "8.62"}, {"field": "summary", "contains": "cutover"}; fields: summary, description,
labels, components, fix_versions, team, status, type), less the ones it names in "except". A story named somewhere
(an epic's "stories", or the orphans) stays there whatever the rules say; one that two epics' rules match is a
problem to settle by naming it in one. Rules keep a plan of a thousand or two stories short, and fold the stories of
a later export into their epics without anyone listing them.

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


FIELDS = ("summary", "description", "labels", "components", "fix_versions", "team", "status", "type")


def matches(rule, story):
    """Does one rule ({"field", "is" | "contains"}) match the story? Any case; a list field matches on any item."""
    v = story.get(rule.get("field"))
    vals = [str(x).lower() for x in (v if isinstance(v, list) else [v]) if x not in (None, "")]
    if "is" in rule:
        return str(rule["is"]).lower() in vals
    if "contains" in rule:
        return any(str(rule["contains"]).lower() in x for x in vals)
    return False


def resolve(plan, stories):
    """({epic id: its stories, named ones first, then the ones its rules take}, [problems]). See the docstring."""
    epics = plan.get("epics") or []
    named = {}
    for e in epics:
        for k in e.get("stories") or []:
            named.setdefault(k, []).append(e.get("id"))
    for o in plan.get("orphans") or []:
        named.setdefault(o.get("key") if isinstance(o, dict) else o, []).append("orphans")
    members = {e.get("id"): list(e.get("stories") or []) for e in epics}
    problems = []
    for e in epics:
        for r in e.get("match") or []:
            if r.get("field") not in FIELDS or not ("is" in r or "contains" in r):
                problems.append(f"epic {e.get('id')} has a rule it can't use: {json.dumps(r)} (fields: {', '.join(FIELDS)}; "
                                "is or contains)")
    ruled = [e for e in epics if e.get("match")]
    for k, st in stories.items():
        if k in named or not ruled:
            continue
        hits = [e.get("id") for e in ruled if k not in (e.get("except") or []) and any(matches(r, st) for r in e["match"])]
        if len(hits) == 1:
            members[hits[0]].append(k)
        elif hits:
            problems.append(f"{k} matches the rules of {' and '.join(hits)}: name it in one of them")
    return members, problems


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
    members, problems = resolve(plan, stories)
    warnings, seen = [], {}
    ids = [e.get("id") for e in epics]
    for i in {x for x in ids if ids.count(x) > 1}:
        problems.append(f"epic id {i} is used twice")
    for e in epics:
        for k in ("id", "name", "goal"):
            if not e.get(k):
                problems.append(f"epic {e.get('id') or e.get('name') or '?'} has no {k}")
        if e.get("confidence") not in ("high", "medium", "low"):
            warnings.append(f"epic {e.get('id')} has no confidence (high, medium or low)")
        if not e.get("basis"):
            warnings.append(f"epic {e.get('id')} has no basis (what you grouped it on)")
        for k in e.get("unsure") or []:
            if k not in (members.get(e.get("id")) or []):
                warnings.append(f"epic {e.get('id')} is unsure about {k}, which isn't in it")
        if not members.get(e.get("id")):
            problems.append(f"epic {e.get('id')} has no stories" + (" (its rules match none)" if e.get("match") else ""))
        for key in members.get(e.get("id")) or []:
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
        before, _ = resolve(approved, stories)
        moved = [f"{k} ({i} -> {seen[k][0]})" for i, keys in before.items() for k in keys
                 if k in seen and seen[k][0] != i and seen[k][0] in now]
        if moved:
            warnings.append(f"{len(moved)} stories moved since the approved plan: " + ", ".join(moved[:20]))
        known = {k for keys in before.values() for k in keys} | {o.get("key") if isinstance(o, dict) else o
                                                                 for o in approved.get("orphans") or []}
        new = [k for k in stories if k not in known]
        if new:
            print(f"{len(new)} stories are new since the approved plan; "
                  f"{sum(1 for k in new if k in seen and seen[k][0] != 'orphans')} of them are in epics now")
    write_draft(epics, members, orphans, stories)
    for w in warnings:
        print(f"warning: {w}")
    for p in problems:
        print(f"problem: {p}")
    print(f"{len(epics)} epics, {len(orphans)} orphans, {len(stories)} stories; draft: {os.path.join(WORK, 'DRAFT.md')}"
          + ("" if problems else " (all accounted for)"))
    sys.exit(1 if problems else 0)


def write_draft(epics, members, orphans, stories):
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
    hunches = sum(len(e.get("unsure") or []) for e in epics)
    lines = ["# Epics: draft", "", f"{sum(len(m) for m in members.values())} stories in {len(epics)} epics; "
             f"{hunches} placed on a hunch (marked ?); {len(orphans)} orphans.", "",
             "| Epic | Goal | Sure | Stories | Size | Teams | Dates (Jira) | Depends on |",
             "|---|---|---|---|---|---|---|---|"]
    for e in epics:
        keys = members.get(e.get("id")) or []
        lines.append(f"| {e.get('id')} {e.get('name')} | {e.get('goal')} | {e.get('confidence') or '?'} | {len(keys)} | "
                     f"{size(keys)} | {teams(keys)} | {dates(keys)} | {', '.join(e.get('depends_on') or []) or '-'} |")
    rule = lambda r: f"{r.get('field')} {'is' if 'is' in r else 'contains'} \"{r.get('is', r.get('contains'))}\""
    for e in epics:
        keys = members.get(e.get("id")) or []
        lines += ["", f"## {e.get('id')}: {e.get('name')}", "", f"**Goal:** {e.get('goal')}", "",
                  f"**How sure:** {e.get('confidence') or 'not said'}" + (f": {e['basis']}" if e.get("basis") else ""), ""]
        if e.get("match"):
            lines += [f"**Takes:** stories where " + " or ".join(rule(r) for r in e["match"])
                      + (f", except {', '.join(e['except'])}" if e.get("except") else ""), ""]
        lines += [
                  f"**Size:** {size(keys)} · **Teams:** {teams(keys)} · **Dates (Jira):** {dates(keys)} · "
                  f"**Depends on:** {', '.join(e.get('depends_on') or []) or 'nothing'}", ""]
        unsure = set(e.get("unsure") or [])

        def row(k):
            st = stories.get(k) or {}
            clues = ", ".join(x for x in [st.get("team") or "", st.get("assignee") or "",
                                          f"done {st['resolved']}" if st.get("resolved") else ""] if x) or "no team"
            return f"- {'(?) ' if k in unsure else ''}{k} [{clues}] {st.get('summary', '(not fetched)')}"
        lines += [row(k) for k in keys]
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
