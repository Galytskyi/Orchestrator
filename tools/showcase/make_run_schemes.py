"""Draws the schemes of how the work of a run goes into assets/, from
the steps of skills/run-tasks/SKILL.md (sections 2 to 4) and the rules of the
developer and the tester. Run from the root of the repository:

    python tools/showcase/make_run_schemes.py

    assets/run-by-phases-off.svg   TASKS_RUN_BY_PHASES=off: the tasks go one
                                   after another straight into main, one
                                   review at the end (K-end)
    assets/run-each-task.svg       TASKS_RUN_BY_PHASES=on, TASKS_TEST_EACH_TASK=on
    assets/run-phase-end.svg       TASKS_RUN_BY_PHASES=on, TASKS_TEST_EACH_TASK=off
    assets/run-find.svg            the check of a phase in detail: find names the
                                   task whose merge broke the build of the phase

The page of the orchestrator (ui/new-run.html) shows these files; the
documents may show them too, so a change of the algorithm is drawn here once.
The words are English. Every text is checked against the width of its box
(0.52 x font size per character, 0.57 for bold: Segoe UI); a text
that does not fit is listed and the script fails.
"""

import json
import os
import sys
from xml.sax.saxutils import escape

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "assets")
PAGE_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "ui", "run-schemes.js")
FONT = "'Segoe UI', system-ui, -apple-system, Helvetica, Arial, sans-serif"

W = 820
CX = 330            # the middle of the main column
MAIN_X, MAIN_W = 160, 340
SIDE_X, SIDE_W = 524, 236
SIDE_CX = SIDE_X + SIDE_W // 2
BACK_X = 788        # the line of the attempts that go back
LOOP_X = 120        # the line of "the next task"
FRAME_X = 164       # the frame of the branch of a task, clear of the line of the next task
FRAME_R = BACK_X - 14   # its right side, clear of the boxes and of the line of the attempts
INNER_W = 300       # the boxes in that frame
GAP = 30
PHASE_PAD = 36      # the margin of the line of the next phase

STYLE = """
  .bg { fill: #f6f8fa; stroke: #d0d7de; }
  .band { fill: #ffffff; stroke: #d0d7de; stroke-dasharray: 4 3; }
  .frame { fill: #f3fbf6; stroke: #1a7f5a; stroke-dasharray: 6 4; }
  .ft { fill: #1a7f5a; font-size: 12px; font-weight: 600; }
  .bt { fill: #1f2328; font-size: 13px; font-weight: 600; }
  .box { fill: #ffffff; stroke: #1a7f5a; stroke-width: 1.5; }
  .branch { fill: #dafbe9; stroke: #1a7f5a; stroke-width: 1.5; }
  .check { fill: #ffffff; stroke: #8250df; stroke-width: 1.5; }
  .stop { fill: #ffffff; stroke: #cf222e; stroke-width: 1.5; }
  .t { fill: #1f2328; font-size: 13px; font-weight: 600; }
  .s { fill: #59636e; font-size: 11.5px; }
  .e { fill: none; stroke: #59636e; stroke-width: 1.5; }
  .e.back { stroke: #9a6700; stroke-dasharray: 5 3; }
  .l { fill: #59636e; font-size: 11.5px; }
  .l.yes { fill: #1a7f5a; font-weight: 600; }
  .l.back { fill: #9a6700; }
  .ah { fill: #59636e; } .ah.back { fill: #9a6700; }
"""

problems = []


def width(text, size, bold):
    return len(text) * size * (0.57 if bold else 0.52)


class Scheme:
    def __init__(self, name, pad=0):
        self.name = name
        self.pad = pad       # a margin on the left, for the line of the next phase
        self.parts = []      # drawn in order: bands first, then edges, then nodes
        self.bands = []
        self.frames = []
        self.edges = []
        self.nodes = []

    def node(self, kind, x, y, w, lines, h=None):
        if h is None:
            h = 64 if kind == "decision" else 14 + 16 * len(lines)
        n = {"kind": kind, "x": x, "y": y, "w": w, "h": h, "lines": lines,
             "cx": x + w / 2, "cy": y + h / 2, "bottom": y + h, "right": x + w}
        room = w * (0.66 if kind == "decision" else 1) - 14
        for i, line in enumerate(lines):
            bold = i == 0
            if width(line, 13 if bold else 11.5, bold) > room:
                problems.append(f"{self.name}: '{line}' does not fit its box ({kind}, {w})")
        self.nodes.append(n)
        return n

    def band(self, y, h, title, tx=22):
        self.bands.append((y, h, title, tx))

    def frame(self, y, h, title, x=FRAME_X, r=FRAME_R):
        """The frame of a branch; `title` is a line or a list of lines, at its top right."""
        self.frames.append((y, h, [title] if isinstance(title, str) else title, x, r))

    def edge(self, points, kind="", label=None, at=None, anchor="start", join=False):
        self.edges.append((points, kind, label, at, anchor, join))

    def svg(self, height):
        full = W + self.pad
        out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {full} {height}" width="{full}" height="{height}" '
               f'font-family="{FONT}">',
               f"<style>{STYLE}</style>",
               '<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
               '<path class="ah" d="M0,0 L10,5 L0,10 z"/></marker>'
               '<marker id="ahb" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
               '<path class="ah back" d="M0,0 L10,5 L0,10 z"/></marker></defs>',
               f'<rect class="bg" x="0.5" y="0.5" width="{full - 1}" height="{height - 1}" rx="10"/>',
               f'<g transform="translate({self.pad},0)">']
        for y, h, title, tx in self.bands:
            out.append(f'<rect class="band" x="8" y="{y}" width="{W - 16}" height="{h}" rx="10"/>')
            out.append(f'<text class="bt" x="{tx}" y="{y + 22}">{escape(title)}</text>')
        for y, h, title, x, r in self.frames:
            out.append(f'<rect class="frame" x="{x}" y="{y}" width="{r - x}" height="{h}" rx="10"/>')
            for i, line in enumerate(title):
                out.append(f'<text class="ft" x="{r - 10}" y="{y + 18 + i * 14}" text-anchor="end">{escape(line)}</text>')
        for points, kind, label, at, anchor, join in self.edges:
            if points:
                d = " ".join(f"{'L' if i else 'M'}{x},{y}" for i, (x, y) in enumerate(points))
                marker = "" if join else f' marker-end="url(#{"ahb" if kind == "back" else "ah"})"'
                out.append(f'<path class="e{" back" if kind == "back" else ""}" d="{d}"{marker}/>')
            if label:
                for i, line in enumerate([label] if isinstance(label, str) else label):
                    out.append(f'<text class="l {kind}" x="{at[0]}" y="{at[1] + i * 14}" text-anchor="{anchor}">'
                               f"{escape(line)}</text>")
        for n in self.nodes:
            x, y, w, h = n["x"], n["y"], n["w"], n["h"]
            if n["kind"] == "decision":
                cx, cy = n["cx"], n["cy"]
                out.append(f'<polygon class="check" points="{cx},{y} {x + w},{cy} {cx},{y + h} {x},{cy}"/>')
            else:
                out.append(f'<rect class="{n["kind"]}" x="{x}" y="{y}" width="{w}" height="{h}" rx="8"/>')
            first = n["cy"] - (len(n["lines"]) - 1) * 8 + 4
            for i, line in enumerate(n["lines"]):
                out.append(f'<text class="{"t" if i == 0 else "s"}" x="{n["cx"]}" y="{first + i * 16}" '
                           f'text-anchor="middle">{escape(line)}</text>')
        out.append("</g></svg>")
        if height > 2000:
            problems.append(f"{self.name}: too tall")
        return "\n".join(out) + "\n"


def down(s, a, b, kind="", label=None):
    """An arrow from the bottom of a to the top of b, in the main column."""
    s.edge([(a["cx"], a["bottom"]), (b["cx"], b["y"])], kind, label,
           (a["cx"] + 10, (a["bottom"] + b["y"]) / 2 + 4) if label else None)


def side(s, decision, lines, kind="stop"):
    """The box on the right of a decision, at its height, for its "no"."""
    h = 14 + 16 * len(lines)
    box = s.node(kind, SIDE_X, decision["cy"] - h / 2, SIDE_W, lines)
    s.edge([(decision["right"], decision["cy"]), (SIDE_X, decision["cy"])], "", "no",
           (decision["right"] + 10, decision["cy"] - 7))
    return box


def back(s, boxes, target, label, label_y):
    """The attempts that go back: each box joins the line on the right, which
    ends at the right side of the target."""
    lowest = max(boxes, key=lambda b: b["cy"])
    for b in boxes:
        if b is not lowest:
            s.edge([(b["right"], b["cy"]), (BACK_X, b["cy"])], "back", join=True)
    s.edge([(lowest["right"], lowest["cy"]), (BACK_X, lowest["cy"]), (BACK_X, target["cy"]),
            (target["right"], target["cy"])], "back", label, (FRAME_R - 6, label_y), "end")


def main_node(s, kind, y, lines, w=MAIN_W):
    return s.node(kind, CX - w / 2, y, w, lines)


def decision(s, y, lines, w=250):
    return s.node("decision", CX - w / 2, y, w, lines)


def tasks_part(s, y, target, build):
    """The tasks of a phase, or of the whole plan, one after another. Each
    task has its branch task N from `target`: the developer writes the code
    in it, with no build and no tests; with `build` (TASKS_TEST_EACH_TASK=on)
    the tester builds and tests it in the same branch, else the tester checks
    the whole phase at its end. Then the branch is merged into `target`."""
    take = main_node(s, "box", y, ["orchestrator agent", "takes task card N", "and hands it to the developer agent"])
    frame_y = take["bottom"] + 18
    dev = main_node(s, "box", frame_y + 34, ["developer agent", "writes the code of task N and commits"], w=INNER_W)
    down(s, take, dev)
    made = decision(s, dev["bottom"] + GAP, ["is the code", "committed?"])
    down(s, dev, made)
    returns = [side(s, made, ["no: the task goes back", "to its developer agent"])]
    last = made
    if build:
        tester = main_node(s, "check", made["bottom"] + GAP, ["tester agent", "builds task N, runs the tests"], w=INNER_W)
        down(s, made, tester, "yes", "yes")
        last = decision(s, tester["bottom"] + GAP, ["tested OK?"])
        down(s, tester, last)
        returns.append(side(s, last, ["no: the task goes back", "to its developer agent"]))
    s.frame(frame_y, last["bottom"] + 14 - frame_y, f"the branch task N, from {target}")
    merge = main_node(s, "box", last["bottom"] + 14 + GAP, ["orchestrator agent", f"merges task N into {target}"])
    down(s, last, merge, "yes", "yes")
    merged = decision(s, merge["bottom"] + GAP, ["no conflict?"])
    down(s, merge, merged)
    returns.append(side(s, merged, ["no: the merge is undone,", "the task goes back"]))
    more = decision(s, merged["bottom"] + GAP, ["are there more tasks", "in this phase?" if target != "main" else "to take?"])
    down(s, merged, more, "yes", "yes")
    s.edge([(more["x"], more["cy"]), (LOOP_X, more["cy"]), (LOOP_X, take["cy"]), (take["x"], take["cy"])],
           "yes", ["yes:", "the next task"], (LOOP_X - 8, (take["cy"] + more["cy"]) / 2), "end")
    return take, dev, returns, more


def attempts_label():
    return ["the next attempt;", "2 attempts per task:", "after the last failure", "the task is blocked,", "the reason goes", "to problems.md"]


def fixes_part(s, important, target, no_label, blocked_lines):
    """Under the question of the important findings, as the tasks above: yes
    goes down into the branch of the fixes from `target`; the developer
    commits in it, the tester builds it and runs every test; a failure goes
    back to the developer while attempts are left, else the checkpoint is
    blocked. No goes on the left straight to the merge: the last check closes
    the checkpoint, with no second full run. Returns the merge and the bottom."""
    frame_y = important["bottom"] + 18
    dev = main_node(s, "box", frame_y + 34, ["developer agent", "writes the fixes and commits"], w=INNER_W)
    down(s, important, dev, "yes", "yes")
    tester = main_node(s, "check", dev["bottom"] + GAP,
                       ["tester agent", "builds the fixes, runs all the tests,", "checks every card"], w=INNER_W)
    down(s, dev, tester)
    tested = decision(s, tester["bottom"] + GAP, ["tested OK?"])
    down(s, tester, tested)
    left = s.node("decision", SIDE_CX - 80, tested["y"], 160, ["attempts", "left?"])
    s.edge([(tested["right"], tested["cy"]), (left["x"], left["cy"])], "", "no", (tested["right"] + 10, tested["cy"] - 7))
    s.edge([(left["right"], left["cy"]), (BACK_X, left["cy"]), (BACK_X, dev["cy"]), (dev["right"], dev["cy"])],
           "back", ["the next attempt;", "2 attempts for the fixes:", "after the last failure", "the checkpoint is blocked,", "the reason goes", "to problems.md"], (FRAME_R - 6, dev["cy"] + 34), "end")
    at = (left["right"] + 8, left["cy"] - 7)
    s.edge([at, at], "back", "yes", at, join=True)    # the attempts left go back
    s.frame(frame_y, tested["bottom"] + 14 - frame_y, f"the branch of the fixes, from {target}")
    merge = main_node(s, "box", tested["bottom"] + 14 + GAP, ["orchestrator agent", f"merges the fixes into {target}"])
    down(s, tested, merge, "yes", "yes")
    stop = s.node("stop", SIDE_X, merge["y"], SIDE_W, blocked_lines)
    s.edge([(SIDE_CX, left["bottom"]), (SIDE_CX, stop["y"])], "", "no", (SIDE_CX + 10, left["bottom"] + 30))
    if target != "main":
        # the phase goes into main after the fixes, or at once when there were none
        last = main_node(s, "box", merge["bottom"] + GAP, ["orchestrator agent", f"merges {target} into main"])
        down(s, merge, last)
        s.edge([(important["x"], important["cy"]), (LOOP_X, important["cy"]), (LOOP_X, last["cy"]), (last["x"], last["cy"])],
               "", "no", (important["x"] - 8, important["cy"] - 7), "end")
    else:
        # no fixes: nothing to merge, the line joins the way to the end
        last, join_y = merge, merge["bottom"] + 14
        s.edge([(important["x"], important["cy"]), (LOOP_X, important["cy"]), (LOOP_X, join_y), (CX, join_y)],
               "", "no", (important["x"] - 8, important["cy"] - 7), "end", join=True)
    at = (LOOP_X - 8, important["cy"] + 22)
    s.edge([at, at], "", no_label, at, "end", join=True)    # what "no" means, beside the line
    return last, max(last["bottom"] + (14 if last is merge else 0), stop["bottom"])


def next_phase(s, merge, make, bottom):
    """After the checkpoint: the next phase starts from the same step, or
    every phase is in main and the run ends with its report."""
    more = decision(s, bottom + 40, ["are there more", "phases?"])
    down(s, merge, more)
    x = -s.pad / 2
    s.edge([(more["x"], more["cy"]), (x, more["cy"]), (x, make["cy"]), (make["x"], make["cy"])],
           "yes", "yes: the next phase", (more["x"] - 8, more["cy"] - 7), "end")
    end = main_node(s, "branch", more["bottom"] + GAP, ["main", "every phase is in main; the report is written"])
    down(s, more, end, "", "no")
    return end


def into_checkpoint(s, top, node, label):
    """The arrow from the last question of the tasks into the checkpoint, its
    label in the gap between the two bands."""
    s.edge([(top["cx"], top["bottom"]), (node["cx"], node["y"])], top.get("next_kind", ""), label,
           (top["cx"] + 10, top.get("label_y", top["bottom"] + 32)))


def checkpoint_part(s, y, reviewer_top, target, review_lines, no_label, blocked_lines):
    """The checkpoint with its own review (TASKS_TEST_EACH_TASK=on, or the
    review at the end): section 4. The reviewer reads; important findings go
    to a developer in the branch of the fixes, and the tester checks that
    branch; with none the checkpoint is closed by the tester of the last
    task, with no second full run."""
    reviewer = main_node(s, "check", y, review_lines)
    into_checkpoint(s, reviewer_top, reviewer, reviewer_top.get("next_label"))
    important = decision(s, reviewer["bottom"] + GAP, ["important findings", "of the reviewer?"], w=270)
    down(s, reviewer, important)
    return fixes_part(s, important, target, no_label, blocked_lines)


def scheme_off():
    """TASKS_RUN_BY_PHASES=off: sections 2 and 3 in mode task with <target> =
    <run>; section 4 with the single review K-end (add_reviews: phases_as_one)."""
    s = Scheme("run-by-phases-off")
    start = main_node(s, "branch", 12, ["main"])
    band_y = start["bottom"] + 22
    take, dev, returns, more = tasks_part(s, band_y + 40, "main", build=True)
    down(s, start, take)
    back(s, returns, dev, attempts_label(), returns[0]["bottom"] + 24)
    s.band(band_y, more["bottom"] + 16 - band_y, "the tasks, one after another")
    review_y = more["bottom"] + 40
    more["next_label"] = "no: all the tasks are done"
    merge, bottom = checkpoint_part(
        s, review_y + 40, more, "main",
        ["reviewer agent", "reads the commits of all the tasks;", "the minor findings go to problems.md"],
        ["closed by", "the check of", "the last task;", "no second", "full run"],
        ["the checkpoint is blocked", "its fixes do not go into main;", "a person decides"])
    s.band(review_y, bottom + 16 - review_y, "the checkpoint at the end")
    end = main_node(s, "branch", bottom + 40, ["main", "every task is in main; the report is written"])
    down(s, merge, end)
    return s.svg(int(end["bottom"] + 14))


def scheme_each_task():
    """TASKS_RUN_BY_PHASES=on, TASKS_TEST_EACH_TASK=on: section 2 step 3 (the
    phase starts), section 3 mode task, section 4, "Close a phase"."""
    s = Scheme("run-each-task", PHASE_PAD)
    start = main_node(s, "branch", 12, ["main"], w=200)
    make = main_node(s, "box", start["bottom"] + GAP, ["orchestrator agent", "makes main-phase-N from main"])
    down(s, start, make, "", "phase N starts")
    band_y = make["bottom"] + 22
    take, dev, returns, more = tasks_part(s, band_y + 40, "main-phase-N", build=True)
    down(s, make, take)
    back(s, returns, dev, attempts_label(), returns[0]["bottom"] + 24)
    s.band(band_y, more["bottom"] + 16 - band_y, "the tasks of phase N")
    review_y = more["bottom"] + 40
    more["next_label"] = "no: all the tasks of the phase are done"
    merge, bottom = checkpoint_part(
        s, review_y + 40, more, "main-phase-N",
        ["reviewer agent", "reads every commit of the phase;", "the minor findings go to problems.md"],
        ["closed by", "the check of", "the last task;", "no second", "full run"],
        ["the checkpoint is blocked", "main-phase-N does not go into main;", "a person decides"])
    s.band(review_y, bottom + 16 - review_y, "the checkpoint of phase N")
    end = next_phase(s, merge, make, bottom)
    return s.svg(int(end["bottom"] + 14))


def scheme_phase_end():
    """TASKS_RUN_BY_PHASES=on, TASKS_TEST_EACH_TASK=off: section 3 mode phase
    (merge with no build, the check of a phase, find, rounds), section 4
    (the review after the check; no second run without fixes: phase_check_closes),
    "Close a phase"."""
    s = Scheme("run-phase-end", PHASE_PAD)
    start = main_node(s, "branch", 12, ["main"], w=200)
    make = main_node(s, "box", start["bottom"] + GAP, ["orchestrator agent", "makes main-phase-N from main"])
    down(s, start, make, "", "phase N starts")
    band_y = make["bottom"] + 22
    take, dev, returns, more = tasks_part(s, band_y + 40, "main-phase-N", build=False)
    down(s, make, take)
    # All the tasks are merged: the tester checks the whole phase once.
    tester = main_node(s, "check", more["bottom"] + GAP + 16,
                       ["tester agent", "builds main-phase-N once, runs all the tests,", "checks every card"])
    s.edge([(CX, more["bottom"]), (CX, tester["y"])], "", "no: every task of the phase is merged", (CX + 10, more["bottom"] + 20))
    passed = decision(s, tester["bottom"] + GAP, ["tested OK?"])
    down(s, tester, passed)
    returns.append(side(s, passed, ["no: the failed tasks go back", "if the build fails, find builds", "after each merge and names",
                                    "the task that broke it;", "then the next round"]))
    back(s, returns, dev, attempts_label(), returns[1]["bottom"] + 28)
    band_bottom = max(passed["bottom"], returns[-1]["bottom"]) + 12
    s.band(band_y, band_bottom - band_y, "the tasks of phase N")
    # The checkpoint: the reviewer reads the code the check accepted; with no important
    # finding nothing changed since that check, so it closes the checkpoint.
    review_y = band_bottom + 24
    passed["label_y"] = band_bottom + 16    # in the gap between the two bands
    passed["next_label"] = "yes: all the tasks of the phase are done"
    passed["next_kind"] = "yes"
    merge, bottom = checkpoint_part(
        s, review_y + 40, passed, "main-phase-N",
        ["reviewer agent", "reads every commit of the phase;", "the minor findings go to problems.md"],
        ["closed by", "the check", "of the phase;", "no second", "full run"],
        ["the checkpoint is blocked", "main-phase-N does not go into main;", "a person decides"])
    s.band(review_y, bottom + 16 - review_y, "the checkpoint of phase N")
    end = next_phase(s, merge, make, bottom)
    return s.svg(int(end["bottom"] + 14))


def scheme_find():
    """The check of a phase in detail (section 3, mode phase, step 3): the
    tester builds the branch of the phase once; when the build or the tests
    fail, find takes the tasks of the phase one by one, in the order they
    were merged, builds the phase with them and names the first task after
    which the check fails. That task goes back to its developer; the others
    wait in the test with no attempt spent; the next round checks what waits
    in the test. The rare case of a phase that fails with none of its tasks
    is a note."""
    s = Scheme("run-find")
    left_x = 70         # the line of the next round
    inner_x = 150       # the line of the next task, inside the frame of the search
    start = main_node(s, "branch", 12, ["main-phase-N", "every task of phase N is merged and waits in the test"])
    band_y = start["bottom"] + 22
    tester = main_node(s, "check", band_y + 40,
                       ["tester agent", "builds main-phase-N once, runs all the tests,", "checks the card of every task in the test"])
    down(s, start, tester)
    passed = decision(s, tester["bottom"] + GAP, ["did the build and", "the tests pass?"])
    down(s, tester, passed)
    verdicts = s.node("box", SIDE_X, passed["cy"] - 39, SIDE_W,
                      ["every card has its verdict", "done: the task is done;", "not done: the task goes back", "to its developer agent"])
    s.edge([(passed["right"], passed["cy"]), (SIDE_X, passed["cy"])], "yes", "yes", (passed["right"] + 10, passed["cy"] - 7))
    # the search, in a frame of its own
    frame_x = 130
    frame_y = passed["bottom"] + 18
    look = main_node(s, "box", frame_y + 34,
                     ["orchestrator agent", "looks for the task that broke it:", "takes the tasks of phase N one by one,",
                      "in the order they were merged"], w=INNER_W)
    s.edge([(CX, passed["bottom"]), (CX, look["y"])], "", "no", (CX + 10, passed["bottom"] + 12))
    s.edge([], "", ["when phase N cannot pass with", "none of its tasks (the first", "phase), it goes on until it passes"],
           (SIDE_X, look["y"] + 30))
    build = main_node(s, "check", look["bottom"] + GAP,
                      ["builds phase N with the next task", "first with task 1 only, then with", "tasks 1 and 2, and so on;",
                       "runs the tests"], w=INNER_W)
    down(s, look, build)
    task_ok = decision(s, build["bottom"] + GAP, ["did it pass?"])
    down(s, build, task_ok)
    found = side(s, task_ok, ["this task broke it", "it goes back to its developer agent;",
                              "the other tasks wait in the test", "with no attempt spent"], kind="box")
    more = decision(s, task_ok["bottom"] + GAP, ["are there more", "tasks?"])
    down(s, task_ok, more, "yes", "yes")
    s.edge([(more["x"], more["cy"]), (inner_x, more["cy"]), (inner_x, build["cy"]), (build["x"], build["cy"])],
           "yes", ["yes:", "the next task"], (inner_x + 8, build["bottom"] + 13))
    repeat = main_node(s, "box", more["bottom"] + GAP, ["nothing is broken", "the failure does not repeat;",
                                                        "the tester checks again"], w=INNER_W)
    down(s, more, repeat, "", "no")
    frame_bottom = repeat["bottom"] + 14
    s.frame(frame_y, frame_bottom - frame_y, "the search for the task that broke it", x=frame_x)
    # the developer fixes what went back; then the next round
    join_y = frame_bottom + 20
    dev = main_node(s, "box", join_y + 50,
                    ["developer agent", "fixes each task that went back:", "the next attempt; then the task", "waits in the test again"])
    s.edge([(verdicts["right"], verdicts["cy"]), (BACK_X, verdicts["cy"]), (BACK_X, dev["cy"] + 10),
            (dev["right"], dev["cy"] + 10)],
           "back")
    s.edge([], "back", attempts_label(), (dev["right"] + 12, dev["cy"] - 10 - 10 - 14 * (len(attempts_label()) - 1)))
    s.edge([(found["cx"], found["bottom"]), (found["cx"], dev["cy"] - 10), (dev["right"], dev["cy"] - 10)], "back")
    s.edge([(repeat["x"], repeat["cy"]), (left_x, repeat["cy"])], join=True)
    wait = decision(s, dev["bottom"] + GAP, ["does a task of phase N", "wait in the test?"], w=280)
    down(s, dev, wait)
    s.edge([(wait["x"], wait["cy"]), (left_x, wait["cy"]), (left_x, tester["cy"]), (tester["x"], tester["cy"])],
           "yes", "yes: the next round", (left_x + 8, wait["cy"] - 7))
    band_bottom = wait["bottom"] + 16
    s.band(band_y, band_bottom - band_y, "the check of phase N, round by round")
    end = main_node(s, "branch", band_bottom + 24, ["every task of phase N is done", "the checkpoint of the phase starts"])
    down(s, wait, end, "", "no")
    return s.svg(int(end["bottom"] + 14))


def scheme_branches():
    """The branches of a run with phases: the run branch, a branch for each
    phase from it, a branch for each task from the branch of its phase; the
    branch of a phase is merged into the run branch only when its checkpoint
    passes, and then the next phase starts."""
    s = Scheme("run-branches")
    run = main_node(s, "branch", 12, ["main", "the branch the run starts on"], w=260)
    phase = main_node(s, "branch", run["bottom"] + 70, ["main-phase-N", "the branch of phase N, from main"], w=260)
    s.edge([(CX, run["bottom"]), (CX, phase["y"])], "", "phase N starts", (CX + 10, run["bottom"] + 40))
    task = s.node("branch", 610, phase["cy"] - 37, 160, ["task N", "the branch of one task,", "from main-phase-N"])
    s.edge([(phase["right"], phase["cy"] - 12), (task["x"], phase["cy"] - 12)], "", "a branch for each task",
           (phase["right"] + 12, phase["cy"] - 20))
    s.edge([(task["x"], phase["cy"] + 12), (phase["right"], phase["cy"] + 12)], "", ["merged back", "after its check"],
           (phase["right"] + 12, phase["cy"] + 30))
    check = main_node(s, "check", phase["bottom"] + 80, ["the checkpoint of phase N", "review, fixes, the full test"], w=260)
    s.edge([(CX, phase["bottom"]), (CX, check["y"])], "", "every task of phase N is merged", (CX + 10, phase["bottom"] + 44))
    s.edge([(check["right"], check["cy"]), (BACK_X, check["cy"]), (BACK_X, run["cy"]), (run["right"], run["cy"])], "yes",
           ["passed: main-phase-N is merged", "into main, the next phase starts"], (BACK_X - 8, check["cy"] - 22), "end")
    return s.svg(int(check["bottom"] + 14))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    pictures = {"run-by-phases-off.svg": scheme_off(), "run-each-task.svg": scheme_each_task(),
                "run-phase-end.svg": scheme_phase_end(), "run-find.svg": scheme_find(),
                "run-branches.svg": scheme_branches()}
    if problems:
        print("\n".join(problems))
        sys.exit(1)
    for name, svg in pictures.items():
        with open(os.path.join(OUT, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(svg)
    # The same pictures for the page of the orchestrator: it puts them into the page itself,
    # so that the branch typed there replaces "main" and the text can be copied.
    with open(PAGE_SCRIPT, "w", encoding="utf-8", newline="\n") as f:
        f.write("// Made by tools/showcase/make_run_schemes.py from the same drawing as assets/run-*.svg; do not edit.\n")
        f.write("const RUN_SCHEMES = " + json.dumps(pictures, ensure_ascii=False, indent=1) + ";\n")
    print("ok")


if __name__ == "__main__":
    main()
