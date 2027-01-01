"""Animated SVG replay of an orchestrator run: the run of RUN below.

The history of the run is the history of its status file (one commit per
status change, on the status server) and the merges of the development
repository. The script rebuilds the status of every task after every commit,
squeezes the run into a loop of about a minute with the pauses cut out, and
writes the animation (CSS keyframes, no script) to assets/run-replay.svg.

The history read from git is kept next to this script, in
run-replay-data.json, so the picture is rebuilt from this repository alone,
from the root of the repository:

    python tools/showcase/replay.py

The data file also keeps the bounds of its run, its pauses and where its
history lay ("run"), so an earlier run is drawn again from its own file:

    python tools/showcase/replay.py --data tools/showcase/run-replay-data-2026-12-24.json

To read the history again from the repositories (they are only read, with
git log and git show) and write both the data file and the picture:

    python tools/showcase/replay.py --status-repo <status server> --dev-repo <development repository>

The same picture in each language of site/languages/ goes to
assets/<code>/run-replay.svg: only the words of the frame are translated
(titles, columns, banners, the names of the phases and tasks), the moves and
times of the run stay as they were.

A tool of the showcase, run by hand; no commit depends on it. It is written
for one run, the night run of the charging network `ev-charging-lab`. For
another run these parts change: RUN (its date, bounds, branches and cuts),
RUN_PHASES, and the name of the product in the header of the picture
(`render`). The subjects of the commits are read with or without the key of
a tracker in front (KEY).
"""

import argparse
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

import languages

# The key of an issue of a tracker that may stand first in a subject, "PRJ-12: ".
KEY = r"(?:[A-Z][A-Z0-9]+-\d+: )?"

HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent.parent / "assets"
DATA = HERE / "run-replay-data.json"

# The run the replay shows when its history is read from git: its date, its
# bounds (the first claim and the merge of the last phase), the time cut out
# of it, where the status file and the merges lie. Each cut is
# {"start", "end", "split", "title", "detail"}: events inside a cut belong
# before its hold up to "split", after it later. The data file keeps the
# same fields under "run".
RUN = {
    "date": "28.12.2026",
    "start": "2026-12-28T01:11:00",
    "end": "2026-12-28T10:44:00",
    "status_branch": "night",
    "status_file": "docs/results/status.json",
    "dev_branch": "night",
    "merges_since": "2026-12-28T00:00",
    "merges_until": "2026-12-28T12:00",
    "cuts": [],
}

RUN_PHASES = ("1", "2", "3", "4", "5")

# When the tester checked the tasks, by the mode of the phases written in
# the status file (its "modes").
TEST_MODES = {
    "task": "a tester checks each task before its merge",
    "phase": "the tasks of a phase are merged first, then one tester checks the whole phase",
}


LOCAL_ZONE = timezone(timedelta(hours=2))


def local(text):
    """Local time of the run (+02:00) without the zone, from an ISO string.

    A few commits carry their time in UTC; every time is turned to +02:00.
    """
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is not None:
        moment = moment.astimezone(LOCAL_ZONE)
    return moment.replace(tzinfo=None)


# Set from RUN or from the data file by set_run().
RUN_DATE = ""
RUN_START = RUN_END = None
CUTS = []
STATUS_BRANCH = STATUS_FILE = DEV_BRANCH = ""
MERGES = ("", "")
WORK = 0.0

# Seconds of the loop.
INTRO = 0.6
REPLAY = 48.0
HOLD = 1.4           # the least time a hold shows its banner
END_HOLD = 1.2
SUMMARY = 4.0
# Length of each hold: the banner waits until the cards moved before the
# cut have settled, then shows for HOLD seconds. Set by settle_holds().
HOLDS = []
TOTAL = REPLAY_END = 0.0


def set_holds(holds):
    global HOLDS, TOTAL, REPLAY_END
    HOLDS = list(holds)
    REPLAY_END = INTRO + REPLAY + sum(HOLDS)
    TOTAL = REPLAY_END + END_HOLD + SUMMARY


set_holds(HOLDS)
MOVE = 0.28          # one move of a card between columns
GAP = MOVE + 0.06    # the least time between two moves of one card
FADE = 0.25

COLUMNS = [("todo", "To do"), ("in_progress", "In progress"),
           ("test", "Testing"), ("done", "Done")]
COLUMN_INDEX = {status: i for i, (status, _) in enumerate(COLUMNS)}

# Layout.
W, H = 1200, 600
BG = "#0d1117"
ACCENT = "#10d39e"
FONT = "-apple-system, Segoe UI, Helvetica, Arial, sans-serif"
COL_X0, COL_W, COL_GAP = 30, 270, 20
COL_Y0, COL_Y1 = 108, 470
CARD_W, CARD_H, CARD_STEP, CARD_Y0 = 250, 28, 33, 148
GX0, GX1 = 80, 1165
MAIN_Y, BRANCH_Y = 568, 528


def git(repo, *args):
    result = subprocess.run(["git", "-C", repo, *args], capture_output=True,
                            text=True, encoding="utf-8", check=True)
    return result.stdout


# --- History of the statuses -------------------------------------------------

def move_of(subject):
    """Kind of move named in a status commit, without the name of the owner."""
    match = re.match(KEY + r"Status - (\S+) (.+)$", subject)
    if not match:
        return None, subject
    text = re.sub(r" by .*$", "", match.group(2))
    return match.group(1), text


def read_history(status_repo):
    """Status commits of the run, each with the tasks it changed, the tasks
    of the last commit (id, phase and key) and the test modes of the phases."""
    log = git(status_repo, "log", "--reverse", "--format=%H|%aI|%s",
              STATUS_BRANCH, "--", STATUS_FILE)
    commits, previous, modes = [], {}, {}
    for line in log.splitlines():
        sha, when, subject = line.split("|", 2)
        try:
            data = json.loads(git(status_repo, "show", f"{sha}:{STATUS_FILE}"))
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            continue
        tasks = data["tasks"]
        current = {t["id"]: t for t in (tasks.values() if isinstance(tasks, dict) else tasks)}
        modes = data.get("modes", {})
        changes = []
        for tid, task in current.items():
            before = previous.get(tid)
            old_status = before["status"] if before else None
            old_attempts = before["attempts"] if before else 0
            if old_status != task["status"] or old_attempts != task["attempts"]:
                changes.append({"id": tid, "from": old_status, "to": task["status"],
                                "attempts": task["attempts"]})
        named, move = move_of(subject)
        clean = re.sub(r" by .*$", "", subject)
        commits.append({"commit": sha[:7], "time": local(when).isoformat(),
                        "subject": clean, "task": named, "move": move,
                        "changes": changes})
        previous = current
    final = {tid: {"phase": t["phase"], "key": t["key"]} for tid, t in previous.items()}
    return commits, final, {p: modes.get(p) for p in RUN_PHASES}


def read_merges(dev_repo):
    """Titles of the tasks and the merges of the run on the development
    branch: of a task, of a phase and the others."""
    log = git(dev_repo, "log", DEV_BRANCH, "--merges", "--format=%h|%aI|%s",
              f"--since={MERGES[0]}", f"--until={MERGES[1]}")
    titles, task_merges, phase_merges, other_merges = {}, [], {}, []
    for line in log.splitlines():
        sha, when, subject = line.split("|", 2)
        when = local(when)
        task = re.match(KEY + r"Phase (\d) - Task (\S+?): (.+)$", subject)
        phase = re.match(KEY + r"Phase (\d) - (.+)$", subject)
        if task:
            titles[task.group(2)] = task.group(3)
            task_merges.append({"commit": sha, "time": when, "phase": task.group(1),
                                "task": task.group(2)})
        elif phase:
            phase_merges[phase.group(1)] = {"commit": sha, "time": when,
                                            "name": phase.group(2)}
        else:
            other_merges.append({"commit": sha, "time": when})
    return titles, newest_first(task_merges), phase_merges, newest_first(other_merges)


def newest_first(merges):
    """Merges in the order of git log, the newest first: the order in which
    the picture draws them, whichever way the history was read."""
    return sorted(merges, key=lambda m: m["time"], reverse=True)


def read_data(path):
    """The same history as read_history() and read_merges(), from the data
    file an earlier reading of git wrote."""
    data = json.loads(path.read_text(encoding="utf-8"))
    set_run(data["run"])
    commits = []
    for commit in data["status_commits"]:
        named, move = move_of(commit["subject"])
        commits.append({**commit, "task": named, "move": move})
    final = {t["id"]: {"phase": t["phase"], "key": t["key"]} for t in data["tasks"]}
    titles = {t["id"]: t["title"] for t in data["tasks"]
              if not t["id"].startswith("K") and t["title"]}
    task_merges = [{"commit": m["commit"], "time": local(m["time"]), "phase": m["phase"],
                    "task": m["task"]} for m in data["task_merges"]]
    phase_merges = {p["phase"]: {"commit": p["merge_commit"], "time": local(p["merged_into_main"]),
                                 "name": p["name"]} for p in data["phases"]}
    other_merges = [{"commit": m["commit"], "time": local(m["time"])}
                    for m in data["other_merges"]]
    return (commits, final, data["test_modes"], titles, newest_first(task_merges), phase_merges,
            newest_first(other_merges))


# --- Squeezed time -------------------------------------------------------------

def work_seconds(t):
    seconds = (t - RUN_START).total_seconds()
    for cut in CUTS:
        if t >= cut["end"]:
            seconds -= (cut["end"] - cut["start"]).total_seconds()
        elif t > cut["start"]:
            seconds -= (t - cut["start"]).total_seconds()
    return seconds


def set_run(run):
    """Take the run to draw: RUN, or the "run" of a data file."""
    global RUN_DATE, RUN_START, RUN_END, CUTS, STATUS_BRANCH, STATUS_FILE, DEV_BRANCH, MERGES, WORK
    RUN_DATE = run["date"]
    RUN_START, RUN_END = local(run["start"]), local(run["end"])
    CUTS = [{"start": local(c["start"]), "end": local(c["end"]), "split": local(c["split"]),
             "title": c["title"], "detail": c["detail"]} for c in run["cuts"]]
    STATUS_BRANCH, STATUS_FILE = run["status_branch"], run["status_file"]
    DEV_BRANCH = run["dev_branch"]
    MERGES = (run["merges_since"], run["merges_until"])
    WORK = work_seconds(RUN_END)
    set_holds([HOLD] * len(CUTS))


def run_fields():
    """The run being drawn, as the data file keeps it."""
    return {"date": RUN_DATE, "start": RUN_START.isoformat(), "end": RUN_END.isoformat(),
            "status_branch": STATUS_BRANCH, "status_file": STATUS_FILE, "dev_branch": DEV_BRANCH,
            "merges_since": MERGES[0], "merges_until": MERGES[1], "work_seconds": WORK,
            "cuts": [{"start": c["start"].isoformat(), "end": c["end"].isoformat(),
                      "split": c["split"].isoformat(), "title": c["title"], "detail": c["detail"]}
                     for c in CUTS]}


def work_text():
    """The work of the run, the pauses cut out: '9 h 33 min'."""
    minutes = int(WORK // 60)
    return f"{minutes // 60} h {minutes % 60:02d} min"


set_run(RUN)


def anim(t):
    """Second of the loop at which a moment of the run is shown."""
    seconds = INTRO + work_seconds(t) / WORK * REPLAY
    return seconds + sum(h for cut, h in zip(CUTS, HOLDS) if t > cut["split"])


def hold_start(cut):
    i = CUTS.index(cut)
    return INTRO + work_seconds(cut["start"]) / WORK * REPLAY + sum(HOLDS[:i])


def banner_start(cut):
    return hold_start(cut) + HOLDS[CUTS.index(cut)] - HOLD


def pct(seconds):
    return f"{max(0.0, min(100.0, seconds / TOTAL * 100)):.3f}".rstrip("0").rstrip(".") + "%"


def keyframes(name, frames, render):
    """frames: (second, value) sorted; equal seconds are nudged apart."""
    out, last = [], -1.0
    for second, value in frames:
        second = max(second, last + 0.002)
        last = second
        out.append(f"{pct(second)}{{{render(value)}}}")
    return f"@keyframes {name}{{{''.join(out)}}}"


# --- Board -------------------------------------------------------------------

def column_x(status):
    return COL_X0 + COLUMN_INDEX[status] * (COL_W + COL_GAP) + (COL_W - CARD_W) / 2


def slot_y(slot):
    return CARD_Y0 + slot * CARD_STEP


def build_board(commits, order, final):
    """Moves of every card of the run, on the squeezed time."""
    tasks = {tid: {"id": tid, "phase": None, "events": []} for tid in order}
    for tid in order:
        tasks[tid]["phase"] = final[tid]["phase"]
        tasks[tid]["key"] = final[tid]["key"]
    for commit in commits:
        when = local(commit["time"])
        if when < RUN_START:
            continue
        for change in commit["changes"]:
            if change["id"] not in tasks or change["from"] is None:
                continue
            note = commit["move"] if commit["task"] == change["id"] else "with the commit"
            if change["from"] == change["to"]:
                note = "lease expired, taken again in the same commit"
            tasks[change["id"]]["events"].append({
                "time": when, "commit": commit["commit"], "from": change["from"],
                "to": change["to"], "attempts": change["attempts"], "note": note})
    return tasks


def place_cards(tasks, order, phase_switch):
    """Per card: positions over the loop. Cards of one phase share the board."""
    plan = {}
    for phase in RUN_PHASES:
        ids = [tid for tid in order if tasks[tid]["phase"] == phase]
        appear = phase_switch[int(phase) - 1]
        leave = phase_switch[int(phase)]
        # Visual time of each move: the real one, kept apart for one card.
        moves = []
        for tid in ids:
            last = appear + FADE
            for event in tasks[tid]["events"]:
                real = anim(event["time"])
                shown = max(real, last + GAP) if event["from"] != event["to"] else max(real, last)
                last = shown if event["from"] != event["to"] else last
                event["anim"] = round(real, 3)
                event["shown"] = round(shown, 3)
                moves.append((shown, event["time"], tid, event))
        moves.sort(key=lambda m: (m[0], m[1]))
        column = {tid: "todo" for tid in ids}
        entered = {tid: i for i, tid in enumerate(ids)}
        seq = len(ids)
        retry = {tid: None for tid in ids}
        done_at = {tid: None for tid in ids}

        def layout():
            spots = {}
            for status, _ in COLUMNS:
                inside = sorted((t for t in ids if column[t] == status), key=entered.get)
                for slot, t in enumerate(inside):
                    spots[t] = (column_x(status), slot_y(slot))
            return spots

        spots = layout()
        track = {tid: [(0.0, spots[tid], 0.0), (appear, spots[tid], 0.0),
                       (appear + FADE, spots[tid], 1.0)] for tid in ids}
        if phase == "1":
            track = {tid: [(0.0, spots[tid], 0.0), (0.35, spots[tid], 1.0)] for tid in ids}
        for shown, _, tid, event in moves:
            if event["attempts"] and retry[tid] is None and event["attempts"] > 0:
                retry[tid] = shown
            if event["to"] == "done":
                done_at[tid] = shown
            if event["from"] == event["to"]:
                continue
            column[tid] = event["to"]
            entered[tid] = seq
            seq += 1
            new = layout()
            for t in ids:
                if new[t] != spots[t]:
                    track[t].append((shown, spots[t], 1.0))
                    track[t].append((shown + MOVE, new[t], 1.0))
            spots = new
        for t in ids:
            end = leave if leave is not None else TOTAL - SUMMARY + 0.5
            track[t].append((end, spots[t], 1.0))
            track[t].append((end + FADE, spots[t], 0.0))
            track[t].append((TOTAL, spots[t], 0.0))
            # A later move may start before the last one ends: keep time order.
            frames = sorted(track[t], key=lambda f: f[0])
            plan[t] = {"frames": frames, "retry": retry[t], "done": done_at[t],
                       "home": frames[0][1]}
    return plan


# --- SVG ---------------------------------------------------------------------

def esc(text):
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def short(text, limit=31):
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "\u2026"


def step_track(name, changes, render, start_value):
    frames = [(0.0, start_value)] + changes + [(TOTAL, changes[-1][1] if changes else start_value)]
    return keyframes(name, frames, render)


def clock_digits():
    """Changes of the four digits of the clock, minute by minute of the run."""
    digits = [[] for _ in range(4)]
    current = None
    minute = RUN_START
    while minute <= RUN_END:
        if any(c["start"] < minute < c["end"] for c in CUTS):
            minute += timedelta(minutes=1)
            continue
        text = minute.strftime("%H%M")
        second = anim(minute) if minute > RUN_START else 0.0
        if minute == RUN_END.replace(second=0):
            pass
        for i in range(4):
            if current is None or current[i] != text[i]:
                digits[i].append((second, int(text[i])))
        current = text
        minute += timedelta(minutes=1)
    return digits


def test_mode_line(modes, T):
    """The line of the header that says when the tester checked the tasks."""
    used = sorted(set(modes.values()))
    switch = {"task": "on", "phase": "off"}
    if len(used) == 1 and used[0] in TEST_MODES:
        return f"TASKS_TEST_EACH_TASK={switch[used[0]]}: {T(TEST_MODES[used[0]])}"
    return "TASKS_TEST_EACH_TASK by phase: " + ", ".join(f"{p} {switch.get(m, m)}" for p, m in modes.items())


def detail(text, T):
    """A line of a hold: its parts with words translated, its clock times as they are."""
    parts = []
    for part in text.split(" \u00b7 "):
        if part.endswith(" cut out"):
            part = T("{time} cut out", time=T.units(part[:-len(" cut out")]))
        elif re.search("[a-z]", part):
            part = T(part)
        parts.append(part)
    return " \u00b7 ".join(parts)


def build_svg(tasks, order, plan, titles, phase_merges, task_merges, other_merges,
              phase_switch, phase_first, modes, T):
    css, body = [], []
    css.append(f"text{{font-family:{FONT};}}")
    css.append(".a{animation-duration:%.2fs;animation-iteration-count:infinite;"
               "animation-timing-function:ease-in-out;}" % TOTAL)
    css.append(".s{animation-timing-function:steps(1,end);}")
    css.append(".l{animation-timing-function:linear;}")

    # Header.
    body.append(f'<rect width="{W}" height="{H}" rx="14" fill="{BG}"/>')
    body.append(f'<text x="30" y="34" font-size="14" fill="#8b949e">EV Charging Lab \u00b7 '
                f'{esc(T("orchestrator run, replayed"))} \u00b7 {esc(T("5 phases on one task board"))}</text>')
    body.append(f'<text x="30" y="96" font-size="12" fill="#6e7681">'
                f'{esc(test_mode_line(modes, T))}</text>')
    for i, phase in enumerate(RUN_PHASES):
        name = phase_merges[phase]["name"]
        changes = [(phase_switch[i], 1)] + ([(phase_switch[i + 1], 0)] if phase_switch[i + 1] else [])
        if phase == "5":
            changes = [(phase_switch[i], 1)]
        if phase == "1":
            changes = [(phase_switch[1], 0)]
        start = 1 if phase == "1" else 0
        css.append(step_track(f"ph{phase}", changes, lambda v: f"opacity:{v}", start))
        body.append(f'<text class="a s" style="animation-name:ph{phase}" x="30" y="72" '
                    f'font-size="28" font-weight="600" fill="#e6edf3">{esc(T("Phase {n}", n=phase))} '
                    f'<tspan fill="{ACCENT}">\u00b7</tspan> {esc(T(name))}</text>')

    # Clock: four digit strips behind a clip each.
    body.append(f'<text x="1170" y="34" font-size="13" fill="#8b949e" text-anchor="end">'
                f'{RUN_DATE} \u00b7 {esc(T("local time"))}</text>')
    centers = [1068, 1092, 1132, 1156]
    body.append(f'<text x="1112" y="73" font-size="40" font-weight="600" fill="#e6edf3" '
                f'text-anchor="middle">:</text>')
    for i, changes in enumerate(clock_digits()):
        name = f"d{i}"
        css.append(keyframes(name, [(0.0, changes[0][1])] + changes + [(TOTAL, changes[-1][1])],
                             lambda v: f"transform:translateY({-v * 50}px)"))
        body.append(f'<clipPath id="cd{i}"><rect x="{centers[i] - 13}" y="40" width="26" '
                    f'height="44"/></clipPath>')
        glyphs = "".join(f'<text x="{centers[i]}" y="{76 + k * 50}">{k}</text>' for k in range(10))
        body.append(f'<g clip-path="url(#cd{i})"><g class="a s" style="animation-name:{name}" '
                    f'font-size="40" font-weight="600" fill="#e6edf3" text-anchor="middle">'
                    f'{glyphs}</g></g>')

    # Counter of done tasks (checkpoints not counted).
    done_times = sorted(plan[t]["done"] for t in order if not t.startswith("K") and plan[t]["done"])
    counter = [(second, n + 1) for n, second in enumerate(done_times)]
    css.append(keyframes("cnt", [(0.0, 0)] + counter + [(TOTAL, counter[-1][1])],
                         lambda v: f"transform:translateY({-v * 30}px)"))
    numbers = "".join(f'<text x="905" y="{72 + k * 30}">{k}</text>' for k in range(33))
    body.append(f'<clipPath id="cc"><rect x="850" y="48" width="60" height="30"/></clipPath>')
    body.append(f'<g clip-path="url(#cc)"><g class="a s" style="animation-name:cnt" font-size="24" '
                f'font-weight="600" fill="{ACCENT}" text-anchor="end">{numbers}</g></g>')
    body.append(f'<text x="912" y="72" font-size="15" fill="#8b949e">/ {esc(T("{n} tasks done", n=32))}</text>')

    # Columns.
    for status, title in COLUMNS:
        x = COL_X0 + COLUMN_INDEX[status] * (COL_W + COL_GAP)
        body.append(f'<rect x="{x}" y="{COL_Y0}" width="{COL_W}" height="{COL_Y1 - COL_Y0}" rx="10" '
                    f'fill="#111820" stroke="#21262d"/>')
        body.append(f'<text x="{x + 14}" y="{COL_Y0 + 26}" font-size="14" font-weight="600" '
                    f'fill="#c9d1d9">{esc(T(title))}</text>')
        body.append(f'<text x="{x + COL_W - 14}" y="{COL_Y0 + 26}" font-size="11" fill="#6e7681" '
                    f'text-anchor="end" font-family="Consolas, Menlo, monospace">{status}</text>')

    # Cards.
    for n, tid in enumerate(order):
        p = plan[tid]
        name = f"c{n}"
        css.append(keyframes(name, [(s, (xy, o)) for s, xy, o in p["frames"]],
                             lambda v: f"transform:translate({v[0][0]:g}px,{v[0][1]:g}px);opacity:{v[1]:g}"))
        checkpoint = tid.startswith("K")
        title = T("Checkpoint: review and fixes") if checkpoint else T(titles.get(tid, ""))
        fill = "#0f2a22" if checkpoint else "#1a2130"
        stroke = ACCENT if checkpoint else "#30363d"
        parts = [f'<g id="card-{tid.replace(".", "-")}" class="a" style="animation-name:{name}">',
                 f'<rect width="{CARD_W}" height="{CARD_H}" rx="7" fill="{fill}" stroke="{stroke}" '
                 f'stroke-opacity="{0.8 if checkpoint else 1}"/>',
                 f'<text x="10" y="18.5" font-size="12.5" font-weight="700" fill="{ACCENT}">{tid}</text>',
                 f'<text x="40" y="18.5" font-size="12" fill="#c9d1d9">{esc(short(title))}</text>']
        if p["done"] is not None:
            css.append(step_track(f"v{n}", [(p["done"] + MOVE, 1)], lambda v: f"opacity:{v}", 0))
            parts.append(f'<text class="a s" style="animation-name:v{n}" x="{CARD_W - 10}" y="19" '
                         f'font-size="13" font-weight="700" fill="{ACCENT}" text-anchor="end">\u2713</text>')
        if p["retry"] is not None:
            css.append(step_track(f"r{n}", [(p["retry"], 1)], lambda v: f"opacity:{v}", 0))
            parts.append(f'<g class="a s" style="animation-name:r{n}"><rect x="{CARD_W - 50}" y="6" '
                         f'width="24" height="16" rx="8" fill="#3d2a05"/><text x="{CARD_W - 38}" y="18" '
                         f'font-size="11" fill="#e3b341" text-anchor="middle">\u21bb2</text></g>')
        parts.append("</g>")
        body.append("".join(parts))

    # Holds: a banner over the board.
    for i, cut in enumerate(CUTS):
        start = banner_start(cut)
        frames = [(0.0, 0), (start, 0), (start + 0.2, 1), (start + HOLD - 0.15, 1),
                  (start + HOLD + 0.05, 0), (TOTAL, 0)]
        css.append(keyframes(f"h{i}", frames, lambda v: f"opacity:{v}"))
        body.append(f'<g class="a" style="animation-name:h{i}" opacity="0">'
                    f'<rect x="300" y="236" width="600" height="96" rx="14" fill="#161b22" '
                    f'stroke="#e3b341" stroke-opacity="0.7"/>'
                    f'<text x="600" y="276" font-size="24" font-weight="600" fill="#e3b341" '
                    f'text-anchor="middle">\u23f8 {esc(T(cut["title"]))}</text>'
                    f'<text x="600" y="306" font-size="14" fill="#8b949e" text-anchor="middle">'
                    f'{esc(detail(cut["detail"], T))}</text></g>')

    # Git strip.
    def gx(second):
        return GX0 + (second - INTRO) / (REPLAY_END - INTRO) * (GX1 - GX0)

    strip = []
    strip.append(f'<text x="30" y="{MAIN_Y + 4}" font-size="12" fill="#8b949e" '
                 f'font-family="Consolas, Menlo, monospace">{esc(DEV_BRANCH)}</text>')
    edges = [GX0 - 14]
    for i, cut in enumerate(CUTS):
        edges += [gx(hold_start(cut)), gx(hold_start(cut) + HOLDS[i])]
    edges.append(GX1)
    for i in range(0, len(edges), 2):
        strip.append(f'<line x1="{edges[i]:.1f}" y1="{MAIN_Y}" x2="{edges[i + 1]:.1f}" y2="{MAIN_Y}" '
                     f'stroke="#6e7681" stroke-width="2.5"/>')
    for i, cut in enumerate(CUTS):
        a, b = gx(hold_start(cut)), gx(hold_start(cut) + HOLDS[i])
        strip.append(f'<line x1="{a:.1f}" y1="{MAIN_Y}" x2="{b:.1f}" y2="{MAIN_Y}" stroke="#e3b341" '
                     f'stroke-width="2" stroke-dasharray="3 4"/>')
        inside = [m for m in other_merges if cut["start"] < m["time"] < cut["end"]]
        for k, _ in enumerate(inside):
            x = a + (b - a) * (k + 1) / (len(inside) + 1)
            strip.append(f'<circle cx="{x:.1f}" cy="{MAIN_Y}" r="3" fill="#8b949e"/>')
    for i, phase in enumerate(RUN_PHASES):
        # The branch leaves main when the first task of the phase is taken
        # and comes back when the phase is merged.
        x0 = gx(anim(phase_first[phase])) - 10
        x1 = gx(anim(phase_merges[phase]["time"]))
        strip.append(f'<path d="M{x0:.1f},{MAIN_Y} C{x0 + 8:.1f},{MAIN_Y} {x0 + 4:.1f},{BRANCH_Y} '
                     f'{x0 + 14:.1f},{BRANCH_Y} L{x1 - 14:.1f},{BRANCH_Y} C{x1 - 4:.1f},{BRANCH_Y} '
                     f'{x1 - 8:.1f},{MAIN_Y} {x1:.1f},{MAIN_Y}" fill="none" stroke="{ACCENT}" '
                     f'stroke-width="2" stroke-opacity="0.85"/>')
        for k, cut in enumerate(CUTS):
            a, b = gx(hold_start(cut)), gx(hold_start(cut) + HOLDS[k])
            if x0 + 14 < a and b < x1 - 14:
                strip.append(f'<rect x="{a:.1f}" y="{BRANCH_Y - 3}" width="{b - a:.1f}" height="6" '
                             f'fill="{BG}"/><line x1="{a:.1f}" y1="{BRANCH_Y}" x2="{b:.1f}" '
                             f'y2="{BRANCH_Y}" stroke="#e3b341" stroke-width="2" stroke-dasharray="3 4"/>')
        strip.append(f'<text x="{x0 + 14:.1f}" y="{BRANCH_Y - 9}" font-size="11" fill="{ACCENT}">'
                     f'{esc(T("phase {n}", n=phase))}</text>')
        for merge in task_merges:
            if merge["phase"] == phase:
                x = gx(anim(merge["time"]))
                k = merge["task"].startswith("K")
                strip.append(f'<circle cx="{x:.1f}" cy="{BRANCH_Y}" r="{4 if k else 3.2}" '
                             f'fill="{BG if k else ACCENT}" stroke="{ACCENT}" stroke-width="1.5"/>')
        strip.append(f'<circle cx="{x1:.1f}" cy="{MAIN_Y}" r="5.5" fill="{ACCENT}" stroke="{BG}" '
                     f'stroke-width="2"/>')
    body.append("".join(strip))
    # The strip is drawn up to the playhead: a cover slides off to the right.
    span = GX1 - GX0 + 12
    css.append(keyframes("cov", [(0.0, 0), (INTRO, 0), (REPLAY_END, span), (TOTAL, span)],
                         lambda v: f"transform:translateX({v:g}px)"))
    body.append(f'<g class="a l" style="animation-name:cov"><rect x="{GX0 - 14}" y="500" '
                f'width="{span + 40}" height="84" fill="{BG}"/><line x1="{GX0 - 14}" y1="506" '
                f'x2="{GX0 - 14}" y2="580" stroke="#e6edf3" stroke-opacity="0.5" stroke-width="1.5"/></g>')
    legend = (f'\u25cf {esc(T("task merged into the phase branch"))}  \u25cb {esc(T("checkpoint fixes"))}  '
              f'\u2b24 {esc(T("phase merged into {branch}", branch=DEV_BRANCH))}')
    if CUTS:
        legend += f'  \u2504 {esc(T("cut out"))}'
    body.append(f'<text x="1170" y="594" font-size="11" fill="#6e7681" text-anchor="end">{legend}</text>')

    # Summary at the end of the loop.
    start = TOTAL - SUMMARY
    count = sum(1 for tid in order if not tid.startswith("K"))
    work = T.units(work_text())
    when = T("orchestrator run of {date}, {start} - {end} local time", date=RUN_DATE,
             start=f"{RUN_START:%H:%M}", end=f"{RUN_END:%H:%M}")
    if CUTS:
        when += ", " + T("pauses cut out")
    css.append(keyframes("sum", [(0.0, 0), (start, 0), (start + 0.4, 1), (TOTAL - 0.35, 1), (TOTAL, 0)],
                         lambda v: f"opacity:{v}"))
    body.append(f'<g class="a" style="animation-name:sum" opacity="0"><rect width="{W}" height="{H}" '
                f'rx="14" fill="{BG}" fill-opacity="0.94"/>'
                f'<text x="600" y="282" font-size="44" font-weight="700" fill="#e6edf3" '
                f'text-anchor="middle">{len(RUN_PHASES)} {esc(T("phases"))} <tspan fill="{ACCENT}">\u00b7</tspan> '
                f'{count} {esc(T("tasks"))} <tspan fill="{ACCENT}">\u00b7</tspan> '
                f'{esc(work)} {esc(T("of work"))}</text>'
                f'<text x="600" y="326" font-size="16" fill="#8b949e" text-anchor="middle">'
                f'{esc(when)} \u00b7 '
                f'{esc(T("replayed from the history of the status file"))}</text></g>')

    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
            f'viewBox="0 0 {W} {H}" role="img" aria-label="'
            f'{esc(T("Replay of an orchestrator run: {phases} phases, {tasks} tasks, {time} of work", phases=len(RUN_PHASES), tasks=count, time=work))}">'
            f'<style>{"".join(css)}</style>{"".join(body)}</svg>')


# --- Main --------------------------------------------------------------------

def prepare(status_repo=None, dev_repo=None, data=DATA):
    """The run laid out on the loop: everything the picture is drawn from.
    Read from git when both repositories are given, else from the data file."""
    if status_repo:
        set_run(RUN)
        commits, final, modes = read_history(status_repo)
        titles, task_merges, phase_merges, other_merges = read_merges(dev_repo)
        # The words of the showcase: the titles of the cards and the names
        # of the phases of its table, not those of the merge commits.
        import make_table
        titles.update({tid: title for tid, title in make_table.task_titles().items() if tid in titles})
        for phase, merge in phase_merges.items():
            merge["name"] = make_table.PHASES[int(phase)][0]
    else:
        commits, final, modes, titles, task_merges, phase_merges, other_merges = read_data(data)
    order = [tid for tid, t in final.items() if t["phase"] in RUN_PHASES]
    tasks = build_board(commits, order, final)

    phase_first = {}
    for phase in RUN_PHASES:
        phase_first[phase] = min(e["time"] for t in tasks.values() if t["phase"] == phase
                                 for e in t["events"] if e["to"] == "in_progress")
    # The board turns to the next phase when the phase is merged into main;
    # the last phase stays until the summary.
    def plan_all():
        switch = [0.0] + [anim(phase_merges[p]["time"]) + 0.1 for p in RUN_PHASES[:-1]] + [None]
        return switch, place_cards(tasks, order, switch)

    phase_switch, plan = plan_all()
    # Second pass: each hold waits until the cards moved before its cut settle.
    holds = []
    for i, cut in enumerate(CUTS):
        before = [e["shown"] + MOVE for t in tasks.values() for e in t["events"]
                  if e["time"] <= cut["split"]]
        before += [s + FADE for s in phase_switch[1:-1] if s <= hold_start(cut) + 0.5]
        holds.append(HOLD + max(0.0, max(before) - hold_start(cut)))
    set_holds(holds)
    phase_switch, plan = plan_all()
    return {"commits": commits, "modes": modes, "titles": titles, "task_merges": task_merges,
            "phase_merges": phase_merges, "other_merges": other_merges, "order": order,
            "tasks": tasks, "phase_first": phase_first, "phase_switch": phase_switch, "plan": plan}


def render(run, T):
    """The picture of the run with the words of the language of `T`."""
    return build_svg(run["tasks"], run["order"], run["plan"], run["titles"], run["phase_merges"],
                     run["task_merges"], run["other_merges"], run["phase_switch"],
                     run["phase_first"], run["modes"], T)


def picture(code):
    """Where the picture of a language goes."""
    return ASSETS / "run-replay.svg" if code == "en" else ASSETS / code / "run-replay.svg"


def main():
    parser = argparse.ArgumentParser(description="Animated SVG replay of the orchestrator run.")
    parser.add_argument("--status-repo", help="the status server: read the history from git "
                        "and write the data file again (with --dev-repo)")
    parser.add_argument("--dev-repo", help="the development repository with the merges of the run")
    parser.add_argument("--data", type=Path, default=DATA,
                        help="the data file to draw from, or to write with --status-repo")
    args = parser.parse_args()
    from_git = bool(args.status_repo or args.dev_repo)
    if from_git and not (args.status_repo and args.dev_repo):
        parser.error("--status-repo and --dev-repo go together")

    run = prepare(args.status_repo, args.dev_repo, args.data)
    commits, modes, titles = run["commits"], run["modes"], run["titles"]
    task_merges, phase_merges, other_merges = run["task_merges"], run["phase_merges"], run["other_merges"]
    order, tasks, phase_first = run["order"], run["tasks"], run["phase_first"]
    for code in ["en"] + [code for code, _ in languages.languages()]:
        picture(code).parent.mkdir(parents=True, exist_ok=True)
        picture(code).write_text(render(run, languages.Texts(code)), encoding="utf-8", newline="\n")

    data = {
        "source": {"status_file": STATUS_FILE, "status_branch": STATUS_BRANCH,
                   "status_commits": len(commits), "dev_branch": DEV_BRANCH},
        "run": run_fields(),
        "test_modes": modes,
        "loop_seconds": round(TOTAL, 2),
        "phases": [{"phase": p, "name": phase_merges[p]["name"],
                    "first_claim": phase_first[p].isoformat(),
                    "merged_into_main": phase_merges[p]["time"].isoformat(),
                    "merge_commit": phase_merges[p]["commit"]} for p in RUN_PHASES],
        "tasks": [{"id": tid, "key": tasks[tid]["key"], "phase": tasks[tid]["phase"],
                   "title": "Checkpoint: review and fixes" if tid.startswith("K") else titles.get(tid),
                   "moves": [{"time": e["time"].isoformat(), "commit": e["commit"],
                              "from": e["from"], "to": e["to"], "attempts": e["attempts"],
                              "note": e["note"], "loop_second": e["anim"],
                              "shown_at": e["shown"]} for e in tasks[tid]["events"]]}
                  for tid in order],
        "task_merges": [{"task": m["task"], "phase": m["phase"], "time": m["time"].isoformat(),
                         "commit": m["commit"]}
                        for m in sorted(task_merges, key=lambda m: m["time"])],
        "other_merges": [{"time": m["time"].isoformat(), "commit": m["commit"]}
                         for m in sorted(other_merges, key=lambda m: m["time"])],
        "status_commits": [{k: c[k] for k in ("commit", "time", "subject", "changes")}
                           for c in commits],
    }
    if from_git:
        args.data.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n",
                        encoding="utf-8", newline="\n")

    # Checks.
    root = ET.parse(ASSETS / "run-replay.svg").getroot()
    ns = "{http://www.w3.org/2000/svg}"
    cards = {g.get("id") for g in root.iter(ns + "g") if (g.get("id") or "").startswith("card-")}
    missing = [t for t in order if f"card-{t.replace('.', '-')}" not in cards]
    no_title = [t for t in order if not t.startswith("K") and t not in titles]
    size = (ASSETS / "run-replay.svg").stat().st_size
    print(f"svg {size} bytes, loop {TOTAL:.1f} s, cards {len(cards)} of {len(order)}, "
          f"tasks without K {sum(1 for t in order if not t.startswith('K'))}")
    print("missing cards:", missing or "none", "| no title:", no_title or "none")
    # Each status commit of the run names one task; that task, and only it,
    # must change in the rebuilt file, and in the order of the commits.
    expected = {"claimed": "in_progress", "handed in for the test": "test", "done": "done",
                "rejected": "todo", "released": "todo"}
    mismatch = []
    for commit in commits:
        if (local(commit["time"]) < RUN_START or commit["task"] not in tasks
                or commit["move"] not in expected):
            continue
        changed = [c["id"] for c in commit["changes"]]
        to = [c["to"] for c in commit["changes"]]
        if changed != [commit["task"]] or to[0] != expected.get(commit["move"]):
            mismatch.append((commit["commit"], commit["subject"], commit["changes"]))
    print("commits that disagree with their subject:", mismatch or "none")
    for tid in order:
        moves = ", ".join(f"{e['time']:%H:%M:%S} {e['from']}->{e['to']}"
                          f"{' (attempt ' + str(e['attempts']) + ')' if e['attempts'] else ''}"
                          f" @{e['shown']:.2f}s" for e in tasks[tid]["events"])
        print(f"{tid:4} {moves}")
    return 1 if missing or no_title or mismatch else 0


if __name__ == "__main__":
    sys.exit(main())
