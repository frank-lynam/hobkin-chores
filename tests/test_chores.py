"""Validate every bundled chore and the hobkin-chores CLI. No network, no keys, no cost.

    python3 tests/test_chores.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CHORES = os.path.join(ROOT, "hobkin_chores", "chores")
sys.path.insert(0, ROOT)
import hobkin_chores as hc  # noqa: E402

failed = False


def check(name, cond, info=""):
    global failed
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {info}"))
    if not cond:
        failed = True


def placeholders(text):
    return set(re.findall(r"\{\{(\w+)\}\}", text))


names = sorted(n for n in os.listdir(CHORES) if os.path.isdir(os.path.join(CHORES, n)))
check("there are chores to test", bool(names), names)

for name in names:
    d = os.path.join(CHORES, name)
    spec_path, md_path = os.path.join(d, "chore.json"), os.path.join(d, "CHORE.md")
    check(f"[{name}] has chore.json and CHORE.md", os.path.isfile(spec_path) and os.path.isfile(md_path))
    try:
        spec = json.loads(open(spec_path, encoding="utf-8").read())
    except (OSError, ValueError) as e:
        check(f"[{name}] chore.json is valid JSON", False, str(e))
        continue
    check(f"[{name}] chore.json has name, description, settings, config",
          isinstance(spec.get("name"), str) and isinstance(spec.get("description"), str)
          and isinstance(spec.get("settings"), dict) and isinstance(spec.get("config"), dict), spec.keys())
    settings = spec.get("settings") or {}
    for key, s in settings.items():
        ok = isinstance(s, dict) and isinstance(s.get("about"), str) and s.get("about")
        check(f"[{name}] setting {key} has an 'about'", bool(ok), s)

    # every {{placeholder}} in CHORE.md, config and tool descriptions is a real setting
    md = open(md_path, encoding="utf-8").read()
    used = placeholders(md) | placeholders(json.dumps(spec.get("config") or {}))
    tools_dir = os.path.join(d, "tools")
    for t in os.listdir(tools_dir) if os.path.isdir(tools_dir) else []:
        tj = os.path.join(tools_dir, t, "tool.json")
        if os.path.isfile(tj):
            used |= placeholders(open(tj, encoding="utf-8").read())
            check(f"[{name}] tool {t} has an executable run", os.access(os.path.join(tools_dir, t, "run"), os.X_OK))
    unknown = used - set(settings)
    check(f"[{name}] every {{{{placeholder}}}} is a known setting", not unknown, unknown)

    # spells: executable and parse (bash -n); if there's a watch, it's wired in config
    spells = os.path.join(d, "spells")
    for f in sorted(os.listdir(spells)) if os.path.isdir(spells) else []:
        p = os.path.join(spells, f)
        if f.endswith(".sh"):
            check(f"[{name}] spell {f} is executable", os.access(p, os.X_OK))
            r = subprocess.run(["bash", "-n", p], capture_output=True, text=True)
            check(f"[{name}] spell {f} parses", r.returncode == 0, r.stderr.strip())
        elif f.endswith(".py"):
            check(f"[{name}] spell {f} is executable", os.access(p, os.X_OK))
            r = subprocess.run([sys.executable, "-m", "py_compile", p], capture_output=True, text=True)
            check(f"[{name}] spell {f} compiles", r.returncode == 0, r.stderr.strip())
    wake = (spec.get("config") or {}).get("wake") or {}
    if wake.get("command"):
        rel = wake["command"]
        check(f"[{name}] the watch command exists", os.path.isfile(os.path.join(d, rel)), rel)

# the library view matches the folders
check("chores() finds them all", {n for n, _ in hc.chores()} == set(names))

# the CLI: list, path, and install into a temp HOBKIN_HOME
env = dict(os.environ)
with tempfile.TemporaryDirectory() as tmp:
    env["HOBKIN_HOME"] = tmp
    run = lambda *a: subprocess.run([sys.executable, "-c",
        "import sys; sys.argv=['hobkin-chores', *sys.argv[1:]]; import hobkin_chores; hobkin_chores.cli()", *a],
        env=env, cwd=ROOT, capture_output=True, text=True)
    r = run("list")
    check("[cli] list shows every chore", all(n in r.stdout for n in names), r.stdout + r.stderr)
    r = run("install")
    dest = os.path.join(tmp, "_shared", "chores")
    check("[cli] install copies chores where hobkin looks",
          r.returncode == 0 and all(os.path.isfile(os.path.join(dest, n, "chore.json")) for n in names), r.stdout + r.stderr)
    check("[cli] installed spells stay executable",
          all(os.access(p, os.X_OK) for n in names for p in
              [os.path.join(dest, n, "spells", f) for f in os.listdir(os.path.join(dest, n, "spells"))
               if os.path.isdir(os.path.join(dest, n, "spells"))]))
    r = run("install", "nope")
    check("[cli] install refuses an unknown chore", r.returncode != 0 and "no chore nope" in r.stderr, r.stderr)
    r = run("path")
    check("[cli] path prints the bundled chores dir", r.stdout.strip() == CHORES, r.stdout)

# --- weaver, from Jira CSV exports ---------------------------------------------------------------------------------
import csv  # noqa: E402
import xml.etree.ElementTree as ET  # noqa: E402

TEAMS = ["Falcon", "Heron", "Wren"]
HEADER = ["Summary", "Issue key", "Issue id", "Issue Type", "Status", "Labels", "Labels", "Component/s", "Component/s",
          "Description", "Custom field (Team)", "Custom field (Story Points)", "Outward issue link (Blocks)",
          "Outward issue link (Blocks)", "Inward issue link (Blocks)", "Custom field (Target start)", "Due Date"]
from datetime import date as _date, timedelta as _td  # noqa: E402


def jira_date(d, time=False):
    """A date as Jira writes it in a CSV export: 04/Jan/27 (and 12:00 AM for a date-time)."""
    return d.strftime("%d/%b/%y") + (" 12:00 AM" if time else "")


def export_row(i):
    desc = ("A long one, with commas, and\nlines of its own.\n" + "word " * 900) if i == 1 else f"story {i}, plainly"
    return [f"story {i}", f"ABC-{i}", str(10000 + i), "Story", "To Do", "api" if i % 2 else "web", "", "billing", "",
            desc, TEAMS[i % 3], "" if i % 7 == 0 else str(i % 5 + 1), f"ABC-{i + 1}" if i % 10 == 0 else "", "",
            f"ABC-{i - 1}" if i % 10 == 1 and i > 1 else "",
            "sometime" if i == 9 else jira_date(_date(2027, 2, 1) + _td(days=i)) if i % 4 == 0 else "",      # a start
            jira_date(_date(2027, 2, 15) + _td(days=i), True) if i % 4 == 0 or i % 6 == 0 else ""]           # a due date


spells = os.path.join(CHORES, "weaver", "spells")
with tempfile.TemporaryDirectory() as tmp:
    files = []
    for name, rng in (("part1.csv", range(1, 151)), ("part2.csv", range(140, 231))):    # two batches, overlapping
        path = os.path.join(tmp, name)
        with open(path, "w", encoding="utf-8-sig", newline="") as f:                     # (with a BOM, as Jira writes)
            w = csv.writer(f)
            w.writerow(HEADER)
            w.writerows(export_row(i) for i in rng)
        files.append(path)
    excel = os.path.join(tmp, "excel.csv")                                              # saved again by Excel
    with open(excel, "w", encoding="cp1252", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(HEADER)
        w.writerows([r[:9] + ["Café, résumé"] + r[10:] for r in (export_row(i) for i in range(1, 6))])
    wenv = {**os.environ, "HOBKIN_WORK": tmp, "CHORE_TEAM_FIELD": "Team", "CHORE_POINTS_FIELD": "Story Points",
            "CHORE_START": "2027-01-04", "CHORE_PLAN_NAME": "Plan", "CHORE_JIRA_URL": "https://jira.example.com"}
    sp = lambda name, *a, env=wenv: subprocess.run([sys.executable, os.path.join(spells, name), *a], env=env,
                                                   capture_output=True, text=True, timeout=60)
    r = sp("stories.py", *files)
    rows = [json.loads(ln) for ln in open(os.path.join(tmp, "weaver", "stories.jsonl"))] if r.returncode == 0 else []
    check("[weaver] stories.py reads every export given, once per story, and gives a census",
          len(rows) == 230 and "230 stories" in r.stdout and "3 teams" in r.stdout, r.stdout[-300:] + r.stderr[-300:])
    one = next((x for x in rows if x["key"] == "ABC-1"), {})
    ten = next((x for x in rows if x["key"] == "ABC-10"), {})
    eleven = next((x for x in rows if x["key"] == "ABC-11"), {})
    check("[weaver] each story: team and points from custom fields, repeated columns as lists, blocks links, "
          "a long many-line description trimmed",
          one.get("team") == "Heron" and one.get("points") == 2.0 and one.get("labels") == ["api"]
          and one.get("components") == ["billing"] and len(one.get("description", "")) <= 1501
          and "lines of its own" in one.get("description", "") and "\n" not in one.get("description", "")
          and ten.get("blocks") == ["ABC-11"] and eleven.get("blocked_by") == ["ABC-10"]
          and next(x for x in rows if x["key"] == "ABC-7")["points"] is None, one)
    r = sp("stories.py", "--brief")
    check("[weaver] --brief: every story on a line or two, for reading them all at once",
          r.stdout.count("ABC-") >= 230 and "[Heron, 2pt, To Do] story 1" in r.stdout, r.stdout[:300])
    r = sp("stories.py", excel, env={**wenv, "HOBKIN_WORK": os.path.join(tmp, "x")})
    xs = [json.loads(ln) for ln in open(os.path.join(tmp, "x", "weaver", "stories.jsonl"))] if r.returncode == 0 else []
    check("[weaver] an export saved again by Excel (semicolons, Windows encoding) reads too",
          len(xs) == 5 and xs[0]["description"] == "Café, résumé" and xs[0]["team"] == "Heron", r.stderr + str(xs[:1]))
    r = sp("stories.py", files[0], env={**wenv, "CHORE_TEAM_FIELD": "Squad", "HOBKIN_WORK": os.path.join(tmp, "y")})
    check("[weaver] a team column it can't find is named, with what's close", "no 'Squad' column" in r.stderr
          and "team_field" in r.stderr, r.stderr)
    notjira = os.path.join(tmp, "other.csv")
    open(notjira, "w").write("a,b\n1,2\n")
    r = sp("stories.py", notjira)
    check("[weaver] a CSV that isn't a Jira export says so", r.returncode != 0 and "Jira CSV export" in r.stderr, r.stderr)
    four, six = next((x for x in rows if x["key"] == "ABC-4"), {}), next((x for x in rows if x["key"] == "ABC-6"), {})
    check("[weaver] start and due dates read from the export, in Jira's format; one it can't read is named",
          four.get("start") == "2027-02-05" and four.get("due") == "2027-02-19" and six.get("start") is None
          and six.get("due") == "2027-02-21" and one.get("start") is None
          and "start dates it can't read (like 'sometime'" in sp("stories.py", *files).stderr, (four, six))
    keys = [x["key"] for x in rows]
    epics = {"epics": [{"id": "E1", "name": "Customers can self-serve refunds", "goal": "refunds without a phone call",
                        "stories": keys[:100]},
                       {"id": "E2", "name": "Partners see live stock", "goal": "no more spreadsheets", "stories": keys[100:228],
                        "depends_on": ["E1"]}],
              "orphans": [{"key": keys[228], "why": "a one-off chore"}, {"key": keys[229], "why": "unclear"}]}
    json.dump(epics, open(os.path.join(tmp, "weaver", "epics.json"), "w"))
    r = sp("check.py")
    draft = open(os.path.join(tmp, "weaver", "DRAFT.md")).read() if os.path.exists(os.path.join(tmp, "weaver", "DRAFT.md")) else ""
    check("[weaver] check: every story accounted for, and the draft written (epics, goals, sizes, teams, orphans)",
          r.returncode == 0 and "all accounted for" in r.stdout and "| E1 Customers can self-serve refunds |" in draft
          and "## Orphans" in draft and "Heron" in draft, r.stdout)
    bad = {"epics": [{"id": "E1", "name": "x", "goal": "y", "stories": keys[:150], "depends_on": ["E2"]},
                     {"id": "E2", "name": "x", "goal": "y", "stories": keys[140:200] + ["ZZZ-1"], "depends_on": ["E1"]}]}
    json.dump(bad, open(os.path.join(tmp, "weaver", "epics.json"), "w"))
    r = sp("check.py")
    check("[weaver] check finds a story in two epics, missing ones, unknown ones and a dependency loop",
          r.returncode == 1 and "in more than one place" in r.stdout and "30 stories are in no epic" in r.stdout
          and "ZZZ-1 isn't one of the stories" in r.stdout and "dependency loop" in r.stdout, r.stdout)
    json.dump(epics, open(os.path.join(tmp, "weaver", "epics.json"), "w"))
    r = sp("project.py", "--dry-run")
    check("[weaver] project --dry-run says what it'd write and where the plan ends, writing nothing",
          "2 epics, 228 stories, 3 teams" in r.stdout and "ends about" in r.stdout
          and not os.path.exists(os.path.join(tmp, "weaver", "Plan.xml")), r.stdout + r.stderr)
    r = sp("project.py")
    xml_path = os.path.join(tmp, "weaver", "Plan.xml")
    ns = {"p": "http://schemas.microsoft.com/project"}
    try:
        root = ET.parse(xml_path).getroot()
    except (OSError, ET.ParseError) as e:
        root = None
        check("[weaver] the plan is well-formed XML", False, str(e) + r.stderr)
    if root is not None:
        tasks = root.findall("p:Tasks/p:Task", ns)
        names = [t.findtext("p:Name", namespaces=ns) for t in tasks]
        e2 = next(t for t in tasks if t.findtext("p:Name", namespaces=ns) == "Partners see live stock")
        story = next(t for t in tasks if (t.findtext("p:Name", namespaces=ns) or "").startswith("ABC-1 "))
        check("[weaver] the plan is Project's XML: the project, epics as summary tasks, stories under them",
              root.tag == "{http://schemas.microsoft.com/project}Project" and len(tasks) == 1 + 2 + 228
              and e2.findtext("p:Summary", namespaces=ns) == "1" and e2.findtext("p:OutlineLevel", namespaces=ns) == "1"
              and story.findtext("p:OutlineLevel", namespaces=ns) == "2" and story.findtext("p:Duration", namespaces=ns) == "PT16H0M0S"
              and story.findtext("p:HyperlinkAddress", namespaces=ns).endswith("/browse/ABC-1"), names[:4])
        check("[weaver] teams are resources, assigned to their stories; epics and team lanes linked finish-to-start",
              len(root.findall("p:Resources/p:Resource", ns)) == 3 and len(root.findall("p:Assignments/p:Assignment", ns)) == 228
              and e2.find("p:PredecessorLink/p:PredecessorUID", ns) is not None
              and sum(1 for t in tasks if t.find("p:PredecessorLink", ns) is not None) > 150, len(tasks))   # (dated ones stand alone)
        dated = next(t for t in tasks if (t.findtext("p:Name", namespaces=ns) or "").startswith("ABC-4 "))
        due_only = next(t for t in tasks if (t.findtext("p:Name", namespaces=ns) or "").startswith("ABC-6 "))
        check("[weaver] Jira's own dates: start and due span the task, a due date alone must be met",
              dated.findtext("p:Start", namespaces=ns) == "2027-02-05T08:00:00" and dated.findtext("p:ConstraintType", namespaces=ns) == "4"
              and dated.findtext("p:Duration", namespaces=ns) == "PT88H0M0S" and dated.findtext("p:Deadline", namespaces=ns) == "2027-02-19T17:00:00"
              and dated.find("p:PredecessorLink", ns) is None
              and due_only.findtext("p:ConstraintType", namespaces=ns) == "7"
              and due_only.findtext("p:ConstraintDate", namespaces=ns) == "2027-02-21T17:00:00",
              [(x.tag.split("}")[1], x.text) for x in dated][:12])
        check("[weaver] the approved epics are kept, so the next run keeps their ids",
              json.load(open(os.path.join(tmp, "weaver", "approved-epics.json"))) == epics)
    r = sp("project.py", "--dry-run", env={k: v for k, v in wenv.items() if k != "CHORE_START"})
    check("[weaver] with no start set, the plan starts at the earliest start date in Jira",
          "starts 2027-02-05" in r.stdout and "stories with their own dates" in r.stdout, r.stdout)
    r = sp("project.py", "--dry-run", env={**wenv, "CHORE_SCHEDULE": "points"})
    check("[weaver] schedule = points: Jira's dates left out", "own dates" not in r.stdout and "ends about" in r.stdout, r.stdout)
    check("[weaver] the draft shows each epic's dates from Jira", "| Dates (Jira) |" in draft and "2027-02-" in draft)
    r = sp("project.py", "--dry-run", env={**wenv, "CHORE_SCHEDULE": "none"})
    check("[weaver] schedule = none: the structure only", "structure only" in r.stdout, r.stdout)
    r = sp("stories.py", "--brief")
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith("ABC-")]
    short = sp("stories.py", "--short").stdout
    check("[weaver] --brief is a line a story and says how big it is; --short leaves descriptions out",
          len(lines) == 230 and "tokens" in r.stdout and len(short) < len(r.stdout) and " — " not in short, r.stdout[-200:])
    ruled = {"epics": [{"id": "E1", "name": "API to v2 transition", "goal": "g", "match": [{"field": "labels", "is": "api"}],
                        "stories": ["ABC-2"]},
                       {"id": "E2", "name": "Web cut over", "goal": "g", "match": [{"field": "labels", "is": "web"}],
                        "except": ["ABC-2"], "depends_on": ["E1"]}],
             "orphans": [{"key": "ABC-230", "why": "a one-off"}]}
    json.dump(ruled, open(os.path.join(tmp, "weaver", "epics.json"), "w"))
    r = sp("check.py")
    draft = open(os.path.join(tmp, "weaver", "DRAFT.md")).read()
    check("[weaver] rules: epics take stories by field, named ones win, orphans stay orphans; the draft shows the rules",
          r.returncode == 0 and "all accounted for" in r.stdout and '**Takes:** stories where labels is "api"' in draft
          and "| E1 API to v2 transition | g | ? | 116 |" in draft and "| E2 Web cut over | g | ? | 113 |" in draft, r.stdout + draft[:400])
    r = sp("project.py")
    check("[weaver] the plan holds what the rules took", r.returncode == 0 and "2 epics, 229 stories" in r.stdout, r.stdout + r.stderr)
    clash = {"epics": ruled["epics"] + [{"id": "E3", "name": "x", "goal": "y", "match": [{"field": "summary", "contains": "story 1"}]}]}
    json.dump(clash, open(os.path.join(tmp, "weaver", "epics.json"), "w"))
    r = sp("check.py")
    check("[weaver] a story two epics' rules both take is named, to settle; project.py won't write until it is",
          r.returncode == 1 and "matches the rules of" in r.stdout and sp("project.py").returncode != 0, r.stdout[-400:])

# --- weaver with thin stories: a title, who, and when; nothing else
with tempfile.TemporaryDirectory() as tmp:
    thin = os.path.join(tmp, "thin.csv")
    with open(thin, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Summary", "Issue key", "Assignee", "Created", "Resolved", "Custom field (Epic Link)"])
        for i in range(1, 41):
            w.writerow([("Upgrade KMS to 8.62" if i % 2 else "Move billing jobs to k8s") + f" part {i}", f"OPS-{i}",
                        ["ana", "bo", "cy"][i % 3], jira_date(_date(2026, 6, 1) + _td(days=i), True),
                        jira_date(_date(2026, 7, 1) + _td(days=i), True) if i <= 10 else "", "OPS-500" if i % 5 == 0 else ""])
    tenv = {**os.environ, "HOBKIN_WORK": tmp, "CHORE_PLAN_NAME": "Thin"}
    tsp = lambda name, *a: subprocess.run([sys.executable, os.path.join(spells, name), *a], env=tenv,
                                          capture_output=True, text=True, timeout=60)
    r = tsp("stories.py", thin)
    rows = [json.loads(ln) for ln in open(os.path.join(tmp, "weaver", "stories.jsonl"))] if r.returncode == 0 else []
    check("[weaver] a thin export (title, who, when) reads, and the census says how little there is to go on",
          len(rows) == 40 and "0 with a description, 0 labels" in r.stdout and "40 an assignee" in r.stdout
          and "10 resolved" in r.stdout and rows[0]["assignee"] == "bo" and rows[0]["resolved"] == "2026-07-02"
          and rows[4]["old_epic"] == "OPS-500", r.stdout + r.stderr)
    b = tsp("stories.py", "--brief").stdout
    check("[weaver] --brief shows the clues: who, when it was done, the old epic",
          "OPS-1 [bo, done 2026-07-02] Upgrade KMS to 8.62 part 1" in b and "was in OPS-500" in b, b[:300])
    json.dump({"epics": [{"id": "E1", "name": "8.61 to 8.62 transition", "goal": "on 8.62", "confidence": "high",
                          "basis": "titles say 8.62", "match": [{"field": "summary", "contains": "8.62"}]},
                         {"id": "E2", "name": "Legacy to k8s cut over", "goal": "jobs on k8s",
                          "match": [{"field": "summary", "contains": "k8s"}], "unsure": ["OPS-2"]}]},
              open(os.path.join(tmp, "weaver", "epics.json"), "w"))
    r = tsp("check.py")
    d = open(os.path.join(tmp, "weaver", "DRAFT.md")).read()
    check("[weaver] the draft says how sure each epic is and why, and marks the hunches; a missing confidence is flagged",
          "| high |" in d and "**How sure:** high: titles say 8.62" in d and "- (?) OPS-2 [" in d
          and "1 placed on a hunch" in d and "E2 has no confidence" in r.stdout and "E2 has no basis" in r.stdout, r.stdout + d[:500])
    r = tsp("project.py")
    root = ET.parse(os.path.join(tmp, "weaver", "Thin.xml")).getroot()
    ns = {"p": "http://schemas.microsoft.com/project"}
    byname = {(t.findtext("p:Name", namespaces=ns) or "").split(" ")[0]: t for t in root.findall("p:Tasks/p:Task", ns)}
    one, two = byname.get("OPS-1"), byname.get("OPS-2")
    check("[weaver] a story resolved in Jira is done in the plan, finishing the day it was; a hunch says so",
          one is not None and one.findtext("p:PercentComplete", namespaces=ns) == "100"
          and one.findtext("p:ActualFinish", namespaces=ns) == "2026-07-02T17:00:00"
          and "placed in this epic by a guess" in (two.findtext("p:Notes", namespaces=ns) or ""), r.stdout + r.stderr)

# --- weaver at scale: 2,000 stories, two exports of 1,000
with tempfile.TemporaryDirectory() as tmp:
    import time as _time  # noqa: E402
    files = []
    for n, rng in (("a.csv", range(1, 1001)), ("b.csv", range(1001, 2001))):
        path = os.path.join(tmp, n)
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(HEADER)
            w.writerows(export_row(i) for i in rng)
        files.append(path)
    big = {**os.environ, "HOBKIN_WORK": tmp, "CHORE_START": "2027-01-04", "CHORE_PLAN_NAME": "Big"}
    run_ = lambda name, *a: subprocess.run([sys.executable, os.path.join(spells, name), *a], env=big,
                                           capture_output=True, text=True, timeout=120)
    t0 = _time.time()
    r1 = run_("stories.py", *files)
    rb = run_("stories.py", "--brief")
    json.dump({"epics": [{"id": "E1", "name": "API to v2 transition", "goal": "g", "match": [{"field": "labels", "is": "api"}]},
                         {"id": "E2", "name": "Web cut over", "goal": "g", "match": [{"field": "labels", "is": "web"}],
                          "depends_on": ["E1"]}]}, open(os.path.join(tmp, "weaver", "epics.json"), "w"))
    r2, r3 = run_("check.py"), run_("project.py")
    took = _time.time() - t0
    m = re.search(r"about ([\d,]+) tokens", rb.stdout)
    toks = int(m.group(1).replace(",", "")) if m else 0
    check(f"[weaver] 2,000 stories: read, listed, checked and planned in {took:.1f}s; the listing fits one big context "
          f"(about {toks:,} tokens)", r1.returncode == 0 and "2000 stories" in r1.stdout and r2.returncode == 0
          and "2 epics, 2000 stories" in r3.stdout and took < 60 and 0 < toks < 250000,
          (r1.stdout[-200:], r2.stdout[-200:], r3.stdout[-200:], r3.stderr[-200:]))

print("FAILED" if failed else "ALL PASSED")
sys.exit(1 if failed else 0)
