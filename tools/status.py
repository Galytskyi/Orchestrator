"""Status file of the tasks that agents carry out, and the commands that change it.

The status file is the one place that says, for every task of a phase, who
works on it and how far it has come. Agents read the status from this file,
never from their memory. The file is `docs/results/status.json` in the
planning repository, with the reports of the runs (`docs/work/tasks/status.json` in a clone made before
the documents of the plan moved, which has only that folder); its copy on the server, a bare git repository in a
local folder, is the one that counts. Every change is a commit pushed to the
server, so the history of the statuses is the git log of the file.

How a change works, so that two developers never get the same task:

    fetch the server -> read the file -> check the rule -> write, commit
          ^                                                     |
          |                                                   push
          |                                                     |
          +---- push refused: drop the own commit, read again --+

The developer that pushes first wins. The other one drops its commit, reads
the file again and now sees the task taken. Each developer runs the script
on its own clone of the planning repository, so the dropped commit is
always one the script made a moment ago in that clone.

Statuses and the moves between them:

    todo -> in_progress      claim: all dependencies are done; the owner,
                             the place of the work and the time are written
    in_progress -> todo      release; with --failed one attempt is counted
    in_progress -> todo      hung: no sign of movement for a long time,
                             so the lease ran out; one attempt is counted;
                             never once the report of its developer is there
    in_progress -> blocked   stuck: the agent fails with the same error
                             again and again; seen by renew
    failed attempts reach the limit -> blocked, with the reason
    in_progress -> test      test: the work is handed in; the tester checks it
    test -> todo             reject: the tester did not accept, one attempt
                             is counted
    test -> done             done: dependencies done, the tester log
                             accepts the task: its last line is "Verdict:
                             done", or, in the log of the check of a whole
                             phase, it has the line "Verdict <id>: done"
                             and no line "Verdict: done" (see "The tester
                             log" below); never set by the developer; a
                             checkpoint also needs every other task of its
                             phase done and checked by the tester
    any but done -> blocked  block: with the reason

Every command that changes the file first returns to the queue each task
whose lease ran out, so a task of a developer that is gone never stays taken.
A lease measures no time of work: it runs out only when nothing moved in
the working folder of the task, and in the journal of its agent, for the
time the limits below name (HUNG_MINUTES). A task that works for hours is
renewed for hours.

When the tester checks the work is set by the switch TASKS_TEST_EACH_TASK,
"on" or "off"; the status file names the two modes "task" and "phase".
Without the switch: "off" (mode phase) when the tasks run by phases (see
branches_of_phases), "on" (mode task) otherwise.

    on, task    the tester checks
           each task as soon as it is handed in; a task that depends on it
           waits until it is done, and a task in the test still holds its
           files, since its work is not merged yet
    off, phase  the work of a task is merged when it is handed in, and a task
           of the same phase that depends on it may start while it waits in
           the test; at the end of the phase, before its checkpoint, one
           check of the tester covers every task in the test, with a
           verdict for each card: `done` or `reject`

The tester log is a Markdown file that the tester writes; its lines of
the result stand alone, with no Markdown around them. The log of one task
(also of a checkpoint) has the line "Build: passed" or "Build: failed" and
ends with two lines:

    Reason: <the first failing item, or "all items hold">
    Verdict: done                     (or "Verdict: not done")

The log of the check of a phase has "Build: ...", for each card the lines
"Reason <id>: ..." and "Verdict <id>: done" (or "not done"), and the line
"Phase verdict: done" (or "not done"); it never has "Verdict: done"
without an id, which would read as a verdict on every card. Lines "Not
verified: ..." (in the log of a phase "Not verified <id>: ...") name what
needs the Linux host or a browser. `read_tester_log` reads these lines;
the hook that stops the tester reads the log with it too and keeps the
tester working until the log is complete.

Where the work of a task is merged is set by the switch
TASKS_RUN_BY_PHASES: "on" merges it into the branch of its phase, which
reaches the run branch only after the phase is checked; "off" merges it
straight into the run branch. Without the switch it is "on" when the cards
hold at least one phase. The command `branch` names the branch.

A checkpoint always waits until every task it depends on is done, and the
phase check passes only when every task is done, in both modes. The first
claim of a phase writes its mode to the file, and a later call with
another mode is refused until the phase is finished or reset: the rules of
a phase do not change in the middle of it.
Every task that becomes blocked is also written to the problems file, a
Markdown list that a person reads after the run: at the top what stopped
and waits for a person, under "Later" the minor findings. The file lives
next to the status file in the clone and goes into the same commit, so the
branch of the run holds it.

Commands:

    init --phase P [P ...] [--done ID ...] [--commit]
                                      add the tasks of the phases from the
                                      cards, with the tasks of other phases
                                      they depend on
    init --all [--commit]             the same for every phase of the cards
                                      that is not finished in the file
    index --from FILE [--commit]      keep where each task starts and ends,
                                      as the agent task-finder found it, with
                                      the hash of each task
    index --check                     "fresh" or "changed": did the files of
                                      the tasks change since the index
    ready [--phase P]                 list the tasks that can be taken now
    phases                            the phases of the cards in their order,
                                      each with its state: finished, open
                                      or waiting
    next [--phase P] [--max N]        the tasks to start now, at most N
                                      (2 by default) that touch no common
                                      file apart from the shared documents
    claim ID --owner WHO [--workspace WHERE] [--logs FOLDER] [--lease-seconds N]
                                      take a task; prints the number of
                                      this take, which names its logs, and
                                      with --logs the report of its developer
    renew ID --owner WHO [--journal PATH]
                                      look at the signs of movement of a
                                      task in progress: renew its lease,
                                      or block it when it is stuck
    release ID --owner WHO [--failed] [--reason TEXT]
                                      back to todo; --failed counts one
                                      attempt and needs a reason
    expire                            release every task whose lease ran out
                                      and that shows no movement
    test ID --owner WHO               hand the work in for the tester
    to-test [--phase P]               the tasks that wait for the tester
    reject ID --reason TEXT           the tester did not accept: back to todo,
                                      one attempt counted
    problem ID --text TEXT [--later]  add a line about the task to the
                                      problems file; the status stays;
                                      --text may be given several times:
                                      all the lines go in one commit
    block ID --reason TEXT            stop the task until a person decides
    done ID --tester-log PATH         accept the task after the tester
    times [--phase P]                 start, finish and length of each task
    shared FILE [FILE ...]            whether every file is one of the
                                      shared documents of tasks.md, such as
                                      the files of a merge conflict:
                                      "shared", or "not shared: <files>"
    card ID                           where the text of the task is, and
                                      the text
    slug MARKER                       the name of a task in the names of
                                      branches, logs and files
    branch ID                         the branch the work of the task is
                                      merged into: the run branch, or the
                                      branch of its phase ("main-phase-1")
    reset --phase P [--force]         start a phase again; a phase other
                                      than "practice" needs --force
    jira [--apply]                    show what the tracker (Jira) lacks to
                                      repeat the plan, changing nothing;
                                      --apply opens, changes and closes the
                                      issues and keeps their keys (see the
                                      section on the issues opened by the
                                      orchestrator)
    key ID                            the key of a task in the tracker, or an
                                      empty line

`init`, `index`, `ready`, `phases`, `times`, `shared`, `card` and `branch` only read the planning
repository, or write the file without a commit; by default they use the
planning folder that `orchestrator.json` of the product names (`plan`).
Every other command, and `init` and
`index` with --commit, commits and pushes, and needs its own clone, given with
--repo or the environment variable TASKS_STATUS_REPO.
The problems file is given with --problems or the environment variable
TASKS_PROBLEMS_FILE; by default it is `<results>/<run>/problems.md` of the
clone (`docs/results/<branch>/problems.md`, with the reports of the run),
and for a command that only reads, of that planning folder.

A tracker is optional: it only mirrors the statuses, and without it the
script does all the same. The mirror in Jira lives in `jira.py` next to
this script and is loaded only with TASKS_USE_JIRA=on; see there.
TASKS_USE_GITHUB and ly "off" in this version.

Where the work of a task is built and tested, and whose results decide
that it is done, are set apart:

    TASKS_BUILD_LOCAL   on (the default) or off: build and test on this machine
    TASKS_BUILD_GITHUB  on or off (the default): build and test in GitHub
                        Actions; needs TASKS_USE_GITHUB=on
    TASKS_TEST_RESULTS_FROM  the places whose results decide, separated by
                        commas: local, github; "local" by default

A place that builds but is not in TASKS_TEST_RESULTS_FROM only gives a hint. No
place building, or results taken from a place that does not build, stops
the script before it reads or changes anything.

Run with Python and only its standard library, without the bytecode
cache:

    PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/status.py ready
    PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/status.py --repo <clone> next

Exit codes:

    0  done
    1  git, the server or the status file failed
    2  wrong call: unknown command, option or task
    3  the task is taken by another owner, or the owner does not match
    4  the move is not allowed: dependencies not done, wrong status,
       done without a tester log that accepts the task, a checkpoint
       of a phase that is not finished
"""

import argparse
import datetime
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# The settings of the product, `product.py` next to this script; also when
# the script is loaded as a module from another folder (by a hook).
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import product  # noqa: E402

# Where the files live inside the planning repository.
TASKS_FOLDER = Path("docs") / "tasks"
# The status file is the orchestrator's own: it lives with the reports of
# the runs, out of the folder of the tasks, which holds only what a person
# writes. Its place is fixed, whatever folder of reports the product names.
STATUS_NAME = "status.json"
STATUS_FILE = Path("docs") / "results" / STATUS_NAME
TASKS_FILE = TASKS_FOLDER / "tasks.md"
# The problems file of an older version, next to the status file; now it
# lives with the reports of its run (problems_in).
PROBLEMS_FILE = TASKS_FOLDER / "problems.md"
PROBLEMS_NAME = "problems.md"
# The folder of the tasks before the documents of the plan moved out of
# docs/work. A clone of a run started before the move has only this one,
# and its files stay there, so that its data is still read (in_tasks_folder).
OLD_TASKS_FOLDER = Path("docs") / "work" / "tasks"
# Besides tasks.md, a phase may keep its cards in its own description,
# `phase-<name>.md` next to it.
PHASE_FILES = "phase-*.md"

# Version of the format of the status file. A reader refuses a file of
# another version instead of guessing what its fields mean. Version 2 adds
# the files of a task, the place of the work and the time of the last claim.
# A field added later in the same version is filled in when a file lacks it
# (LATER_FIELDS), so a file written before it is still read.
FORMAT_VERSION = 3
# The versions of the file that are read: version 2 kept the tasks in a list,
# without the hashes of their text; they get their hashes at the next init.
READ_VERSIONS = (2, 3)

# How a task in progress is watched. A task fails by what its developer does,
# never by the clock: nobody knows in advance how long a task takes, and the
# expected time of its card serves only the summary of where the planning
# was wrong. These are all the limits, in one place.
#
# A sign of movement is a change of a file in the working folder of the
# task (code, a build, a log), a new commit there, or a new step in the
# journal of the agent. A step is a tool call and its result; a call that
# repeats the step before it exactly (the same command, the same answer,
# as in a wait for a build that never ends) is no sign.
#
#   hung   no sign of movement for HUNG_MINUTES: the lease runs out, and
#          the task goes back to the queue as a failed attempt, so the
#          next attempt starts it again
#   stuck  of the last STUCK_WINDOW steps in the journal of the agent,
#          STUCK_REPEATS or more failed with the same error: the task is
#          blocked with that error, since a new attempt would repeat it
#   back   the report of the developer of the current take is there (the claim
#          names it with --logs): the developer is done, and the task waits
#          for the orchestrator to merge and check it; it is never hung,
#          however long that takes, since nothing of the developer can move
#
# The lease of a task is the moment of its last sign of movement plus
# HUNG_MINUTES; the orchestrator renews it at every look at the task.
HUNG_MINUTES = 20
STUCK_REPEATS = 5
STUCK_WINDOW = 10
DEFAULT_LEASE_SECONDS = HUNG_MINUTES * 60

# After this many failed attempts the task is blocked and a person decides:
# TASKS_ATTEMPTS_PER_TASK, a whole number from 1 to 9, or MAX_ATTEMPTS
# when it is not set.
MAX_ATTEMPTS = 2
ATTEMPTS_VARIABLE = "TASKS_ATTEMPTS_PER_TASK"

# How many tasks run at the same time by default: two builds of Visual
# Studio 2019 fit on the machine.
DEFAULT_PARALLEL = 2

# How many times a change is tried again when another developer pushed first.
# Each try reads the file anew, so a lost race usually ends on the second
# try with "taken".
PUSH_TRIES = 5

# The remote that is the server, and the environment variables with the
# clone that the commands change and with the problems file.
REMOTE = "origin"
REPO_ENVIRONMENT_VARIABLE = "TASKS_STATUS_REPO"
PROBLEMS_ENVIRONMENT_VARIABLE = "TASKS_PROBLEMS_FILE"



def default_repo():
    """The planning repository for the commands that only read: the folder
    `plan` of the settings of the product, `orchestrator.json`."""
    try:
        return product.load().require_plan()
    except product.ProductError as error:
        raise StatusError(EXIT_USAGE, f"{error}; or give the planning folder with --repo") from error


EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_TAKEN = 3
EXIT_NOT_ALLOWED = 4

STATUSES = ("todo", "in_progress", "test", "done", "blocked")

# The switch that says when the tester checks the work: "on", each task
# as soon as it is handed in (the mode "task" of the status file), "off",
# all the tasks of a phase at its end (the mode "phase").
TEST_MODE_VARIABLE = "TASKS_TEST_EACH_TASK"
TASK_MODE = "task"
PHASE_MODE = "phase"
TEST_MODES = (TASK_MODE, PHASE_MODE)

# The switches for GitHub (task branches and CI) and Azure DevOps (a second
# mirror of the statuses, not written yet). This version works only without
# them: "off", or no variable. Any other value stops the script before it
# reads or changes anything, so a run never starts half connected.
UNSUPPORTED_SWITCHES = ("TASKS_USE_GITHUB", "TASKS_USE_ADO")
SWITCH_OFF = "off"
SWITCH_ON = "on"

# Where the work of a task is built and tested, and whose results decide
# that a task is done. A place builds when its switch is "on":
# TASKS_BUILD_LOCAL (this machine, "on" by default) and TASKS_BUILD_GITHUB
# (GitHub Actions, "off" by default). TASKS_TEST_RESULTS_FROM lists, separated by
# commas, the places whose results the tester takes for its verdict
# ("local" by default). A place that builds but is not in that list only
# gives a hint: its failure does not hold the task.
BUILD_LOCAL_VARIABLE = "TASKS_BUILD_LOCAL"
BUILD_GITHUB_VARIABLE = "TASKS_BUILD_GITHUB"
RESULTS_FROM_VARIABLE = "TASKS_TEST_RESULTS_FROM"
GITHUB_SWITCH = "TASKS_USE_GITHUB"
LOCAL_PLACE = "local"
GITHUB_PLACE = "github"
BUILD_PLACES = {LOCAL_PLACE: BUILD_LOCAL_VARIABLE, GITHUB_PLACE: BUILD_GITHUB_VARIABLE}
DEFAULT_BUILDS = {LOCAL_PLACE: SWITCH_ON, GITHUB_PLACE: SWITCH_OFF}
DEFAULT_RESULTS_FROM = LOCAL_PLACE

# The switch of the phase branches. "on": a phase gets a branch of its own,
# named after the run branch and the phase ("main-phase-1"); the tasks of
# the phase are merged into it, and it reaches the run branch only after
# the phase is checked. "off": every task is merged straight into the run
# branch. Without the variable it is "on" when the cards hold more than one
# phase and "off" for a plain list of tasks of one phase. The name joins the
# parts with a dash, since git cannot keep a branch "main" next to
# "main/phase-1".
PHASE_BRANCHES_VARIABLE = "TASKS_RUN_BY_PHASES"
PHASE_BRANCH_JOIN = "-phase-"

# The switch of the Jira mirror (jira.py): "on" repeats every change of a
# status in Jira; "off", or no variable, leaves Jira alone and the mirror
# is not even loaded.
JIRA_SWITCH = "TASKS_USE_JIRA"

# The line of the tester log that accepts a task. Only the tester writes it,
# as the last line of its log, after every acceptance criterion of the task
# holds. The check of a whole phase writes one log for all its cards, with
# a line for each card that holds, such as "Verdict 1.2: done".
TESTER_VERDICT = "Verdict: done"
TESTER_TASK_VERDICT = "Verdict {task_id}: done"



def product_root():
    """The main folder of the product: a relative tester log or folder of
    logs is a path from there, where the logs of the runs are kept
    (`out/runs/`)."""
    return product.product_folder()


# The reason that `init` gives to the tasks it adds as `done`: they were
# finished before the status file existed, so they have no tester log. An
# older version of `init` also wrote the first reason, for every task of
# another phase; files with it are still read, but it is no longer given.
EARLIER_PHASE_REASON = "task of an earlier phase"
DONE_BEFORE_FILE_REASON = "done before the status file existed"
# A review card added to a phase whose tasks were all done before: the
# phase was closed without it, and is not checked again for it.
REVIEW_BEFORE_REASON = "the phase was finished before it had a review"
HUNG_REASON = f"hung: no movement for {HUNG_MINUTES} min"

# The phase that may always be reset: it exists to be run again and again.
PRACTICE_PHASE = "practice"

# Every task in the file has exactly these fields, in this order.
TASK_FIELDS = (
    "id",
    "hash",
    "key",
    "phase",
    "deps",
    "files",
    "status",
    "owner",
    "workspace",
    "taken",
    "lease_until",
    "attempts",
    "takes",
    "report",
    "started",
    "finished",
    "tester_log",
    "reason",
)


class StatusError(Exception):
    """A refusal or a failure, with the exit code the script ends with."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# Time. Every time in the file is UTC in ISO 8601 with a "Z", to the second:
# leases are compared on one machine, but people read the log as well.


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def format_time(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(text):
    return datetime.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=datetime.timezone.utc
    )


# ---------------------------------------------------------------------------
# Markers. A person gives each task a marker: a short code in any form,
# such as `1.2`, `PBI 234` or `PRJ-66`. Inside a run the marker is the
# name of the task: in the commands, the commits and the report. Markers
# of the form of the planning documents also tell a phase: `1.2` is phase
# 1, task 2, `O.2` the orchestrator phase, `P.2` the practice phase, and a
# checkpoint is `K1` or `KO`. The cards write the letters K and O of
# checkpoints either in Latin or in Cyrillic; the file keeps only the Latin
# letters.

CYRILLIC_LOOKALIKES = str.maketrans(
    {
        "\u041a": "K",  # Cyrillic capital Ka
        "\u041e": "O",  # Cyrillic capital O
    }
)

TASK_ID = r"(?:\d+\.\d+|[OP]\.\d+|K(?:\d+|O))"
TASK_ID_PATTERN = re.compile(rf"(?<![\w.]){TASK_ID}(?!\w)")
TASK_RANGE_PATTERN = re.compile(rf"(?<![\w.])({TASK_ID})\s*[-\u2013]\s*({TASK_ID})(?!\w)")
# A checkpoint: `K1`, `KO` of the orchestrator phase, `KP` of the practice
# phase, and the review that the script adds to a phase without a
# checkpoint card: `K<phase>` for a phase with a number, `K-<phase>` for
# another marker, `K-end` for the tasks without a phase (see `add_reviews`).
CHECKPOINT_PATTERN = re.compile(r"K(?:\d+|[OP])|K-\S+")

# Phases without a number and the letters of their task identifiers.
ORCHESTRATOR_PHASE = "orchestrator"
PHASE_LETTERS = {"O": ORCHESTRATOR_PHASE, "P": PRACTICE_PHASE}
# The phase of a task whose text, marker and file name no phase. Phases
# are not needed: such a task stays without a phase and is never put into
# a phase of a person; the file keeps this word in its field "phase". A
# task without a phase waits for no phase, and no phase waits for it.
NO_PHASE = "none"
# The marker of the review of the tasks without a phase, at their end.
END_REVIEW = "K-end"

# The characters a marker keeps in the names of branches and files; any
# other character becomes a dash, and the name gets a short hash of the
# marker, so that two markers never give one name.
SAFE_NAME_PATTERN = re.compile(r"[A-Za-z0-9._-]+")
UNSAFE_CHARACTERS = re.compile(r"[^A-Za-z0-9._-]+")
SLUG_HASH_LENGTH = 6


def is_task_id(text):
    """True when the marker has the form of the planning documents."""
    return bool(re.fullmatch(TASK_ID, text))


def phase_of(task_id):
    """Phase of a task from its identifier: `1.2` and `K1` are phase "1",
    `O.2` and `KO` are phase "orchestrator", `P.2` is phase "practice"."""
    prefix = task_id[1:] if task_id.startswith("K") else task_id.split(".")[0]
    return PHASE_LETTERS.get(prefix, prefix)


def phase_of_card(card):
    """Phase of a card: the phase its card names, as `1` in "Phase 1", or,
    when the card names none, the phase of its identifier. A task moved to a
    later phase keeps its identifier, such as `0.5` done in phase 1."""
    return card.get("phase") or (phase_of(card["id"]) if is_task_id(card["id"]) else NO_PHASE)


def is_checkpoint(task_id):
    return bool(CHECKPOINT_PATTERN.fullmatch(str(task_id)))


def slug(marker):
    """The name of a task in the names of branches, logs and files, and in
    the fixed lines of the jobs of the agents: the marker itself when it has
    only letters, digits, dots, dashes and underscores, as `1.2` or
    `PRJ-66`; else the marker with a dash for every other character and a
    short hash of the marker, as `PBI-234-3f2a1c`. It depends on the marker
    alone, so that every script gives the same name."""
    if SAFE_NAME_PATTERN.fullmatch(marker) and ".." not in marker and not marker.startswith((".", "-")) \
            and not marker.endswith("."):
        return marker
    base = UNSAFE_CHARACTERS.sub("-", marker).replace("..", ".").strip(".-")
    short = hashlib.sha256(marker.encode("utf-8")).hexdigest()[:SLUG_HASH_LENGTH]
    return f"{base}-{short}" if base else short


def marker_pattern(marker):
    """A pattern that finds the marker as a whole word: `1.2` is not found
    in `1.20` or `11.2`, `1` is not found in `1.2`."""
    return re.compile(rf"(?<![\w.]){re.escape(marker)}(?!\w)(?!\.\w)")


def find_markers(text, known):
    """The known markers that the text names, in the order of the text;
    a longer marker first, so that `PBI 23` is not found inside `PBI 234`."""
    found = []
    for marker in sorted(known, key=len, reverse=True):
        pattern = marker_pattern(marker)
        for match in pattern.finditer(text):
            found.append((match.start(), marker))
        text = pattern.sub(lambda match: " " * len(match.group(0)), text)
    return [marker for _, marker in sorted(found)], text


def parse_task_ids(text, known=()):
    """The tasks a list of dependencies names, such as "1.2-1.8, 0.5",
    "K0" or "PBI 234, PRJ-66": the known markers, and every identifier of
    the form of the planning documents, known or not, so that a
    dependency on a task without a card is seen. A range of tasks of one
    phase becomes every task in it. Words in brackets are only a remark,
    as in "1.2 (done in phase 1)"."""
    text = re.sub(r"\([^)]*\)", " ", text).translate(CYRILLIC_LOOKALIKES)
    found = []
    for match in TASK_RANGE_PATTERN.finditer(text):
        first, last = match.group(1), match.group(2)
        first_phase, _, first_number = first.partition(".")
        last_phase, _, last_number = last.partition(".")
        if not (first_number and last_number and first_phase == last_phase):
            raise StatusError(EXIT_USAGE, f"cannot read the range of tasks: {match.group(0)}")
        for number in range(int(first_number), int(last_number) + 1):
            found.append(f"{first_phase}.{number}")
    rest = TASK_RANGE_PATTERN.sub(" ", text)
    named, rest = find_markers(rest, [marker for marker in known if marker not in found])
    found.extend(named)
    found.extend(TASK_ID_PATTERN.findall(rest))
    return list(dict.fromkeys(found))


# ---------------------------------------------------------------------------
# The text of a task and its hash. The lines of a file are counted as an
# editor counts them, from 1, after the line ends are made one: `CRLF` and
# `CR` become `LF`, and a byte order mark at the start is dropped. The hash
# of a task is SHA-256 of its lines in one form: no spaces at the ends of
# lines, no blank lines at its edges, joined by `LF`, in UTF-8. So a task
# gives the same hash on Windows and Linux, whatever git and the editor do
# with the line ends.


def text_lines(text):
    """The lines of a text, with the line ends made one."""
    return text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")


def file_lines(path):
    """The lines of a file, as `text_lines` gives them; without the empty
    line after the last line end."""
    lines = text_lines(Path(path).read_bytes().decode("utf-8"))
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def normalized_text(lines):
    """The lines in the form the hash is taken of."""
    lines = [line.rstrip() for line in lines]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def text_hash(lines):
    return hashlib.sha256(normalized_text(lines).encode("utf-8")).hexdigest()


def files_hash(paths, folder):
    """One hash of every file of the tasks, with its name: when it is the
    one of the last start, no task changed."""
    digest = hashlib.sha256()
    for path in paths:
        if not path.is_file():
            continue
        digest.update(Path(path).relative_to(folder).as_posix().encode("utf-8") + b"\0")
        digest.update(normalized_text(file_lines(path)).encode("utf-8") + b"\0")
    return digest.hexdigest()


def phase_file(folder, phase):
    """The description of a phase next to tasks.md, `phase-<marker>.md`
    (or with the name of the marker in the names of files); None when the
    phase has none."""
    for name in dict.fromkeys((f"phase-{phase}.md", f"phase-{slug(phase)}.md")):
        path = Path(folder) / name
        if path.is_file():
            return path
    return None


def phase_hash(folder, phase, task_hashes):
    """The hash of a phase: SHA-256 of the text of its description, in the
    form the hash of a task is taken of (empty when the phase has no
    description), and of the hashes of its tasks, sorted. So it changes
    when the description changes, when a task of the phase changes, and
    when a task comes into the phase or leaves it."""
    path = phase_file(folder, phase)
    digest = hashlib.sha256()
    digest.update((normalized_text(file_lines(path)) if path else "").encode("utf-8") + b"\0")
    for one in sorted(task_hashes):
        digest.update(one.encode("utf-8") + b"\0")
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# Cards. A card is the text of one task. Where each task starts and ends,
# and its marker, are found at the start of a run by the agent that reads
# the tasks (`task-finder`): a person may write the tasks in any form. The
# command `index` takes what the agent found, checks it once more without
# reading the meaning and keeps it in the status file, with the hash of
# every task and of all the files of the tasks:
#
#     "index": {"files_hash": "...",
#               "tasks": [{"file": "tasks.md", "marker": "1.3",
#                          "start": 12, "end": 40, "hash": "..."}]}
#
# Without an index, as in a status file of an earlier version, a card is
# found by its shape, as in the planning documents: a heading of level
# three with a task identifier, then a line in italics; the card ends at
# the next heading or at a line of three dashes:
#
#     ### <Task> O.2. <Title>
#
#     *<Phase> · <title> · <depends on>: O.1 · <next>: O.3*
#
# Inside a card the same lines are read in both cases. The line in
# italics, when the card has one, names the phase in its first field
# ("Phase 1" or "Фаза 1"), the title in its second field, and the
# dependencies in its third field. The fields are separated by a middle dot.
# A key of a tracker that the line of an older file may hold is not read:
# only the orchestrator opens issues, and their keys live in the status file. A card without a phase takes the
# phase of its marker, else the one of its file (`phase-2.md`); else it
# stays without a phase (NO_PHASE).
#
# Further down, a paragraph that starts with the bold word "Files" (in the
# planning documents, in Russian) names the files the task creates or
# changes, each in backticks. Two tasks may run at the same time only when
# these lists share no file.
#
# One paragraph of tasks.md, outside the cards, starts with the bold words
# "Shared documents" (in Russian in the planning documents) and names the
# documents that many tasks change, each in its own section, such as
# `CHANGELOG.md` or `docs/ui.md`. A card still names them in its files, but
# two tasks that share only such documents may run at the same time: git
# merges changes in different sections by itself, and a merge conflict
# only in them costs the second task no attempt: it is rebased onto the
# merged work and handed in again.

HEADING_PATTERN = re.compile(r"^#{2,3} (.+)$")
CARD_HEADING_PATTERN = re.compile(r"^### (.+)$")
META_PATTERN = re.compile(r"^\*(.+)\*\s*$")
# The first field of the line under a card heading, "Phase 1" or "Фаза 1":
# the marker of the phase, in any form, such as `1`, `MVP` or `R2-auth`.
CARD_PHASE_PATTERN = re.compile(r"^(?:Phase|\u0424\u0430\u0437\u0430)\s+(\S.*?)\s*$")
META_SEPARATOR = " \u00b7 "  # middle dot between spaces
DEPENDENCY_FIELD = 2
PHASE_FILE_PATTERN = re.compile(r"^phase-(.+)\.md$")
# The labels of the files and of the dependencies of a task, in Russian or
# English, anywhere in its text, in any form a person writes: in bold, with
# a colon or a dot inside or after it or without one ("**Файлы:**",
# "**Файлы**:", "**Files.**"), as a heading ("#### Файлы"), or a plain word
# with a colon at the start of a line ("Зависит от: 1.2"), also as an item
# of a list. What follows the label on its line and the next lines up to a
# blank line belong to it; a label alone on its line takes the block after
# it, and a heading takes everything up to the next heading.
FILES_WORDS = ("\u0424\u0430\u0439\u043b\u044b", "Files")  # "Файлы"
DEPENDENCY_WORDS = ("\u0417\u0430\u0432\u0438\u0441\u0438\u0442 \u043e\u0442", "Depends on")  # "Зависит от"


def label_pattern(words):
    words = "|".join(re.escape(word) for word in words)
    return re.compile(
        rf"^\s*(?:[-*+]\s+)?(?:(?P<heading>#{{1,6}})\s+(?:{words})\s*[.:]?\s*$"
        rf"|(?:\*\*|__)\s*(?:{words})\s*[.:]?\s*(?:\*\*|__)\s*[.:]?|(?:{words})\s*:)",
        re.IGNORECASE,
    )


FILES_LABEL_PATTERN = label_pattern(FILES_WORDS)
DEPENDENCY_LABEL_PATTERN = label_pattern(DEPENDENCY_WORDS)
ANY_HEADING_PATTERN = re.compile(r"^\s*#{1,6}\s")
# The bold label of the paragraph with the shared documents: "Общие
# документы" or "Shared documents".
SHARED_LABEL_PATTERN = re.compile(
    r"^\*\*(?:\u041e\u0431\u0449\u0438\u0435 \u0434\u043e\u043a\u0443\u043c\u0435\u043d\u0442\u044b|Shared documents)\.?\*\*"
)
QUOTED_PATTERN = re.compile(r"`([^`\s]+)`")
# A line of three dashes ends a card found by its shape.
CARD_END_PATTERN = re.compile(r"^---+\s*$")
# The fields of an entry of the index that the agent gives.
INDEX_FIELDS = ("file", "marker", "start", "end")


def card_files(tasks_file):
    """tasks.md, then the descriptions of the phases next to it, by name."""
    return [tasks_file, *sorted(tasks_file.parent.glob(PHASE_FILES))]


def stored_index(tasks_file):
    """The index of the status file of tasks.md, or None."""
    path = status_of_tasks(tasks_file.parent)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("index")
    except (OSError, ValueError, AttributeError):
        return None


def read_cards(tasks_file, index=None):
    """Every card of tasks.md and of the phase descriptions next to it as
    {"id", "phase", "deps", "files", "hash", "file", "start", "end"}, in the order of the files: by the index given, else by the
    index of the status file next to tasks.md, else by their shape. A task
    has one card: a second one is a wrong call. A checkpoint that lists no
    dependencies depends on every other task of its phase: it closes the
    phase."""
    if index is None:
        index = stored_index(tasks_file)
        if index and not index_fresh(tasks_file, index):
            raise StatusError(
                EXIT_USAGE,
                f"the tasks in {tasks_file.parent} changed since they were read: the orchestrator reads them again "
                "at its start (the agent task-finder, then status.py index)",
            )
    if index:
        cards = cards_of_index(tasks_file, index["tasks"])
    else:
        cards = []
        for path in card_files(tasks_file):
            if path.is_file():
                cards.extend(read_cards_of_file(path))
    seen = set()
    for card in cards:
        if card["id"] in seen:
            raise StatusError(EXIT_USAGE, f"task {card['id']} has more than one card")
        seen.add(card["id"])
    return add_reviews(link_cards(cards))


# The review of a phase. The agent reviewer checks every phase once, at its
# end, over the commits of the whole phase, and a plan without phases once,
# at the end of its tasks. A phase with a checkpoint card has its review in
# that card. For a phase without one the script adds a card of its own, a
# review card: a checkpoint that depends on every task of the phase, with
# no text in the files of the tasks. It moves like any checkpoint, and a
# person writes nothing for it. Its hash is that of its fixed text, so it
# keeps its status from start to start; it does not count in the hash of
# the phase.
REVIEW_TEXT = "The review of phase {phase}: the agent reviewer checks the commits of the whole phase."
END_REVIEW_TEXT = "The review at the end: the agent reviewer checks the commits of the tasks without a phase."
# With the phase branches switched off (TASKS_RUN_BY_PHASES=off), a plan
# with phases runs as a plain list of tasks: no review after each phase,
# one review at the end over every task that no checkpoint card covers.
END_REVIEW_ALL_TEXT = "The review at the end: the agent reviewer checks the commits of all the tasks."


def phases_as_one(environment=None):
    """True when the switch TASKS_RUN_BY_PHASES is set to "off": the
    phases of the cards do not get a branch, a review or a check of their
    own; the tasks go one after another, the tester checks each task, and
    one review comes at the end. Without the variable the phases keep their
    reviews, as before."""
    environment = os.environ if environment is None else environment
    return environment.get(PHASE_BRANCHES_VARIABLE, "").strip().lower() == SWITCH_OFF


def review_marker(phase, taken):
    """The marker of the review card of a phase, one that no card has."""
    if phase == NO_PHASE:
        candidates = [END_REVIEW]
    else:
        letter = next((letter for letter, name in PHASE_LETTERS.items() if name == phase), None)
        candidates = [f"K{phase}"] if phase.isdigit() else [f"K{letter}"] if letter else []
        candidates.append(f"K-{UNSAFE_CHARACTERS.sub('-', phase).strip('-') or slug(phase)}")
    candidates.append(f"K-{slug(phase)}-review")
    return next(marker for marker in candidates if marker not in taken)


def review_lines(card):
    """The text of a review card, as the command `card` prints it."""
    text = card.get("text") or (END_REVIEW_TEXT if card["phase"] == NO_PHASE else REVIEW_TEXT.format(phase=card["phase"]))
    return [f"### {card['id']}", "", text, "", "Depends on: " + ", ".join(card["deps"])]


def is_review(card):
    return bool(card.get("review"))


def add_reviews(cards, as_one=None):
    """The cards with a review card after the last card of every phase that
    has no checkpoint card, the tasks without a phase included. With the
    phase branches switched off (`phases_as_one`), one review card at the
    end instead, over every task of the phases without a checkpoint card;
    a checkpoint card that a person wrote stays as it is."""
    phases = phases_of_cards(cards)
    with_checkpoint = {phase_of_card(card) for card in cards if is_checkpoint(card["id"])}
    taken = {card["id"] for card in cards}
    result = list(cards)
    if phases_as_one() if as_one is None else as_one:
        ids = [card["id"] for card in cards if phase_of_card(card) not in with_checkpoint]
        if not ids:
            return result
        all_phases = [phase for phase in phases if phase not in with_checkpoint]
        text = END_REVIEW_TEXT if all_phases == [NO_PHASE] else END_REVIEW_ALL_TEXT
        review = {"id": review_marker(NO_PHASE, taken), "phase": NO_PHASE, "deps": ids, "files": [],
                  "hash": text_hash([text]), "file": None, "start": None, "end": None, "review": True, "text": text}
        result.append(review)
        return result
    for phase in phases:
        if phase in with_checkpoint:
            continue
        ids = [card["id"] for card in cards if phase_of_card(card) == phase]
        marker = review_marker(phase, taken)
        taken.add(marker)
        text = END_REVIEW_TEXT if phase == NO_PHASE else REVIEW_TEXT.format(phase=phase)
        review = {"id": marker, "phase": phase, "deps": ids, "files": [], "hash": text_hash([text]),
                  "file": None, "start": None, "end": None, "review": True}
        last = max(number for number, card in enumerate(result) if phase_of_card(card) == phase)
        result.insert(last + 1, review)
    return result


def cards_of_index(tasks_file, entries):
    """The cards of the entries of an index, in the order of the files and
    of their lines."""
    folder = tasks_file.parent
    order = {path.name: number for number, path in enumerate(card_files(tasks_file))}
    lines_of = {}
    cards = []
    for entry in sorted(entries, key=lambda one: (order.get(one["file"], len(order)), one["file"], one["start"])):
        if entry["file"] not in lines_of:
            lines_of[entry["file"]] = file_lines(folder / entry["file"])
        lines = lines_of[entry["file"]][entry["start"] - 1 : entry["end"]]
        cards.append(card_of_lines(entry["marker"], lines, entry["file"], entry["start"], entry["end"]))
    return cards


def card_of_lines(marker, lines, file_name, start, end):
    """A card from the lines of its task. The phase and the dependencies
    come from the line in italics, when the task has one."""
    meta_line = next((text for text in lines[1:] if text.strip()), "")
    meta = META_PATTERN.match(meta_line)
    fields = meta.group(1).split(META_SEPARATOR) if meta else []
    named_phase = CARD_PHASE_PATTERN.match(fields[0].strip()) if fields else None
    phase_file = PHASE_FILE_PATTERN.match(file_name)
    if named_phase:
        phase = named_phase.group(1)
    elif is_task_id(marker):
        phase = phase_of(marker)
    elif phase_file:
        phase = phase_file.group(1)
    else:
        phase = NO_PHASE
    deps_text = fields[DEPENDENCY_FIELD].partition(":")[2] if len(fields) > DEPENDENCY_FIELD else ""
    labelled = labelled_lines(lines[1:], DEPENDENCY_LABEL_PATTERN)
    if labelled is not None:
        deps_text = " ".join(labelled)
    return {
        "id": marker,
        "phase": phase,
        "deps": [],
        "deps_text": deps_text,
        "files": files_of_card(lines[1:]),
        "hash": text_hash(lines),
        "file": file_name,
        "start": start,
        "end": end,
    }


def read_cards_of_file(path):
    """The cards of one file found by their shape, in its order, without
    the rules between them."""
    lines = file_lines(path)
    cards = []
    for index, line in enumerate(lines):
        heading = CARD_HEADING_PATTERN.match(line)
        if not heading:
            continue
        task_id = TASK_ID_PATTERN.search(heading.group(1).translate(CYRILLIC_LOOKALIKES))
        meta_line = next((text for text in lines[index + 1 :] if text.strip()), "")
        if not (task_id and META_PATTERN.match(meta_line)):
            continue
        end = index + 1
        while end < len(lines) and not (HEADING_PATTERN.match(lines[end]) or CARD_END_PATTERN.match(lines[end])):
            end += 1
        cards.append(card_of_lines(task_id.group(0), lines[index:end], path.name, index + 1, end))
    return cards


def files_of_card(lines):
    """The files that the label "Files" of a card names, in backticks,
    without repeats, wherever the label is in the text of the task. A card
    without the label names no files, and such a task never runs next to
    another."""
    names = []
    for line in labelled_lines(lines, FILES_LABEL_PATTERN) or []:
        for name in QUOTED_PATTERN.findall(line):
            if name not in names:
                names.append(name)
    return names


def labelled_lines(lines, label):
    """The text that belongs to the first label in the lines (see
    FILES_WORDS), as lines, the rest of the line of the label first; None
    when no line has the label."""
    for index, line in enumerate(lines):
        match = label.match(line)
        if not match:
            continue
        taken = [line[match.end():]] if not match.group("heading") else []
        rest = lines[index + 1:]
        if match.group("heading"):
            for other in rest:
                if ANY_HEADING_PATTERN.match(other):
                    break
                taken.append(other)
            return taken
        started = bool(taken[0].strip().strip("*_").strip())
        for other in rest:
            if ANY_HEADING_PATTERN.match(other):
                break
            if not other.strip():
                if started:
                    break
                continue
            started = True
            taken.append(other)
        return taken
    return None


def readable_cards(tasks_file):
    """The cards, or None when they cannot be read now, as when the files of
    the tasks changed since they were read: a command that only uses them
    for a side note goes on without them."""
    try:
        return read_cards(tasks_file)
    except (OSError, ValueError, StatusError):
        return None


def card_lines(tasks_file, task_id):
    """The lines of the task, as its card has them, in tasks.md or in a
    phase description next to it; an empty list when no card has this
    marker."""
    for card in read_cards(tasks_file):
        if card["id"] == task_id or slug(card["id"]) == task_id:
            if is_review(card):
                return review_lines(card)
            return file_lines(tasks_file.parent / card["file"])[card["start"] - 1 : card["end"]]
    return []


def paragraphs_of(lines):
    """The paragraphs of Markdown lines: lists of lines, split at blank lines."""
    paragraphs, current = [], []
    for line in lines:
        if line.strip():
            current.append(line.rstrip())
        elif current:
            paragraphs.append(current)
            current = []
    if current:
        paragraphs.append(current)
    return paragraphs


def shared_documents(tasks_file):
    """The documents that the paragraph "Shared documents" of tasks.md
    names, in backticks; an empty list when the paragraph or the file is
    missing, and then every shared file keeps two tasks apart."""
    if not tasks_file.is_file():
        return []
    return names_of_paragraph(file_lines(tasks_file), SHARED_LABEL_PATTERN, stop_at_heading=False)


def names_of_paragraph(lines, label, stop_at_heading):
    """The names in backticks of the first paragraph that starts with the
    bold label, without repeats. The paragraph ends at a blank line; with
    `stop_at_heading`, the search also ends at the next heading."""
    names = []
    in_paragraph = False
    for line in lines:
        if stop_at_heading and HEADING_PATTERN.match(line):
            break
        if label.match(line):
            in_paragraph = True
        elif not line.strip():
            if in_paragraph:
                break
            continue
        if in_paragraph:
            for name in QUOTED_PATTERN.findall(line):
                if name not in names:
                    names.append(name)
    return names


def link_cards(cards):
    """Read the dependencies of the cards by the markers they know, give a
    checkpoint without dependencies the rest of its phase, and refuse a
    dependency on a task that has no card."""
    known = [card["id"] for card in cards]
    for card in cards:
        text = card.pop("deps_text", None)
        if text is not None:
            card["deps"] = [dep for dep in parse_task_ids(text, known) if dep != card["id"]]
    for card in cards:
        if is_checkpoint(card["id"]) and not card["deps"]:
            card["deps"] = [
                other["id"]
                for other in cards
                if phase_of_card(other) == phase_of_card(card) and other is not card
            ]
        unknown = [dep for dep in card["deps"] if dep not in known]
        if unknown:
            raise StatusError(
                EXIT_USAGE, f"task {card['id']} depends on tasks without a card: {', '.join(unknown)}"
            )
    return cards


def check_index(tasks_file, entries):
    """Check the index that the agent gives, without reading the meaning,
    and return it with the hash of each task: every entry names a file of
    the tasks, a marker and its first and last line; the lines exist, the
    tasks of a file do not overlap, the marker is written in the lines of
    its task, and no two tasks have one marker or one name in the names of
    branches and files. A wrong index is a wrong call: the run does not
    start."""
    if isinstance(entries, dict):
        entries = entries.get("tasks")
    if not isinstance(entries, list) or not entries:
        raise StatusError(EXIT_USAGE, "the index names no task")
    folder = tasks_file.parent
    names = {path.name for path in card_files(tasks_file) if path.is_file()}
    checked, lines_of, problems = [], {}, []
    for number, entry in enumerate(entries, 1):
        if not isinstance(entry, dict):
            problems.append(f"entry {number} is not an object")
            continue
        marker = str(entry.get("marker") or "").strip()
        if is_task_id(marker.translate(CYRILLIC_LOOKALIKES)):
            marker = marker.translate(CYRILLIC_LOOKALIKES)
        file_name = str(entry.get("file") or tasks_file.name)
        start, end = entry.get("start"), entry.get("end")
        where = f"entry {number} ({marker or 'no marker'})"
        if not marker:
            problems.append(f"{where}: no marker")
            continue
        if file_name not in names:
            problems.append(f"{where}: {file_name} is not a file of the tasks: {', '.join(sorted(names))}")
            continue
        if file_name not in lines_of:
            lines_of[file_name] = file_lines(folder / file_name)
        lines = lines_of[file_name]
        # An agent that counts the empty line after the last line break of
        # the file gives an end one past its last line: that line holds
        # nothing, so the task ends at the last line.
        if isinstance(start, int) and isinstance(end, int) and start <= len(lines) and end == len(lines) + 1:
            end = len(lines)
        if not (isinstance(start, int) and isinstance(end, int) and 1 <= start <= end <= len(lines)):
            problems.append(f"{where}: lines {start}-{end} are not lines of {file_name}, which has {len(lines)}")
            continue
        text = lines[start - 1 : end]
        if not normalized_text(text):
            problems.append(f"{where}: lines {start}-{end} of {file_name} are empty")
            continue
        if not marker_pattern(marker).search("\n".join(text).translate(CYRILLIC_LOOKALIKES)):
            problems.append(f"{where}: the marker is not written in lines {start}-{end} of {file_name}")
            continue
        checked.append({"file": file_name, "marker": marker, "start": start, "end": end, "hash": text_hash(text)})
    for first, second in zip(sorted(checked, key=lambda one: (one["file"], one["start"])),
                             sorted(checked, key=lambda one: (one["file"], one["start"]))[1:]):
        if first["file"] == second["file"] and second["start"] <= first["end"]:
            problems.append(f"tasks {first['marker']} and {second['marker']} overlap in {first['file']}")
    for field, name in (("marker", "marker"), ("hash", "text")):
        seen = {}
        for entry in checked:
            seen.setdefault(entry[field], []).append(entry["marker"])
        problems.extend(
            f"tasks {', '.join(markers)} have one {name}" for markers in seen.values() if len(markers) > 1
        )
    seen = {}
    for entry in checked:
        seen.setdefault(slug(entry["marker"]), []).append(entry["marker"])
    problems.extend(f"tasks {', '.join(markers)} have one name {slug(markers[0])}"
                    for markers in seen.values() if len(markers) > 1 and len(set(markers)) > 1)
    if problems:
        raise StatusError(EXIT_USAGE, "the index of the tasks is wrong:\n" + "\n".join(problems))
    return {"files_hash": files_hash(card_files(tasks_file), folder), "tasks": checked}


def index_fresh(tasks_file, index):
    """True when the files of the tasks did not change since the index was
    made: the agent need not read them again."""
    return bool(index) and index.get("files_hash") == files_hash(card_files(tasks_file), tasks_file.parent)


# ---------------------------------------------------------------------------
# Files of two tasks. A name in a card is a path from the root of a
# repository, such as `src/http/server.cpp`, or a folder that ends with a
# slash, such as `docs/tasks/`. Two names meet when they are the same
# path or one is a folder that holds the other. The check is on purpose
# careful: a short form such as `server.h/.cpp` meets `server.h`, and a
# task without a list meets every other task.


def normalize_name(name):
    return name.strip().strip("/").replace("\\", "/")


def names_meet(first, second):
    first, second = normalize_name(first), normalize_name(second)
    return first == second or first.startswith(second + "/") or second.startswith(first + "/")


def is_shared(name, shared):
    """True when the name is one of the shared documents, or lies in a
    shared folder. A folder of the card that holds a shared document is not
    shared itself: it holds other files too."""
    name = normalize_name(name)
    return any(name == normalize_name(other) or name.startswith(normalize_name(other) + "/") for other in shared)


def tasks_meet(first, second, shared=()):
    """True when two tasks may touch the same file, so that one has to wait
    for the other. The shared documents do not count."""
    if not first.get("files") or not second.get("files"):
        return True
    own_first = [name for name in first["files"] if not is_shared(name, shared)]
    own_second = [name for name in second["files"] if not is_shared(name, shared)]
    return any(names_meet(a, b) for a in own_first for b in own_second)


# ---------------------------------------------------------------------------
# The status file.


def new_task(card, status="todo", reason=None):
    task = dict.fromkeys(TASK_FIELDS)
    task.update(
        id=card["id"],
        hash=card.get("hash"),
        phase=phase_of_card(card),
        deps=list(card["deps"]),
        files=list(card.get("files", [])),
        status=status,
        attempts=0,
        takes=0,
        reason=reason,
    )
    return task


def status_in(repo):
    """The path of the status file in the planning repository `repo`,
    relative to it: docs/results/status.json, or next to the tasks in a
    clone that has only the old folder docs/work/tasks."""
    repo = Path(repo)
    if not (repo / TASKS_FOLDER).is_dir() and (repo / OLD_TASKS_FOLDER).is_dir():
        return OLD_TASKS_FOLDER / STATUS_NAME
    return STATUS_FILE


def status_of_tasks(tasks_folder):
    """The status file that belongs to a folder of tasks: docs/results/
    status.json for docs/tasks; next to the tasks for any other folder (the
    old docs/work/tasks)."""
    tasks_folder = Path(tasks_folder)
    if tasks_folder.name == TASKS_FOLDER.name and tasks_folder.parent.name == TASKS_FOLDER.parent.name:
        return tasks_folder.parent.parent / STATUS_FILE
    return tasks_folder / STATUS_NAME


def in_tasks_folder(repo, path):
    """`path`, one of the files of the folder of the tasks above, in the
    folder that the planning repository `repo` has: docs/tasks, or
    docs/work/tasks in a clone that has only the old folder. The result is
    relative to the repository, as `path` is."""
    repo = Path(repo)
    if not (repo / TASKS_FOLDER).is_dir() and (repo / OLD_TASKS_FOLDER).is_dir():
        return OLD_TASKS_FOLDER / Path(path).relative_to(TASKS_FOLDER)
    return Path(path)


def later_fields(task):
    """The fields added to the file after its version, with the values a
    task of an older file gets. `takes` counts the claims of a task; a task
    that lacks it was claimed at least once for each failed attempt, so the
    next claim gets the number the next attempt had before. A task of
    version 2 has no hash yet."""
    return {"takes": task["attempts"], "report": None, "hash": None}


# The status file keeps the tasks as a map from the hash of the text of a
# task to the task, and the tasks whose text is gone from the cards, the
# stale ones, as another map of the same kind: they are history and take no
# part in the run. In memory both are lists, in the order of the file, and
# the marker of a task is its name: `find_task` takes the marker or its
# name in the names of files. A task of a file of version 2 that has no
# hash yet is kept under its marker.
STALE_KEY = "stale"
INDEX_KEY = "index"
NO_HASH_PREFIX = "marker:"


def tasks_of_file(data, name="tasks"):
    """The tasks of a part of the status file as a list."""
    tasks = data.get(name) or []
    if isinstance(tasks, dict):
        tasks = [dict(task, id=task.get("id") or key) for key, task in tasks.items()]
    for task in tasks:
        for field, value in later_fields(task).items():
            task.setdefault(field, value)
    return tasks


def data_of_file(data, where):
    """The status file read from its JSON, in the form the commands use."""
    if data.get("version") not in READ_VERSIONS:
        raise StatusError(EXIT_FAILED, f"{where}: format version {data.get('version')}, expected {FORMAT_VERSION}")
    data["tasks"] = tasks_of_file(data)
    data[STALE_KEY] = tasks_of_file(data, STALE_KEY)
    data["version"] = FORMAT_VERSION
    return data


def load(repo):
    path = repo / status_in(repo)
    if not path.is_file():
        return {"version": FORMAT_VERSION, "tasks": [], STALE_KEY: []}
    return data_of_file(json.loads(path.read_text(encoding="utf-8")), path)


def task_map(tasks):
    """Tasks as the file keeps them: by the hash of their text."""
    return {task["hash"] or f"{NO_HASH_PREFIX}{task['id']}": task for task in tasks}


def save(repo, data):
    path = repo / status_in(repo)
    path.parent.mkdir(parents=True, exist_ok=True)
    written = {name: value for name, value in data.items() if name not in ("tasks", STALE_KEY)}
    written["tasks"] = task_map(data["tasks"])
    if data.get(STALE_KEY):
        written[STALE_KEY] = task_map(data[STALE_KEY])
    text = json.dumps(written, indent=2, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def find_task(data, task_id):
    """The task with this marker, or with this name in the names of files."""
    for task in data["tasks"]:
        if task["id"] == task_id:
            return task
    for task in data["tasks"]:
        if slug(task["id"]) == task_id:
            return task
    raise StatusError(EXIT_USAGE, f"no task {task_id} in the status file")


# ---------------------------------------------------------------------------
# Phases. A phase has no status of its own: it is finished when its
# checkpoint is done, the card of a person or the review card the script
# adds (`add_reviews`), or, for a phase finished before it had a review
# card, when every task of it is done. The status file keeps, next to the tasks, a flat map of the phases
# by their marker, with the hash of the phase (`phase_hash`) at the moment
# it was finished and checked:
#
#     "phases": {"1": {"hash": "...", "checked": true, "checked_at": "...",
#                      "key": null}}
#
# At every start the hash of each checked phase is taken again from the
# cards. When it differs, a person changed the phase after it was checked:
# its description, a task of it, or the list of its tasks. The phase is
# open again: a changed task is new (`todo`) by its own hash, and the
# checkpoint of the phase goes back to `todo`, so that the whole phase is
# checked once more, against what it says now; the tasks that did not
# change keep their status. A phase without a checkpoint has no check of
# its own to repeat: only its changed tasks run again. `key` is the key of
# the issue of the phase in the tracker, when a tracker is on.

PHASES_KEY = "phases"
PHASE_CHANGED_REASON = "the phase changed after it was checked: it is checked again"


def phase_records(data):
    return data.setdefault(PHASES_KEY, {})


def finished_by_tasks(tasks):
    """True when tasks of one phase make it finished: its checkpoint is
    done, or, without one, every task is done."""
    checkpoints = [task for task in tasks if is_checkpoint(task["id"])]
    return bool(tasks) and all(task["status"] == "done" for task in (checkpoints or tasks))


def phase_hashes_of_cards(folder, cards):
    """The hash of every phase of the cards, by its marker."""
    hashes = {}
    for card in cards:
        hashes.setdefault(phase_of_card(card), [])
        if not is_review(card):
            hashes[phase_of_card(card)].append(card["hash"])
    return {phase: phase_hash(folder, phase, of_phase) for phase, of_phase in hashes.items()}


def reopen_changed_phases(data, folder, cards):
    """Open again every checked phase whose hash the cards no longer give:
    its checkpoint, when done, goes back to `todo`. Returns the phases
    opened, as (phase, has a checkpoint). A phase that is gone from the
    cards stays as it is: it has nothing left to check."""
    current = phase_hashes_of_cards(folder, cards)
    opened = []
    for phase, record in phase_records(data).items():
        if not record.get("checked") or phase not in current or record.get("hash") == current[phase]:
            continue
        record.update(checked=False, reopened=format_time(utc_now()))
        checkpoints = [task for task in data["tasks"] if task["phase"] == phase and is_checkpoint(task["id"])]
        for task in checkpoints:
            if task["status"] == "done":
                task.update(
                    status="todo", owner=None, workspace=None, taken=None, lease_until=None, attempts=0,
                    report=None, started=None, finished=None, tester_log=None, reason=PHASE_CHANGED_REASON,
                )
        opened.append((phase, bool(checkpoints)))
    return opened


def record_finished_phases(data, folder, cards):
    """Note the hash of every phase that is finished and not noted as
    checked with this hash yet: a phase finished before the file kept
    phases, or a phase without a checkpoint whose description alone
    changed."""
    current = phase_hashes_of_cards(folder, cards)
    for phase in phases_of_cards(cards):
        record = phase_records(data).get(phase) or {}
        if record.get("checked") and record.get("hash") == current[phase]:
            continue
        if phase_finished_in_file(data, cards, phase):
            note_phase_checked(data, phase, current[phase])


def note_phase_checked(data, phase, value):
    record = phase_records(data).setdefault(phase, {"hash": None, "checked": False, "key": None})
    record.update(hash=value, checked=True, checked_at=format_time(utc_now()))
    record.pop("reopened", None)


def note_phase_of_task(data, folder, cards, phase):
    """After a task is accepted: when its phase is finished now, note the
    hash of the phase as checked. The hash comes from the cards when they
    can be read, else from the tasks of the phase in the file."""
    if cards is not None:
        if not phase_finished_in_file(data, cards, phase):
            return
        hashes = [card["hash"] for card in cards if phase_of_card(card) == phase and not is_review(card)]
    else:
        tasks = [task for task in data["tasks"] if task["phase"] == phase]
        if not finished_by_tasks(tasks):
            return
        reviews = {text_hash([REVIEW_TEXT.format(phase=phase)]), text_hash([END_REVIEW_TEXT]),
                   text_hash([END_REVIEW_ALL_TEXT])}
        hashes = [task["hash"] for task in tasks if task.get("hash") and task["hash"] not in reviews]
    note_phase_checked(data, phase, phase_hash(folder, phase, hashes))


def phase_details(opened):
    """The sentences of a commit message on the phases opened again."""
    if not opened:
        return ""
    return " Open again, changed after they were checked: " + ", ".join(phase for phase, _ in opened) + "."


def print_opened(opened):
    for phase, has_checkpoint in opened:
        if has_checkpoint:
            print(f"phase {phase} changed after it was checked: its checkpoint is checked again")
        else:
            print(f"phase {phase} changed after it was checked: it has no checkpoint, only its changed tasks run again")


def key_prefix(*tasks):
    """The start of the subject of a status commit: the keys in the tracker
    of the tasks that have one, as `PRJ-12: `; empty when none has a key,
    as always without a tracker."""
    keys = list(dict.fromkeys(task["key"] for task in tasks if task.get("key")))
    return f"{', '.join(keys)}: " if keys else ""


def task_label(task):
    """A task as a line of the problems file names it: the marker, and its
    key in the tracker in brackets when there is one."""
    return f"{task['id']} ({task['key']})" if task.get("key") else task["id"]


def branches_of_phases(data):
    """True when the phases get branches of their own: the switch
    TASKS_RUN_BY_PHASES says so, or, without it, the tasks of the file
    hold at least one phase (the rule of `phase_branches_on`)."""
    if os.environ.get(PHASE_BRANCHES_VARIABLE, "").strip():
        return switch_value(os.environ, PHASE_BRANCHES_VARIABLE, SWITCH_OFF) == SWITCH_ON
    return any(task["phase"] != NO_PHASE for task in (data or {}).get("tasks", []))


def switch_of_mode(mode):
    """The value of TASKS_TEST_EACH_TASK that asks for a mode."""
    return SWITCH_ON if mode == TASK_MODE else SWITCH_OFF


def requested_mode(data=None):
    """The mode that the switch TASKS_TEST_EACH_TASK asks for: "on" the mode
    "task", "off" the mode "phase". Without the switch: "phase" when the
    tasks run by phases (the check of the whole phase at its end), "task"
    otherwise. Always "task" when TASKS_RUN_BY_PHASES is "off": without
    phases of their own there is no check of a phase."""
    if os.environ.get(TEST_MODE_VARIABLE, "").strip():
        each = switch_value(os.environ, TEST_MODE_VARIABLE, SWITCH_ON)
        mode = TASK_MODE if each == SWITCH_ON else PHASE_MODE
    else:
        mode = PHASE_MODE if branches_of_phases(data) else TASK_MODE
    return TASK_MODE if phases_as_one() else mode


def mode_of(data, phase):
    """The mode of a phase: the one its first claim wrote to the file, or
    the requested one for a phase that has not started. A request for
    another mode in the middle of a phase is refused; once every task of
    the phase is done, its mode no longer matters."""
    requested = requested_mode(data)
    stored = data.get("modes", {}).get(phase)
    if not stored:
        return requested
    if stored != requested:
        unfinished = [task for task in data["tasks"] if task["phase"] == phase and task["status"] != "done"]
        if unfinished:
            raise StatusError(
                EXIT_USAGE,
                f"phase {phase} runs with {TEST_MODE_VARIABLE}={switch_of_mode(stored)}, the call asks for "
                f"{TEST_MODE_VARIABLE}={switch_of_mode(requested)}; the mode does not change in the middle "
                f"of a phase: set {TEST_MODE_VARIABLE}={switch_of_mode(stored)}, or reset the phase",
            )
    return stored


def dependencies_done(data, task):
    """True when every dependency of the task is in the file and done. In
    the mode "phase" a dependency of the same phase that waits in the test
    counts as well, since its work is merged. A checkpoint always needs
    every dependency done."""
    by_id = {other["id"]: other for other in data["tasks"]}
    relaxed = not is_checkpoint(task["id"]) and mode_of(data, task["phase"]) == PHASE_MODE
    for dep in task["deps"]:
        other = by_id.get(dep)
        if other is None:
            return False
        if other["status"] == "done":
            continue
        if relaxed and other["status"] == "test" and other["phase"] == task["phase"]:
            continue
        return False
    return True


def all_dependencies_done(data, task):
    """True when every dependency of the task is in the file and done, in
    either mode: a task is accepted only on top of accepted work."""
    statuses = {other["id"]: other["status"] for other in data["tasks"]}
    return all(statuses.get(dep) == "done" for dep in task["deps"])


def holds_files(data, task):
    """True when the work of the task is not merged yet, so another task
    must not touch its files: in progress, or in the test of the mode
    "task"."""
    if task["status"] == "in_progress":
        return True
    return task["status"] == "test" and mode_of(data, task["phase"]) == TASK_MODE


# The order of the phases, as the cards give them, kept in the status file
# by every command that brings its tasks to the cards. A task of a phase
# starts only when every phase before it is finished: its checkpoint, the
# review of the phase, is done. A task without a phase waits for no phase.
PHASE_ORDER_KEY = "phase_order"


def phase_order(data):
    """The phases in their order, without the tasks without a phase: as the
    file keeps it, else as its tasks come."""
    stored = data.get(PHASE_ORDER_KEY)
    if not isinstance(stored, list):
        stored = list(dict.fromkeys(task["phase"] for task in data["tasks"]))
    return [phase for phase in stored if phase != NO_PHASE]


def earlier_phase_open(data, task):
    """The first phase before the phase of the task that is not finished,
    or None. A phase whose open task waits, through its dependencies, for a
    task of this phase or of a later one does not hold this phase: the two
    would wait for each other."""
    order = phase_order(data)
    if task["phase"] == NO_PHASE or task["phase"] not in order:
        return None
    position = order.index(task["phase"])
    later = set(order[position:])
    by_id = {other["id"]: other for other in data["tasks"]}

    def waits_for_later(start):
        seen, waiting = set(), list(start["deps"])
        while waiting:
            dep = waiting.pop()
            other = by_id.get(dep)
            if dep in seen or other is None or other["status"] == "done":
                continue
            seen.add(dep)
            if other["phase"] in later:
                return True
            waiting.extend(other["deps"])
        return False

    for earlier in order[:position]:
        tasks = [other for other in data["tasks"] if other["phase"] == earlier]
        if not tasks or finished_by_tasks(tasks):
            continue
        if any(other["status"] != "done" and waits_for_later(other) for other in tasks):
            continue
        return earlier
    return None


def ready_tasks(data, phase=None):
    """The tasks that can be taken now, in the order of the file: `todo`
    with every dependency done and every phase before its own finished;
    with a phase, only the tasks of it."""
    return [
        task
        for task in data["tasks"]
        if (not phase or task["phase"] == phase) and task["status"] == "todo" and dependencies_done(data, task)
        and earlier_phase_open(data, task) is None
    ]


def tasks_to_start(data, phase=None, limit=DEFAULT_PARALLEL, shared=()):
    """The ready tasks to start now. At most `limit` tasks run at once,
    counting those whose work is not merged yet, and no task to start
    touches a file of such a task or of another task to start, apart from
    the shared documents."""
    running = [task for task in data["tasks"] if holds_files(data, task)]
    chosen = []
    for task in ready_tasks(data, phase):
        if len(running) + len(chosen) >= limit:
            break
        if any(tasks_meet(task, other, shared) for other in running + chosen):
            continue
        chosen.append(task)
    return chosen


def phase_problems(data, phase, skip=()):
    """What keeps a phase from being finished, one line per task:
    "<task> - <status> - <what is missing>". An empty list means the phase
    is finished: every task of it is `done` and has a tester log that
    exists. A task that `init` added as done, finished before the status
    file existed, needs no log. `skip` names tasks left out of the check,
    such as the checkpoint that is being closed."""
    tasks = [task for task in data["tasks"] if task["phase"] == phase and task["id"] not in skip]
    if not tasks:
        return [f"phase {phase} - no tasks in the status file"]
    problems = []
    for task in tasks:
        status = task["status"]
        if status == "todo":
            missing = "not started"
        elif status == "in_progress":
            missing = f"in progress by {task['owner']}"
        elif status == "test":
            missing = "waits for the tester"
        elif status == "blocked":
            missing = f"blocked: {task['reason']}"
        elif task["tester_log"]:
            log_path = product_root() / task["tester_log"]
            missing = None if log_path.is_file() else f"no tester log at {task['tester_log']}"
        elif task["reason"] in (EARLIER_PHASE_REASON, DONE_BEFORE_FILE_REASON):
            missing = None
        else:
            missing = "no tester log"
        if missing:
            problems.append(f"{task['id']} - {status} - {missing}")
    return problems


# ---------------------------------------------------------------------------
# The problems file: one line for every task that became blocked, so that a
# person who comes back after the run reads in one place what stopped.


PROBLEMS_HEADER = "# Problems of the run\n\nTasks that stopped and wait for a person.\n\n"
LATER_HEADING = "## Later (minor findings)"


def results_setting(repo):
    """The folder of the reports of the runs inside the plan, `results` of
    the settings of the product (docs/results by default): from the
    `orchestrator.json` of the planning repository itself when it has one
    (a plan inside the product), else of the product of the current folder,
    so that a call from another folder still finds the same place."""
    try:
        own = product.read_settings(repo)
    except (product.ProductError, OSError, ValueError):
        own = {}
    if isinstance(own.get("results"), str) and own["results"].strip():
        return own["results"].strip()
    try:
        return product.load().results
    except (product.ProductError, OSError, ValueError):
        return product.DEFAULT_RESULTS


def problems_in(repo):
    """The problems file of the run in a planning repository: with the
    reports of the run, `<results>/<run>/problems.md`, where the run is the
    branch the repository is on. A clone with only the old folder of the
    tasks keeps it there; a repository on no branch has no run, and the
    file is not looked for elsewhere."""
    repo = Path(repo)
    old = in_tasks_folder(repo, PROBLEMS_FILE)
    if old != PROBLEMS_FILE:
        return repo / old
    run = git(repo, "branch", "--show-current", check=False).stdout.strip()
    if not run:
        raise StatusError(EXIT_FAILED, f"{repo} is on no branch: the problems file is in "
                                       f"{results_setting(repo)}/<run>/{PROBLEMS_NAME}, where the run is the "
                                       f"branch; switch to the branch of the run")
    return repo / results_setting(repo) / run / PROBLEMS_NAME


def problems_path(arguments, repo=None):
    """The problems file. By default it lives in the clone of a command that
    changes the server, with the reports of the run (problems_in), so that it
    is committed and pushed with the status change and reaches the branch of
    the run; a command that only reads uses the planning folder of the
    product."""
    named = getattr(arguments, "problems", None) or os.environ.get(PROBLEMS_ENVIRONMENT_VARIABLE)
    if named:
        return Path(named)
    return problems_in(repo if repo is not None else default_repo())


def path_in_repo(repo, path):
    """The path of a file relative to the clone, or None when it lies outside."""
    try:
        return Path(path).resolve().relative_to(Path(repo).resolve())
    except ValueError:
        return None


def add_problem_lines(path, lines, later=False):
    """Put lines into the problems file; the file and its folder are made
    when missing.

    The file has two lists: at the top what stopped and waits for a person,
    and under "Later" the minor findings. A line of the top list goes to the
    end of the top list, before "Later"; a minor line goes to the end of the
    file, under "Later", which is made when missing."""
    if not lines:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text(encoding="utf-8") if path.is_file() else PROBLEMS_HEADER
    if not text.endswith("\n"):
        text += "\n"
    block = "".join(line + "\n" for line in lines)
    later_at = text.find("\n" + LATER_HEADING)
    if later:
        if later_at < 0:
            text = text.rstrip("\n") + "\n\n" + LATER_HEADING + "\n\n"
        text += block
    elif later_at < 0:
        text += block
    else:
        top = text[: later_at + 1].rstrip("\n") + "\n"
        text = top + block + "\n" + text[later_at + 1 :]
    path.write_text(text, encoding="utf-8", newline="\n")


def write_problems(path, tasks):
    """Add a line for each blocked task to the top list of the problems file."""
    moment = format_time(utc_now())
    add_problem_lines(path, [f"- {moment} - {task_label(task)} - {task['reason']}" for task in tasks])


# ---------------------------------------------------------------------------
# Git. Every command that changes the file works on its own clone: it brings
# the clone to the server, changes the file, commits and pushes. It never
# forces a push: the developer that lost catches up with the server instead.


def git(repo, *arguments, check=True, environment=None):
    environment = dict(os.environ, GIT_TERMINAL_PROMPT="0", **(environment or {}))
    result = subprocess.run(
        ["git", "-C", str(repo), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=environment,
    )
    if check and result.returncode != 0:
        raise StatusError(EXIT_FAILED, f"git {' '.join(arguments)}: {result.stderr.strip()}")
    return result


def commit(repo, subject, body):
    """Commit what is staged in the clone. The commit is dated in UTC, as the
    times in the status file are: the time zone of the machine may change in
    the middle of a run, and the history of the file then still reads in
    one zone."""
    moment = format_time(utc_now())
    git(repo, "commit", "--quiet", "-m", subject, "-m", body,
        environment={"GIT_AUTHOR_DATE": moment, "GIT_COMMITTER_DATE": moment})


def check_server(repo):
    """The server must be a git repository in a local folder. Any address of
    a host is refused, so the script never pushes outside this machine."""
    url = git(repo, "remote", "get-url", REMOTE).stdout.strip()
    if "://" in url or not (repo / url).is_dir():
        raise StatusError(EXIT_FAILED, f"remote {REMOTE} is {url}: only a git repository in a local folder is allowed")


def bring_to_server(repo, branch):
    """Fetch the server and move the clone to it. The clone must hold no
    work of its own: no changed files and no commits the server lacks, so
    that dropping a commit later can only drop the one the script made."""
    git(repo, "fetch", "--quiet", REMOTE)
    upstream = f"{REMOTE}/{branch}"
    if git(repo, "status", "--porcelain").stdout.strip():
        raise StatusError(EXIT_FAILED, f"{repo} has changed files; the script needs a clean clone")
    ahead = git(repo, "rev-list", "--count", f"{upstream}..HEAD").stdout.strip()
    if ahead != "0":
        raise StatusError(EXIT_FAILED, f"{repo} has commits that {upstream} lacks")
    git(repo, "merge", "--quiet", "--ff-only", upstream)


def change(repo, apply, problems_file, mirror=None, journals=None, expire=True):
    """Run one change of the status file through the server.

    Before the change, every task whose lease ran out and that shows no
    movement goes back to the queue; `journals` gives, by task id, the
    journals of the agents to look at besides the working folders. With
    `expire` False nothing expires: `resume` gives such tasks back itself,
    with no failed attempt.
    `apply(data)` then checks the rule on the fresh file and changes
    it in place. It returns the commit message as (subject, body), or None
    when there is nothing to change; it raises StatusError to refuse. A
    refused push means another developer was first: the own commit is dropped
    and the change is tried again on the new file.

    The tasks that became blocked are written to the problems file. When
    the file lies in the clone (the default), it goes into the same commit
    as the status change, so the branch of the run on the server holds it;
    a file outside the clone is written once the push went through.

    With the settings of the mirror `mirror` (jira.py), every task whose
    status the change moved is then repeated there; a failure there only
    warns.
    """
    check_server(repo)
    branch = git(repo, "symbolic-ref", "--short", "HEAD").stdout.strip()
    problems_in_repo = path_in_repo(repo, problems_file)
    for _ in range(PUSH_TRIES):
        bring_to_server(repo, branch)
        data = load(repo)
        states_before = {task["id"]: (task["status"], task["started"], task["attempts"]) for task in data["tasks"]}
        blocked_before = {task["id"] for task in data["tasks"] if task["status"] == "blocked"}
        expired = expire_leases(data, journals) if expire else []
        message = apply(data)
        if expired:
            message = with_expired(message, expired)
        if message is None:
            return
        subject, body = message
        save(repo, data)
        newly_blocked = [
            task for task in data["tasks"] if task["status"] == "blocked" and task["id"] not in blocked_before
        ]
        before = git(repo, "rev-parse", "HEAD").stdout.strip()
        git(repo, "add", "--", status_in(repo).as_posix())
        if problems_in_repo is not None and newly_blocked:
            write_problems(problems_file, newly_blocked)
            git(repo, "add", "--", problems_in_repo.as_posix())
        commit(repo, subject, body)
        if git(repo, "push", "--quiet", REMOTE, f"HEAD:refs/heads/{branch}", check=False).returncode == 0:
            for task in expired:
                print(f"expired {task['id']}: {task['status']}")
            if problems_in_repo is None:
                write_problems(problems_file, newly_blocked)
            if mirror is not None:
                jira_mirror().mirror_in_jira(mirror, repo, problems_file, moved_tasks(states_before, data))
            return
        git(repo, "reset", "--quiet", "--hard", before)
    raise StatusError(EXIT_FAILED, f"the server refused the change {PUSH_TRIES} times")


def moved_tasks(states_before, data):
    """The tasks that a change moved, as (task, status before, whether the
    move counted a failed attempt): their status changed, or their start
    time, which only a claim sets and only a reset clears, so that a reset
    of a task that waits in `todo` after a reject is a move too. A task
    that the change added to the file is not a move."""
    moved = []
    for task in data["tasks"]:
        before = states_before.get(task["id"])
        if before is not None and before[:2] != (task["status"], task["started"]):
            moved.append((task, before[0], task["attempts"] > before[2]))
    return moved


def note_problem(repo, problems_file, task_id, text, later):
    """Add lines of the orchestrator about a task to the problems file
    through the server: a finding of a review, a slow task, a task that
    waits for a blocked one. `text` is one line or a list of lines; all of
    them go in one commit, as one commit and push is several seconds. In the
    clone the lines are committed and pushed like a status change; outside
    the clone they are only written."""
    texts = [text] if isinstance(text, str) else list(text)
    problems_in_repo = path_in_repo(repo, problems_file)
    check_server(repo)
    branch = git(repo, "symbolic-ref", "--short", "HEAD").stdout.strip()
    for _ in range(PUSH_TRIES):
        bring_to_server(repo, branch)
        task = find_task(load(repo), task_id)
        moment = format_time(utc_now())
        add_problem_lines(problems_file, [f"- {moment} - {task_label(task)} - {one}" for one in texts], later)
        if problems_in_repo is None:
            return
        before = git(repo, "rev-parse", "HEAD").stdout.strip()
        git(repo, "add", "--", problems_in_repo.as_posix())
        kind = "minor finding" if later else "problem"
        kinds = kind if len(texts) == 1 else f"{len(texts)} {kind}s"
        commit(
            repo,
            f"{key_prefix(task)}Status - {task['id']} {kinds}",
            f"Added to {problems_in_repo.as_posix()} for task {task['id']}:\n" + "".join(f"\n- {one}" for one in texts),
        )
        if git(repo, "push", "--quiet", REMOTE, f"HEAD:refs/heads/{branch}", check=False).returncode == 0:
            return
        git(repo, "reset", "--quiet", "--hard", before)
    raise StatusError(EXIT_FAILED, f"the server refused the change {PUSH_TRIES} times")


def commit_message(task, summary, details):
    """Subject and body of a commit that changes one task."""
    return f"{key_prefix(task)}Status - {task['id']} {summary}", details


def with_expired(message, expired):
    """The commit message of a change that also returned tasks whose lease
    ran out; without a change of its own, a message for the expiry alone."""
    details = " ".join(
        f"Task {task['id']} lease expired: no movement for {HUNG_MINUTES} min, now {task['status']}."
        for task in expired
    )
    if message is None:
        ids = ", ".join(task["id"] for task in expired)
        return f"{key_prefix(*expired)}Status - lease expired for {ids}", details
    subject, body = message
    return subject, f"{body} {details}"


# ---------------------------------------------------------------------------
# Rules shared by the commands.


def check_owner(task, owner):
    if task["owner"] != owner:
        raise StatusError(EXIT_TAKEN, f"taken: {task['id']} is held by {task['owner']}, not by {owner}")


def check_status(task, *allowed):
    if task["status"] not in allowed:
        raise StatusError(
            EXIT_NOT_ALLOWED, f"{task['id']} is {task['status']}; allowed only from {', '.join(allowed)}"
        )


def back_to_queue(task, failed, reason):
    """Return a task to `todo`. A failed attempt is counted; when the count
    reaches the limit the task is blocked with the reason instead. A
    release that is no failure counts nothing and keeps its reason, when it
    has one, for the next attempt: for example a merge conflict only in
    shared documents."""
    task["owner"] = None
    task["workspace"] = None
    task["lease_until"] = None
    task["report"] = None
    if not failed:
        task["status"] = "todo"
        if reason:
            task["reason"] = reason
        return
    task["attempts"] += 1
    task["reason"] = reason
    if task["attempts"] >= attempts_per_task():
        task["status"] = "blocked"
        task["reason"] = f"{reason}; failed attempts: {task['attempts']}"
    else:
        task["status"] = "todo"


# ---------------------------------------------------------------------------
# Signs of movement of a task in progress: its working folder and the
# journal of its agent. The limits are HUNG_MINUTES, STUCK_REPEATS and
# STUCK_WINDOW at the top of the script.


def moment_of_seconds(seconds):
    """A moment given in seconds since 1970 (a file time, a commit time), in
    UTC and to the second, like every time of the status file."""
    return datetime.datetime.fromtimestamp(int(seconds), datetime.timezone.utc)


def newest_change_in_folder(folder):
    """The moment of the newest change of a file or a folder inside `folder`,
    the git data aside; None when the folder is missing. A build, an edit
    and a log that grows all change the time of their files."""
    newest = None
    waiting = [Path(folder)]
    while waiting:
        try:
            entries = list(os.scandir(waiting.pop()))
        except OSError:
            continue
        for entry in entries:
            if entry.name == ".git":
                continue
            try:
                changed = entry.stat(follow_symlinks=False).st_mtime
                if entry.is_dir(follow_symlinks=False):
                    waiting.append(Path(entry.path))
            except OSError:
                continue
            newest = changed if newest is None or changed > newest else newest
    return None if newest is None else moment_of_seconds(newest)


def last_commit_in_folder(folder):
    """The moment of the last commit in a working folder; None when the
    folder is missing or is not in git."""
    if not Path(folder).is_dir():
        return None
    result = subprocess.run(
        ["git", "-C", str(folder), "log", "-1", "--format=%ct"],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    text = result.stdout.strip()
    return moment_of_seconds(text) if result.returncode == 0 and text.isdigit() else None


def journal_steps(path):
    """The steps of the journal of an agent, in order: for every tool call
    that got its answer, (the moment of the answer, the call, the answer,
    True when the call failed).

    The journal is a file of JSON lines that the coding assistant writes
    for every agent: a line of the agent holds its tool calls (`tool_use`,
    with an id, a name and the input), the next line the answers
    (`tool_result`, with that id, the text and `is_error`). A line that cannot be read is
    skipped: the journal is not ours, and its last line may be half
    written. A missing journal has no steps."""
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    calls = {}
    steps = []
    for line in lines:
        try:
            entry = json.loads(line)
            content = entry["message"]["content"]
        except (ValueError, KeyError, TypeError):
            continue
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                calls[block.get("id")] = json.dumps([block.get("name"), block.get("input")], sort_keys=True)
            elif block.get("type") == "tool_result":
                moment = journal_time(entry.get("timestamp"))
                if moment is not None:
                    call = calls.get(block.get("tool_use_id"), "")
                    steps.append((moment, call, result_text(block.get("content")), bool(block.get("is_error"))))
    return steps


def journal_time(text):
    """The moment of a line of a journal ("2026-12-24T01:45:02.796Z"), to
    the second; None when there is none."""
    try:
        moment = datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment.astimezone(datetime.timezone.utc).replace(microsecond=0)


def result_text(content):
    """The text of the answer of a tool call: a string, or a list of blocks
    of which the text ones count."""
    if isinstance(content, list):
        return "\n".join(block.get("text", "") for block in content if isinstance(block, dict))
    return str(content or "")


def last_new_step(steps):
    """The moment of the last step that does not repeat the step before it
    exactly: the same call with the same answer, again and again, is a
    wait that goes nowhere, not movement. None without steps."""
    newest = None
    before = None
    for moment, call, answer, failed in steps:
        if (call, answer, failed) != before:
            newest = moment
        before = (call, answer, failed)
    return newest


def repeated_error(steps):
    """The error an agent is stuck on: of its last STUCK_WINDOW steps,
    STUCK_REPEATS or more failed with the same answer as the last failed
    one. Returns (the error, how many times), or None."""
    failures = [answer for _, _, answer, failed in steps[-STUCK_WINDOW:] if failed]
    if not failures:
        return None
    count = failures.count(failures[-1])
    return (failures[-1], count) if count >= STUCK_REPEATS else None


def last_movement(task, journals=()):
    """The moment of the last sign of movement of a task: a change in its
    working folder, a commit there, a new step in a journal of its agent.
    A journal without steps yet counts by the time of its file. None when
    there is no sign at all: no working folder and no journal."""
    moments = []
    if task.get("workspace"):
        moments += [newest_change_in_folder(task["workspace"]), last_commit_in_folder(task["workspace"])]
    for journal in journals:
        steps = journal_steps(journal)
        if steps:
            moments.append(last_new_step(steps))
        elif Path(journal).is_file():
            moments.append(moment_of_seconds(Path(journal).stat().st_mtime))
    moments = [moment for moment in moments if moment is not None]
    return max(moments) if moments else None


def lease_from_movement(task, journals=()):
    """The lease that the signs of movement of a task give it: its last
    movement plus HUNG_MINUTES; None when there are no signs."""
    moved = last_movement(task, journals)
    return None if moved is None else moved + datetime.timedelta(minutes=HUNG_MINUTES)


def developer_back(task):
    """True when the developer of the current take of a task is back: the
    report its claim named is there, written after the claim. A report of
    an earlier take, or left by another run in the same folder, is older
    than the claim and does not count."""
    if not task.get("report") or not task.get("taken"):
        return False
    try:
        written = Path(task["report"]).stat().st_mtime
    except OSError:
        return False
    return moment_of_seconds(written) >= parse_time(task["taken"])


def expire_leases(data, journals=None):
    """Return to the queue, as a failed attempt, every task in progress whose
    lease ran out and whose signs of movement give no later lease: it is
    hung. A task that moved meanwhile keeps working; its lease in the file
    moves on with the next renew. A task whose developer is back with its
    report is never hung: it waits for the merge and the check of the
    orchestrator, which no movement of the developer shows. `journals` gives,
    by task id, the journals of the agents. Returns the tasks that went
    back."""
    journals = journals or {}
    now = utc_now()
    expired = []
    for task in data["tasks"]:
        if task["status"] != "in_progress" or not task["lease_until"] or parse_time(task["lease_until"]) > now:
            continue
        if developer_back(task):
            continue
        lease = lease_from_movement(task, journals.get(task["id"], journals.get(slug(task["id"]), ())))
        if lease is not None and lease > now:
            continue
        back_to_queue(task, True, HUNG_REASON)
        expired.append(task)
    return expired


# ---------------------------------------------------------------------------
# Commands.


def phases_of_cards(cards):
    """The phases of the cards, in the order of their first card."""
    phases = []
    for card in cards:
        if phase_of_card(card) not in phases:
            phases.append(phase_of_card(card))
    return phases


def phase_finished_in_file(data, cards, phase):
    """True when the status file says that the phase is over: its checkpoint
    is done, or, for a phase without a checkpoint, every task of it is in
    the file and done. A task moved out of a finished phase, such as one
    that waits for a task of a later phase, is not lost: `init` adds it as
    a dependency of the task that needs it."""
    statuses = {task["id"]: task["status"] for task in data["tasks"]}
    of_phase = [card for card in cards if phase_of_card(card) == phase]
    ids = [card["id"] for card in of_phase if not is_review(card)]
    # A review card not in the file yet, as for a phase finished before the
    # script added reviews, leaves the phase to its tasks.
    checkpoints = [card["id"] for card in of_phase
                   if is_checkpoint(card["id"]) and (not is_review(card) or card["id"] in statuses)]
    if checkpoints:
        return all(statuses.get(task_id) == "done" for task_id in checkpoints)
    return all(statuses.get(task_id) == "done" for task_id in ids)


def tasks_to_add(data, cards, phases, finished_before):
    """The cards to add to the status file for the phases, with the status
    each one gets, in the order of the cards: [(card, status, reason)].

    Every task of the phases is needed, and every task that a needed task
    depends on, whatever its phase, as long as the needed task is not done:
    the dependencies of a done task no longer matter. A needed task that is
    not in the file yet is added as `todo`, or as `done` when --done names
    it. Its phase alone never makes a task done: a phase is not always over
    before the next one starts, since a task may be moved to a later phase
    and wait for a task of it."""
    by_id = {card["id"]: card for card in cards}
    present = {task["id"]: task for task in data["tasks"]}
    needed = set()
    waiting = [card["id"] for card in cards if phase_of_card(card) in phases]
    while waiting:
        task_id = waiting.pop()
        if task_id in needed:
            continue
        needed.add(task_id)
        done_already = task_id in present and present[task_id]["status"] == "done"
        if task_id in finished_before or done_already or task_id not in by_id:
            continue
        waiting.extend(by_id[task_id]["deps"])
    if not finished_before <= needed:
        raise StatusError(
            EXIT_USAGE,
            f"not tasks of phases {', '.join(phases)} or of their dependencies: "
            f"{', '.join(sorted(finished_before - needed))}",
        )
    added = []
    for card in cards:
        if card["id"] not in needed or card["id"] in present:
            continue
        if card["id"] in finished_before:
            added.append((card, "done", DONE_BEFORE_FILE_REASON))
        elif is_review(card) and card["deps"] and all(
                present.get(dep, {}).get("status") == "done" for dep in card["deps"]):
            added.append((card, "done", REVIEW_BEFORE_REASON))
        else:
            added.append((card, "todo", None))
    return added


def sync_tasks(data, cards):
    """Bring the tasks of the status file to the cards by the hashes of
    their text, and return the tasks that became stale and those that came
    back: (gone, back).

    A task whose hash a card has stays with its status; its marker, phase,
    dependencies and files are taken from the card again, its key in the
    tracker stays. A task whose hash no card has, as the text of its task
    changed or the task was removed, moves to the stale tasks of the file:
    it is not deleted. A
    stale task whose text is there again, as after an edit was undone,
    comes back with its status. A task of a file of version 2 has no hash
    yet: it gets the one of the card with its marker."""
    by_hash = {card["hash"]: card for card in cards}
    by_marker = {card["id"]: card for card in cards}
    moment = format_time(utc_now())
    current, stale, gone = [], list(data.get(STALE_KEY) or []), []
    for task in data["tasks"]:
        if task.get("hash") is None and task["id"] in by_marker:
            task["hash"] = by_marker[task["id"]]["hash"]
        if task.get("hash") in by_hash and all(other["hash"] != task["hash"] for other in current):
            current.append(task)
        else:
            task["stale_since"] = moment
            stale.append(task)
            gone.append(task)
    back = []
    for card in cards:
        if any(task["hash"] == card["hash"] for task in current):
            continue
        old = next((task for task in reversed(stale) if task.get("hash") == card["hash"]), None)
        if old is not None:
            stale.remove(old)
            old.pop("stale_since", None)
            order = {other["hash"]: number for number, other in enumerate(cards)}
            later = next((number for number, task in enumerate(current) if order[task["hash"]] > order[old["hash"]]),
                         len(current))
            current.insert(later, old)
            back.append(old)
    for task in current:
        card = by_hash[task["hash"]]
        task.update(
            id=card["id"], phase=phase_of_card(card),
            deps=list(card["deps"]), files=list(card.get("files", [])),
        )
    data["tasks"] = current
    data[STALE_KEY] = stale
    data[PHASE_ORDER_KEY] = phases_of_cards(cards)
    return gone, back


def file_snapshot(data):
    """The tasks of the status file as text, to see whether a command
    changed anything."""
    return json.dumps(
        [task_map(data["tasks"]), task_map(data.get(STALE_KEY) or []), data.get(INDEX_KEY), data.get(PHASES_KEY),
         data.get(PHASE_ORDER_KEY)],
        sort_keys=True,
    )


def sync_details(gone, back):
    """The sentences of a commit message on the tasks that became stale or
    came back."""
    text = ""
    if gone:
        text += f" Stale, their text is no longer in the cards: {', '.join(task['id'] for task in gone)}."
    if back:
        text += f" Back with their status, their text is in the cards again: {', '.join(task['id'] for task in back)}."
    return text


def init_message(phases, added, gone=(), back=(), opened=()):
    """The commit message of an init through the server."""
    todo = [card["id"] for card, status, _ in added if status == "todo"]
    done = [card["id"] for card, status, _ in added if status == "done"]
    body = f"The tasks of phases {', '.join(phases) or 'none'} come from the cards into the status file."
    if todo:
        body += f" Added as todo: {', '.join(todo)}."
    if done:
        body += f" Added as done, finished before the status file: {', '.join(done)}."
    body += sync_details(gone, back) + phase_details(opened)
    if not added:
        return f"{key_prefix(*gone, *back)}Status - tasks brought to the cards", body
    return f"Status - tasks of phases {', '.join(phases)} added", body


def init_phases(data, cards, arguments):
    """The phases that an init adds the tasks of."""
    if arguments.all:
        # A file without tasks is the first start: no phase is finished yet.
        # A phase done before the orchestrator is named with --done.
        return [phase for phase in phases_of_cards(cards) if not phase_finished_in_file(data, cards, phase)]
    phases = list(dict.fromkeys(arguments.phase))
    empty = [phase for phase in phases if phase not in phases_of_cards(cards)]
    if empty:
        raise StatusError(EXIT_USAGE, f"the cards have no tasks of phase {', '.join(empty)}")
    return phases


def follow_tickets(data, new_tasks):
    """A new task whose marker a stale task had, as after a change of its
    text, keeps the issue of the stale task: the same issue follows the
    task, and `jira` gives it the new text. When that update fails, `jira`
    closes the issue and opens a new one."""
    for task in new_tasks:
        old = next((one for one in reversed(data.get(STALE_KEY) or [])
                    if one["id"] == task["id"] and one.get("key") and not one.get("ticket_closed")), None)
        if old is None:
            continue
        task["key"] = old["key"]
        # The issue shows the old task: `jira` gives it the new text.
        task["ticket_hash"] = old.get("ticket_hash") or old.get("hash")
        task["ticket_phase"] = old.get("ticket_phase")


def command_init(repo, arguments):
    """Bring the tasks of the status file to the cards by their hashes (see
    `sync_tasks`), then add the tasks of the phases from the cards, as
    `todo`, with the tasks of other phases they depend on that are not done
    yet. Tasks whose text did not change keep their status, so a second
    init changes nothing. --done marks tasks, of the phases or of their
    dependencies, that were finished before the status file existed. --all
    takes every phase of the cards that the file does not show as
    finished; with a file without tasks, the first start, that is every
    phase, so a run seeds its statuses by itself.

    Without --commit, writes the file in the folder, no commit. With
    --commit, the change goes through the server like every other one:
    fetch, add, commit, push; nothing to add makes no commit."""
    tasks_file = repo / in_tasks_folder(repo, TASKS_FILE)
    cards = read_cards(tasks_file)
    finished_before = set(arguments.done or [])
    result = {"phases": [], "added": [], "gone": [], "back": [], "opened": []}

    def apply(data):
        before = file_snapshot(data)
        gone, back = sync_tasks(data, cards)
        opened = reopen_changed_phases(data, tasks_file.parent, cards)
        phases = init_phases(data, cards, arguments)
        added = tasks_to_add(data, cards, phases, finished_before)
        new_tasks = [new_task(card, status, reason) for card, status, reason in added]
        data["tasks"].extend(new_tasks)
        follow_tickets(data, new_tasks)
        record_finished_phases(data, tasks_file.parent, cards)
        result.update(phases=phases, added=added, gone=gone, back=back, opened=opened)
        if file_snapshot(data) == before:
            return None
        return init_message(phases, added, gone, back, opened)

    if arguments.commit:
        change(repo, apply, problems_path(arguments, repo), arguments.mirror)
    else:
        data = load(repo)
        apply(data)
        save(repo, data)
    for phase in result["phases"]:
        print(f"phase {phase}: {sum(phase_of_card(card) == phase for card in cards)} tasks")
    if not result["phases"]:
        print("every phase of the cards is finished in the status file")
    names = ", ".join(card["id"] for card, _, _ in result["added"]) or "nothing"
    print(f"added to {repo / status_in(repo)}: {names}")
    print_sync(result["gone"], result["back"])
    print_opened(result["opened"])


def print_sync(gone, back):
    if gone:
        print(f"stale, their text changed or is gone: {', '.join(task['id'] for task in gone)}")
    if back:
        print(f"back with their status: {', '.join(task['id'] for task in back)}")


FENCE_PATTERN = re.compile(r"```[\w-]*[ \t]*\r?\n(.*?)\r?\n[ \t]*```", re.S)


def index_answer(text):
    """The JSON of the answer of the agent that reads the tasks, also when
    the answer came inside a fence of Markdown (```json ... ```)."""
    try:
        return json.loads(text)
    except ValueError:
        fenced = FENCE_PATTERN.search(text)
        if not fenced:
            raise
        return json.loads(fenced.group(1))


def command_index(repo, arguments):
    """Keep in the status file where each task starts and ends, as the agent
    that reads the tasks found it (`task-finder`), with the hash of every
    task: the index that every other command reads the cards by. The file
    of the agent (--from) is JSON: a list of {"file", "marker", "start",
    "end"}, or an object with this list under "tasks"; "file" is the name of
    a file of the tasks, tasks.md by default, "start" and "end" are its
    first and last line, counted from 1. A wrong index stops the run (exit
    2) and names every problem. Then the tasks of the file are brought to
    the cards by their hashes, as `init` does.

    With --check, only says whether the files of the tasks changed since the
    index was made: "fresh", and the agent need not read them again, or
    "changed"; it ends with 0 in both cases."""
    tasks_file = repo / in_tasks_folder(repo, TASKS_FILE)
    if arguments.check:
        print("fresh" if index_fresh(tasks_file, load(repo).get(INDEX_KEY)) else "changed")
        return
    if not arguments.from_file:
        raise StatusError(EXIT_USAGE, "index needs --from <file of the agent> or --check")
    try:
        entries = index_answer(Path(arguments.from_file).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise StatusError(EXIT_USAGE, f"cannot read the index {arguments.from_file}: {error}") from error
    index = check_index(tasks_file, entries)
    cards = read_cards(tasks_file, index)
    result = {"gone": [], "back": [], "opened": []}

    def apply(data):
        before = file_snapshot(data)
        data[INDEX_KEY] = index
        result["gone"], result["back"] = sync_tasks(data, cards)
        result["opened"] = reopen_changed_phases(data, tasks_file.parent, cards)
        record_finished_phases(data, tasks_file.parent, cards)
        if file_snapshot(data) == before:
            return None
        markers = ", ".join(card["id"] for card in cards)
        body = f"The tasks of the cards, as the agent that reads them found them: {markers}." + sync_details(
            result["gone"], result["back"]
        ) + phase_details(result["opened"])
        return f"{key_prefix(*result['gone'], *result['back'])}Status - index of {len(cards)} tasks", body

    if arguments.commit:
        change(repo, apply, problems_path(arguments, repo), arguments.mirror)
    else:
        data = load(repo)
        apply(data)
        save(repo, data)
    found = [card for card in cards if not is_review(card)]
    print(f"{len(found)} tasks: {', '.join(card['id'] for card in found)}")
    print_sync(result["gone"], result["back"])
    print_opened(result["opened"])


def command_card(repo, arguments):
    """Print where the text of a task is and the text itself: the first line
    `<file> <start>-<end>` (the file in the folder of the tasks, its lines
    from 1), then the lines of the task as they are."""
    tasks_file = repo / in_tasks_folder(repo, TASKS_FILE)
    for card in read_cards(tasks_file):
        if arguments.id in (card["id"], slug(card["id"])) and is_review(card):
            print("review of the phase, made by the orchestrator: no file")
            print("\n".join(review_lines(card)))
            return
        if arguments.id in (card["id"], slug(card["id"])):
            print(f"{(tasks_file.parent / card['file']).as_posix()} {card['start']}-{card['end']}")
            print("\n".join(file_lines(tasks_file.parent / card["file"])[card["start"] - 1 : card["end"]]))
            return
    raise StatusError(EXIT_USAGE, f"no task {arguments.id} in the cards")


def command_key(repo, arguments):
    """Print the key of a task in the tracker: the one of the issue the
    orchestrator opened for it; with --phase, the key of the issue of that
    phase; an empty line when there is none, as always without a tracker."""
    data = load(repo)
    if arguments.phase is not None:
        print((phase_records(data).get(arguments.phase) or {}).get("key") or "")
        return
    if arguments.id is None:
        raise SystemExit("key: name a task, or a phase with --phase")
    print(find_task(data, arguments.id).get("key") or "")


def command_slug(repo, arguments):
    """Print the name of a task in the names of branches, logs and files."""
    print(slug(arguments.id))


def command_ready(repo, arguments):
    """Print the tasks that can be taken now, one per line: `todo` with every
    dependency done; with --phase, only the tasks of that phase. Reads the
    file as it is in the clone."""
    for task in ready_tasks(load(repo), arguments.phase):
        print(slug(task["id"]))


# The states of a phase that `phases` prints.
PHASE_FINISHED = "finished"
PHASE_OPEN = "open"
PHASE_WAITING = "waiting"


def phase_state(data, cards, phase):
    """The state of a phase in the status file:

    finished  its checkpoint is done, or, without a checkpoint card, every
              task of it is done (as `init --all` reads it);
    open      a task of it can be taken, is in progress or waits in the
              test; also a phase with no task in the file yet, as `init`
              adds its tasks;
    waiting   none of its tasks can move now: they are blocked, or wait
              for tasks that are not done."""
    if phase_finished_in_file(data, cards, phase):
        return PHASE_FINISHED
    tasks = [task for task in data["tasks"] if task["phase"] == phase]
    if not tasks:
        return PHASE_OPEN
    if any(task["status"] in ("in_progress", "test") for task in tasks) or ready_tasks(data, phase):
        return PHASE_OPEN
    return PHASE_WAITING


def command_phases(repo, arguments):
    """Print the phases of the cards in the order of their first card, one
    per line with its state: "1 finished", "2 open", "3 waiting". Reads the
    file as it is in the clone; the script that starts a session of the
    orchestrator for each phase takes the first phase that is not finished."""
    cards = read_cards(repo / in_tasks_folder(repo, TASKS_FILE))
    data = load(repo)
    for phase in phases_of_cards(cards):
        print(f"{phase} {phase_state(data, cards, phase)}")


def command_shared(repo, arguments):
    """Say whether every file is one of the shared documents of tasks.md:
    "shared", or "not shared: " and the files that are not. The
    orchestrator gives it the files of a merge conflict: a conflict only in
    shared documents is not a failure of the task. It only reads, so it
    ends with 0 in both cases; without the paragraph no file is shared."""
    shared = shared_documents(repo / in_tasks_folder(repo, TASKS_FILE))
    own = [name for name in arguments.files if not is_shared(name, shared)]
    print(f"not shared: {', '.join(own)}" if own else "shared")


def command_next(repo, arguments):
    """Print the tasks to start now, one per line: ready tasks, at most --max
    running at once, none touching a file of another running task apart
    from the shared documents of tasks.md. First
    returns to the queue every task whose lease ran out, through the server.
    Prints nothing when no task can start; then `ready` and the phase check
    tell whether the phase waits for a running task or is stuck."""
    if arguments.max < 1:
        raise StatusError(EXIT_USAGE, "--max must be at least 1")

    def apply(data):
        return None

    change(repo, apply, problems_path(arguments, repo), arguments.mirror)
    shared = shared_documents(repo / in_tasks_folder(repo, TASKS_FILE))
    for task in tasks_to_start(load(repo), arguments.phase, arguments.max, shared):
        print(slug(task["id"]))


def command_claim(repo, arguments):
    """Take a task: `in_progress`, the owner, the place of the work, the
    time and the lease; the first claim also sets the start time, which
    stays for the later attempts. A task of another owner is "taken"
    (exit 3); a task whose dependencies are not done, or that is not
    `todo`, cannot be taken (exit 4).

    Every claim is a take with a number of its own: 1, 2, 3 ... It is not
    the attempt: a task that came back with no failed attempt, as after a
    conflict only in shared documents, keeps its attempt but gets a new
    take. The take names the report and the logs of its developer, so that no
    take writes over the files of another.

    With --logs, the folder of the logs of the run, the claim names the
    report of the developer of this take, `<id>-<take>-developer.md` there; a
    relative folder is a path from the main folder of the product, like a
    tester log. Once that report is there, the task is never hung: the
    developer is done, and the orchestrator merges and checks its work."""
    owner = arguments.owner
    result = {}
    logs = None
    if arguments.logs:
        logs = Path(arguments.logs)
        if not logs.is_absolute():
            logs = product_root() / logs

    def apply(data):
        task = find_task(data, arguments.id)
        if task["status"] in ("in_progress", "test") and task["owner"] != owner:
            check_owner(task, owner)
        check_status(task, "todo")
        if not dependencies_done(data, task):
            raise StatusError(EXIT_NOT_ALLOWED, f"{task['id']}: dependencies not done: {', '.join(task['deps'])}")
        waiting_for = earlier_phase_open(data, task)
        if waiting_for is not None:
            raise StatusError(EXIT_NOT_ALLOWED, f"{task['id']}: phase {waiting_for} before it is not finished")
        mode = mode_of(data, task["phase"])
        data.setdefault("modes", {})[task["phase"]] = mode
        now = utc_now()
        task.update(
            status="in_progress",
            owner=owner,
            workspace=arguments.workspace,
            taken=format_time(now),
            lease_until=format_time(now + datetime.timedelta(seconds=arguments.lease_seconds)),
            takes=task["takes"] + 1,
            started=task["started"] or format_time(now),
        )
        task["report"] = None
        if arguments.logs:
            task["report"] = (logs / f"{slug(task['id'])}-{task['takes']}-developer.md").as_posix()
        result.update(take=task["takes"], report=task["report"])
        return commit_message(
            task,
            f"claimed by {owner}",
            f"Task {task['id']} moves from todo to in_progress. Owner: {owner}. Take: {task['takes']}. "
            f"Workspace: {arguments.workspace}. Report: {task['report']}. Lease until {task['lease_until']}. "
            f"Test mode of phase {task['phase']}: {mode}.",
        )

    change(repo, apply, problems_path(arguments, repo), arguments.mirror)
    line = f"claimed {arguments.id} for {owner}, take {result['take']}"
    if result["report"]:
        line += f", report {result['report']}"
    print(line)


def command_renew(repo, arguments):
    """Look at the signs of movement of an own task in progress; the
    orchestrator calls it at every look at a task while its developer is out.
    It prints one line, and the first word says what was found:

        renewed    the task moved: its lease is the last movement plus
                   HUNG_MINUTES
        waiting    nothing new since the last renew; the line says when
                   the lease runs out
        back       the report of the developer of this take is there: the
                   developer is done, and the task waits for the merge and the
                   check; it is not hung, and nothing changes
        stuck      the journal of the agent shows the same error again and
                   again: the task is blocked with that error
        hung       no movement for HUNG_MINUTES: the task went back to the
                   queue with one failed attempt, or is blocked on the last

    Without a working folder and a journal there are no signs to look at,
    and the call itself counts as one, as from a developer that renews its
    own lease."""
    journals = list(arguments.journal or [])
    result = {}

    def apply(data):
        task = find_task(data, arguments.id)
        hung = task["status"] in ("todo", "blocked") and (task["reason"] or "").startswith(HUNG_REASON)
        if hung and task["owner"] is None:
            result["line"] = f"hung {task['id']}: {task['status']}, failed attempts: {task['attempts']}"
            return None
        check_status(task, "in_progress")
        check_owner(task, arguments.owner)
        if developer_back(task):
            result["line"] = (
                f"back {task['id']}: the report of its developer is there, {task['report']}; "
                "the task waits for the merge and the check, and is not hung"
            )
            return None
        stuck = repeated_error([step for journal in journals for step in journal_steps(journal)])
        if stuck:
            error, count = stuck
            first_line = next((line.strip() for line in error.splitlines() if line.strip()), "no text")[:200]
            reason = f"stuck: the same error {count} times in the last {STUCK_WINDOW} steps of the agent: {first_line}"
            task.update(status="blocked", lease_until=None, reason=reason)
            result["line"] = f"stuck {task['id']}: blocked, {reason}"
            return commit_message(
                task, "blocked", f"Task {task['id']} moves from in_progress to blocked. Reason: {reason}."
            )
        lease = lease_from_movement(task, journals)
        if lease is None:
            lease = utc_now() + datetime.timedelta(minutes=HUNG_MINUTES)
        if lease <= parse_time(task["lease_until"]):
            result["line"] = f"waiting {task['id']}: no new movement; the lease runs out at {task['lease_until']}"
            return None
        task["lease_until"] = format_time(lease)
        result["line"] = f"renewed {task['id']} until {task['lease_until']}"
        return commit_message(
            task,
            "lease renewed",
            f"Task {task['id']} of {arguments.owner} moved; it is held until {task['lease_until']}, "
            f"{HUNG_MINUTES} min after its last movement.",
        )

    change(repo, apply, problems_path(arguments, repo), arguments.mirror, {arguments.id: journals})
    print(result["line"])


def command_release(repo, arguments):
    """Give an own task back: `todo` again. With --failed the attempt is
    counted and its reason kept; the last allowed attempt blocks the task.
    Without --failed nothing is counted, and a reason, when given, is kept
    for the next attempt."""
    if arguments.failed and not arguments.reason:
        raise StatusError(EXIT_USAGE, "--failed needs --reason")
    result = {}

    def apply(data):
        task = find_task(data, arguments.id)
        check_status(task, "in_progress", "test")
        check_owner(task, arguments.owner)
        before = task["status"]
        back_to_queue(task, arguments.failed, arguments.reason)
        result["status"] = task["status"]
        return commit_message(
            task,
            f"released by {arguments.owner}",
            f"Task {task['id']} moves from {before} to {task['status']}. "
            f"Failed attempts: {task['attempts']}. Reason: {task['reason']}.",
        )

    change(repo, apply, problems_path(arguments, repo), arguments.mirror)
    print(f"released {arguments.id}: {result['status']}")


# A break is not a failure: a task in progress when a session of the
# orchestrator ended has nobody working on it in the next session, as an
# agent in the background ends with the session that started it, but its
# developer did not fail. Only a developer that is silent while the
# orchestrator is alive costs an attempt (`expire_leases`).
RESUMED_REASON = "the session of the orchestrator ended before the task: it starts again, no failed attempt"


def command_resume(repo, arguments):
    """At the start of a session of the orchestrator, before any other
    command that changes the file: every task in progress, of an earlier
    session, goes back to `todo` without a failed attempt, even when its
    lease ran out during the break. Its branch stays, and the next attempt
    goes on from it."""
    result = []

    def apply(data):
        back = [task for task in data["tasks"] if task["status"] == "in_progress"]
        for task in back:
            back_to_queue(task, False, RESUMED_REASON)
        result.extend(task["id"] for task in back)
        if not back:
            return None
        return (f"{key_prefix(*back)}Status - tasks of an earlier session back to todo",
                f"A new session of the orchestrator: {', '.join(result)} go back to todo, no failed attempt.")

    change(repo, apply, problems_path(arguments, repo), arguments.mirror, expire=False)
    print(f"back to todo, no failed attempt: {', '.join(result)}" if result else "no task in progress")


def command_expire(repo, arguments):
    """Return to the queue every task in progress whose lease ran out. Every
    changing command does it as well; this one does only that."""

    def apply(data):
        return None

    change(repo, apply, problems_path(arguments, repo), arguments.mirror)


def command_test(repo, arguments):
    """Hand an own task in for the tester: `test`. The lease ends here; the
    task waits for the tester, who either accepts it with `done` or sends it
    back with `reject`."""

    def apply(data):
        task = find_task(data, arguments.id)
        check_status(task, "in_progress")
        check_owner(task, arguments.owner)
        task.update(status="test", lease_until=None)
        return commit_message(
            task, "handed in for the test", f"Task {task['id']} moves from in_progress to test. Owner: {arguments.owner}."
        )

    change(repo, apply, problems_path(arguments, repo), arguments.mirror)
    print(f"test {arguments.id}")


def command_to_test(repo, arguments):
    """Print the tasks that wait for the tester, one per line: `test`, in
    the order of the file, which is the order of the dependencies. First
    brings the clone to the server and returns every task whose lease ran
    out. In the mode "phase" these are the tasks to check before the
    checkpoint; the tester checks them in this order, since a task is
    accepted only when its dependencies are."""

    def apply(data):
        return None

    change(repo, apply, problems_path(arguments, repo), arguments.mirror)
    for task in load(repo)["tasks"]:
        if (not arguments.phase or task["phase"] == arguments.phase) and task["status"] == "test":
            print(slug(task["id"]))


def command_reject(repo, arguments):
    """The tester did not accept a task: from `test` back to `todo` with the
    reason, and one failed attempt counted; the last allowed attempt blocks
    the task. Whoever runs the tester may call it, as the owner of the task
    may be gone."""
    result = {}

    def apply(data):
        task = find_task(data, arguments.id)
        check_status(task, "test")
        back_to_queue(task, True, arguments.reason)
        result["status"] = task["status"]
        return commit_message(
            task,
            "rejected by the tester",
            f"Task {task['id']} moves from test to {task['status']}. "
            f"Failed attempts: {task['attempts']}. Reason: {task['reason']}.",
        )

    change(repo, apply, problems_path(arguments, repo), arguments.mirror)
    print(f"rejected {arguments.id}: {result['status']}")


def command_problem(repo, arguments):
    """Add a line of the orchestrator about a task to the problems file:
    at the top what waits for a person, with --later a minor finding. The
    status of the task does not change."""
    note_problem(repo, problems_path(arguments, repo), arguments.id, arguments.text, arguments.later)
    print(f"problem noted for {arguments.id}")


def command_block(repo, arguments):
    """Stop a task with a reason; a person decides what happens next. Any
    owner may block, since a stuck task may have no live owner."""

    def apply(data):
        task = find_task(data, arguments.id)
        check_status(task, "todo", "in_progress", "test")
        before = task["status"]
        task.update(status="blocked", lease_until=None, reason=arguments.reason)
        return commit_message(
            task, "blocked", f"Task {task['id']} moves from {before} to blocked. Reason: {arguments.reason}."
        )

    change(repo, apply, problems_path(arguments, repo), arguments.mirror)
    print(f"blocked {arguments.id}")


# The lines of the result in a tester log, after the spaces at both ends of
# a line are cut off. The log of one task holds "Reason: ..." and
# "Verdict: ..."; the log of the check of a phase holds them with the id of
# each card, "Reason 1.2: ..." and "Verdict 1.2: ...". A line "Not
# verified" may also be an item of a Markdown list.
TASK_LOG = "task"
PHASE_LOG = "phase"
VERDICTS = ("done", "not done")
# The id in these lines is the name of the task in the jobs of the agents:
# the marker, or the name `slug` gives a marker with other characters.
LOG_ID = r"[^\s:]+"
VERDICT_LINE = re.compile(rf"^Verdict(?:\s+(?P<id>{LOG_ID}))?:\s*(?P<verdict>.*)$")
REASON_LINE = re.compile(rf"^Reason(?:\s+(?P<id>{LOG_ID}))?:\s*(?P<text>.*)$")
BUILD_LINE = re.compile(r"^Build:\s*(?P<build>passed|failed)$")
PHASE_VERDICT_LINE = re.compile(r"^Phase verdict:\s*(?P<verdict>.*)$")
NOT_VERIFIED_LINE = re.compile(rf"^(?:[-*]\s+)?Not verified(?:\s+(?P<id>{LOG_ID}))?:\s*(?P<text>.+)$")


def read_tester_log(text, ids=(), kind=None):
    """What a tester log says, as a dictionary:

        kind           "task" (one task or a checkpoint) or "phase"
        build          "passed", "failed", or None when the line is missing
        verdicts       {id: {"verdict": "done" or "not done",
                             "reason": the text of its reason, or None}}
        phase_verdict  in the log of a phase: "done", "not done" or None
        not_verified   [{"id": the card, or None, "text": what}]
        missing        what the log lacks or holds wrong, one sentence
                       each; empty when the log is complete

    `ids` are the tasks of the log: the one task, or the cards of the check
    of a phase. `kind` is "task" or "phase" when the caller knows it from
    the job given to the tester; with None, a log that has a line
    "Verdict <id>: ..." is the log of a phase.

    The rules are strict, so that no verdict comes from a line in the
    middle of the text. In the log of one task the verdict is the last line
    that is not empty, and the line just before it is the reason; a log
    with another last line gives no verdict. In the log of a phase each
    card has its own lines, the last one of a card counts, and a line
    "Verdict: done" without an id makes the log accept no card. The hook
    that stops the tester and the command `done` both read the log here:
    the hook keeps the tester working while `missing` is not empty, `done`
    accepts a task only by its entry in `verdicts`."""
    lines = [line.strip() for line in text.lstrip("\ufeff").splitlines()]
    lines = [line for line in lines if line]
    if kind is None:
        verdict_lines = [VERDICT_LINE.match(line) for line in lines]
        names_a_card = any(match and match.group("id") for match in verdict_lines)
        kind = PHASE_LOG if names_a_card else TASK_LOG
    result = {"kind": kind, "build": None, "verdicts": {}, "phase_verdict": None, "not_verified": [], "missing": []}
    for line in lines:
        build = BUILD_LINE.match(line)
        if build:
            result["build"] = build.group("build")
        not_verified = NOT_VERIFIED_LINE.match(line)
        if not_verified:
            result["not_verified"].append({"id": not_verified.group("id"), "text": not_verified.group("text")})
    if result["build"] is None:
        result["missing"].append('no line "Build: passed" or "Build: failed"')
    if kind == PHASE_LOG:
        read_phase_verdicts(lines, list(ids), result)
    else:
        read_task_verdict(lines, ids[0] if ids else "", result)
    return result


def read_task_verdict(lines, task_id, result):
    """Add to `result` the verdict of the log of one task: its last line,
    with the reason on the line before it."""
    last = VERDICT_LINE.match(lines[-1]) if lines else None
    if not last or last.group("id") or last.group("verdict") not in VERDICTS:
        result["missing"].append('no last line "Verdict: done" or "Verdict: not done"')
        return
    reason = REASON_LINE.match(lines[-2]) if len(lines) > 1 else None
    if not reason or reason.group("id") or not reason.group("text"):
        result["missing"].append('no line "Reason: ..." just before the verdict')
        reason = None
    result["verdicts"][task_id] = {"verdict": last.group("verdict"), "reason": reason and reason.group("text")}


def read_phase_verdicts(lines, ids, result):
    """Add to `result` the verdicts of the log of the check of a phase: the
    lines of each card of `ids`, or, when `ids` is empty, of each card the
    log names, and the verdict of the phase."""
    verdicts, reasons, without_id = {}, {}, []
    for line in lines:
        verdict = VERDICT_LINE.match(line)
        if verdict and verdict.group("id"):
            verdicts[verdict.group("id")] = verdict.group("verdict")
        elif verdict:
            without_id.append(verdict.group("verdict"))
        reason = REASON_LINE.match(line)
        if reason and reason.group("id") and reason.group("text"):
            reasons[reason.group("id")] = reason.group("text")
        phase_verdict = PHASE_VERDICT_LINE.match(line)
        if phase_verdict:
            result["phase_verdict"] = phase_verdict.group("verdict")
    if without_id:
        result["missing"].append('a line "Verdict: ..." without an id: in the log of a phase it is '
                                 '"Verdict <id>: ..." for each card')
    if "done" in without_id:
        return
    for task_id in ids or list(verdicts):
        verdict = verdicts.get(task_id)
        if verdict not in VERDICTS:
            result["missing"].append(f'no line "Verdict {task_id}: done" or "Verdict {task_id}: not done"')
            continue
        if task_id not in reasons:
            result["missing"].append(f'no line "Reason {task_id}: ..."')
        result["verdicts"][task_id] = {"verdict": verdict, "reason": reasons.get(task_id)}
    if not ids and not verdicts:
        result["missing"].append("no verdict of any card")
    if result["phase_verdict"] not in VERDICTS:
        result["missing"].append('no line "Phase verdict: done" or "Phase verdict: not done"')
    elif result["phase_verdict"] == "done" and any(
        entry["verdict"] != "done" for entry in result["verdicts"].values()
    ):
        result["missing"].append('"Phase verdict: done", but not every card is done')


def tester_accepted(log_path, task_id):
    """True when the tester log exists and accepts the task, as
    `read_tester_log` reads it: the last line "Verdict: done" of the log of
    one task, or the line "Verdict <id>: done" of this task in the log of
    the check of a whole phase."""
    if not log_path.is_file():
        return False
    found = read_tester_log(log_path.read_text(encoding="utf-8", errors="replace"), ids=[task_id])
    entry = found["verdicts"].get(task_id)
    return bool(entry) and entry["verdict"] == "done"


def phase_check_closes(log_path, data, task):
    """True when the log of the check of a phase may close the checkpoint of
    that phase without a run of its own: the checkpoint is of a phase in the
    mode "phase", and the log, a complete log of a check of the phase, has
    "Build: passed", "Phase verdict: done" and every card it names done, all
    of them tasks of this phase. The orchestrator gives it only when nothing
    changed on the branch since that check: no fixes at the checkpoint."""
    if not is_checkpoint(task["id"]) or data.get("modes", {}).get(task["phase"]) != PHASE_MODE:
        return False
    if not log_path.is_file():
        return False
    found = read_tester_log(log_path.read_text(encoding="utf-8", errors="replace"), kind=PHASE_LOG)
    of_phase = {slug(one["id"]) for one in data["tasks"] if one["phase"] == task["phase"] and not is_checkpoint(one["id"])}
    return (not found["missing"] and found["build"] == "passed" and found["phase_verdict"] == "done"
            and bool(found["verdicts"]) and set(found["verdicts"]) <= of_phase
            and all(entry["verdict"] == "done" for entry in found["verdicts"].values()))


def command_done(repo, arguments):
    """Accept a task: `done`, the finish time and the tester log. Allowed only
    from `test`, only when every dependency is done, and only with a tester
    log that ends with "Verdict: done", or has "Verdict <id>: done" in the
    log of the check of a whole phase: the developer cannot accept its own work.
    A checkpoint closes its phase, so it also needs the phase check to pass
    for every other task of the phase. In the mode "phase" a checkpoint with
    no fixes may be accepted by the log of the last check of its phase
    (`phase_check_closes`); in the mode "task" the log of the tester of its
    last task, with "Verdict: done", is accepted as it is: the same files
    need no second full run."""
    log_path = Path(arguments.tester_log)
    if not log_path.is_absolute():
        log_path = product_root() / log_path
    tasks_file = repo / in_tasks_folder(repo, TASKS_FILE)
    cards = readable_cards(tasks_file)

    def apply(data):
        task = find_task(data, arguments.id)
        check_status(task, "test")
        if not all_dependencies_done(data, task):
            raise StatusError(EXIT_NOT_ALLOWED, f"{task['id']}: dependencies not done: {', '.join(task['deps'])}")
        if not tester_accepted(log_path, slug(task["id"])) and not phase_check_closes(log_path, data, task):
            accepting = TESTER_TASK_VERDICT.format(task_id=slug(task["id"]))
            raise StatusError(
                EXIT_NOT_ALLOWED,
                f"{task['id']}: the tester log {log_path} does not accept it: no last line \"{TESTER_VERDICT}\", "
                f"and no line \"{accepting}\" in the log of a phase without a line \"{TESTER_VERDICT}\"",
            )
        if is_checkpoint(task["id"]):
            problems = phase_problems(data, task["phase"], skip={task["id"]})
            if problems:
                raise StatusError(
                    EXIT_NOT_ALLOWED,
                    f"{task['id']}: phase {task['phase']} is not finished:\n" + "\n".join(problems),
                )
        task.update(
            status="done",
            lease_until=None,
            finished=format_time(utc_now()),
            tester_log=arguments.tester_log,
            reason=None,
        )
        note_phase_of_task(data, tasks_file.parent, cards, task["phase"])
        return commit_message(
            task, "done", f"Task {task['id']} moves from test to done. Tester log: {arguments.tester_log}."
        )

    change(repo, apply, problems_path(arguments, repo), arguments.mirror)
    print(f"done {arguments.id}")


def minutes_between(start, finish):
    return round((parse_time(finish) - parse_time(start)).total_seconds() / 60)


def command_times(repo, arguments):
    """Print, for every task of the phase (or of the file), its status, the
    time of the first claim, the time it was accepted and the minutes in
    between; then the length of the whole run: from the first claim to the
    last acceptance. Reads the file as it is in the clone."""
    tasks = [task for task in load(repo)["tasks"] if not arguments.phase or task["phase"] == arguments.phase]
    starts, finishes = [], []
    for task in tasks:
        minutes = "-"
        if task["started"] and task["finished"]:
            minutes = str(minutes_between(task["started"], task["finished"]))
        if task["started"]:
            starts.append(task["started"])
        if task["finished"] and task["started"]:
            finishes.append(task["finished"])
        print(f"{task['id']}\t{task['status']}\t{task['started'] or '-'}\t{task['finished'] or '-'}\t{minutes}")
    if starts and finishes:
        first, last = min(starts), max(finishes)
        print(f"run\t{first}\t{last}\t{minutes_between(first, last)}")


def command_reset(repo, arguments):
    """Put every task of a phase back to the start: `todo`, no owner, no
    attempts, no times, no tester log. The count of takes goes on, so the
    logs of a take after the reset do not write over those before it. The
    practice phase may always be reset: it exists to be run again and
    again. Another phase needs --force: its history is the record of the
    work, so starting it again must be meant, as in a rehearsal of the
    orchestrator."""
    phase = arguments.phase
    if phase != PRACTICE_PHASE and not arguments.force:
        raise StatusError(EXIT_USAGE, f"phase {phase} keeps its history; reset it only with --force")

    def apply(data):
        tasks = [task for task in data["tasks"] if task["phase"] == phase]
        if not tasks:
            raise StatusError(EXIT_USAGE, f"the status file has no tasks of the phase {phase}")
        for task in tasks:
            task.update(
                status="todo", owner=None, workspace=None, taken=None, lease_until=None, attempts=0,
                report=None, started=None, finished=None, tester_log=None, reason=None,
            )
        data.get("modes", {}).pop(phase, None)
        if phase in phase_records(data):
            phase_records(data)[phase].update(checked=False)
        first = tasks[0]
        return (
            f"{key_prefix(first)}Status - phase {phase} reset",
            f"Every task of the phase {phase} is todo again, with no owner and no attempts: "
            + ", ".join(task["id"] for task in tasks) + ".",
        )

    change(repo, apply, problems_path(arguments, repo), arguments.mirror)
    print(f"reset phase {phase}")


def phase_branches_on(repo, environment=None):
    """True when every phase gets a branch of its own: the switch says so,
    or, without the switch, the cards hold at least one phase."""
    environment = os.environ if environment is None else environment
    if environment.get(PHASE_BRANCHES_VARIABLE, "").strip():
        return switch_value(environment, PHASE_BRANCHES_VARIABLE, SWITCH_OFF) == SWITCH_ON
    phases = {phase_of_card(card) for card in read_cards(repo / in_tasks_folder(repo, TASKS_FILE))}
    return bool(phases - {NO_PHASE})


def phase_of_task(repo, task_id):
    """Phase of a task: from the status file, else from its card, else from
    its identifier."""
    for task in load(repo)["tasks"]:
        if task_id in (task["id"], slug(task["id"])):
            return task["phase"]
    for card in read_cards(repo / in_tasks_folder(repo, TASKS_FILE)):
        if task_id in (card["id"], slug(card["id"])):
            return phase_of_card(card)
    if not is_task_id(task_id):
        raise StatusError(EXIT_USAGE, f"no task {task_id} in the status file or the cards")
    return phase_of(task_id)


def command_branch(repo, arguments):
    """Print the branch that the work of a task is merged into: the branch
    of its phase when phase branches are on, else the run branch. The run
    branch is the branch the clone is on. The phase is the one of the task in
    the status file, else the one its card names, else the one of its
    identifier."""
    task_id = arguments.id.translate(CYRILLIC_LOOKALIKES) if is_task_id(arguments.id.translate(CYRILLIC_LOOKALIKES)) \
        else arguments.id
    run = git(repo, "branch", "--show-current").stdout.strip()
    if not run:
        raise StatusError(EXIT_FAILED, f"{repo} is on no branch: the run branch is the branch of the clone")
    if phase_branches_on(repo):
        print(f"{run}{PHASE_BRANCH_JOIN}{slug(phase_of_task(repo, task_id))}")
    else:
        print(run)


# ---------------------------------------------------------------------------
# Command line.


def lease_seconds(text):
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("the lease cannot be negative")
    return value


def parse_arguments(argv):
    parser = argparse.ArgumentParser(description="Status file of the tasks that agents carry out.")
    parser.add_argument("--repo", help=f"clone of the planning repository (or {REPO_ENVIRONMENT_VARIABLE})")
    parser.add_argument("--problems", help=f"problems file (or {PROBLEMS_ENVIRONMENT_VARIABLE})")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="add the tasks of phases from the cards")
    phases = init.add_mutually_exclusive_group(required=True)
    phases.add_argument("--phase", nargs="+", metavar="P", help='phase numbers, "orchestrator" or "practice"')
    phases.add_argument("--all", action="store_true", help="every phase that the file does not show as finished")
    init.add_argument("--done", nargs="+", metavar="ID", help="tasks finished before the status file")
    init.add_argument("--commit", action="store_true", help="commit and push the change to the server")
    init.set_defaults(handler=command_init, changes=False)

    index = commands.add_parser("index", help="keep where each task starts and ends, as the agent found it")
    index_source = index.add_mutually_exclusive_group(required=True)
    index_source.add_argument("--from", dest="from_file", metavar="FILE", help="the JSON file of the agent task-finder")
    index_source.add_argument("--check", action="store_true", help='say "fresh" or "changed": did the tasks change')
    index.add_argument("--commit", action="store_true", help="commit and push the change to the server")
    index.set_defaults(handler=command_index, changes=False)

    card = commands.add_parser("card", help="where the text of a task is, and the text")
    card.add_argument("id")
    card.set_defaults(handler=command_card, changes=False)

    slug_name = commands.add_parser("slug", help="the name of a task in the names of branches, logs and files")
    slug_name.add_argument("id")
    slug_name.set_defaults(handler=command_slug, changes=False)

    ready = commands.add_parser("ready", help="list the tasks that can be taken now")
    ready.add_argument("--phase", help='only the tasks of this phase: a number, "orchestrator" or "practice"')
    ready.set_defaults(handler=command_ready, changes=False)

    phase_list = commands.add_parser("phases", help="list the phases of the cards and the state of each")
    phase_list.set_defaults(handler=command_phases, changes=False)

    next_tasks = commands.add_parser("next", help="list the tasks to start now")
    next_tasks.add_argument("--phase", help="only the tasks of this phase")
    next_tasks.add_argument("--max", type=int, default=DEFAULT_PARALLEL, help="tasks running at once at most")
    next_tasks.set_defaults(handler=command_next, changes=True)

    claim = commands.add_parser("claim", help="take a task")
    claim.add_argument("id")
    claim.add_argument("--owner", required=True)
    claim.add_argument("--workspace", help="where the work is done: a branch, a worktree")
    claim.add_argument("--logs", help="the folder of the logs of the run, where the developer writes its report")
    claim.add_argument("--lease-seconds", type=lease_seconds, default=DEFAULT_LEASE_SECONDS)
    claim.set_defaults(handler=command_claim, changes=True)

    renew = commands.add_parser("renew", help="renew the lease of an own task that moves")
    renew.add_argument("id")
    renew.add_argument("--owner", required=True)
    renew.add_argument("--journal", action="append", help="the journal of the agent of the task, to look at")
    renew.set_defaults(handler=command_renew, changes=True)

    release = commands.add_parser("release", help="give an own task back")
    release.add_argument("id")
    release.add_argument("--owner", required=True)
    release.add_argument("--failed", action="store_true", help="count a failed attempt")
    release.add_argument("--reason")
    release.set_defaults(handler=command_release, changes=True)

    expire = commands.add_parser("expire", help="release the tasks whose lease ran out")
    expire.set_defaults(handler=command_expire, changes=True)
    resume = commands.add_parser("resume", help="at the start of a session: tasks in progress back to todo, no failure")
    resume.set_defaults(handler=command_resume, changes=True)

    test = commands.add_parser("test", help="hand an own task in for the tester")
    test.add_argument("id")
    test.add_argument("--owner", required=True)
    test.set_defaults(handler=command_test, changes=True)

    to_test = commands.add_parser("to-test", help="list the tasks that wait for the tester")
    to_test.add_argument("--phase", help="only the tasks of this phase")
    to_test.set_defaults(handler=command_to_test, changes=True)

    reject = commands.add_parser("reject", help="the tester did not accept: back to todo")
    reject.add_argument("id")
    reject.add_argument("--reason", required=True)
    reject.set_defaults(handler=command_reject, changes=True)

    problem = commands.add_parser("problem", help="add a line about a task to the problems file")
    problem.add_argument("id")
    problem.add_argument("--text", required=True, action="append", help="a line; may be given several times")
    problem.add_argument("--later", action="store_true", help='a minor finding, under "Later"')
    problem.set_defaults(handler=command_problem, changes=True)

    block = commands.add_parser("block", help="stop a task with a reason")
    block.add_argument("id")
    block.add_argument("--reason", required=True)
    block.set_defaults(handler=command_block, changes=True)

    done = commands.add_parser("done", help="accept a task after the tester")
    done.add_argument("id")
    done.add_argument("--tester-log", required=True, help=f'tester log that ends with "{TESTER_VERDICT}"')
    done.set_defaults(handler=command_done, changes=True)

    times = commands.add_parser("times", help="start, finish and length of each task")
    times.add_argument("--phase", help="only the tasks of this phase")
    times.set_defaults(handler=command_times, changes=False)

    shared = commands.add_parser("shared", help="whether files are shared documents of tasks.md")
    shared.add_argument("files", nargs="+", metavar="FILE", help="a path from the root of the repository")
    shared.set_defaults(handler=command_shared, changes=False)

    branch = commands.add_parser("branch", help="name the branch that the work of a task is merged into")
    branch.add_argument("id")
    branch.set_defaults(handler=command_branch, changes=False)

    jira_command = commands.add_parser("jira", help="show what the tracker (Jira) lacks to repeat the plan; --apply does it")
    jira_command.add_argument("--apply", dest="commit", action="store_true",
                              help="open, change and close the issues, and keep their keys through the server")
    jira_command.set_defaults(handler=command_jira, changes=False)

    key_command = commands.add_parser("key", help="the key of a task or of a phase in the tracker, empty when it has none")
    key_command.add_argument("id", nargs="?")
    key_command.add_argument("--phase", help="the marker of a phase: print the key of its issue")
    key_command.set_defaults(handler=command_key, changes=False)

    reset = commands.add_parser("reset", help="start a phase again")
    reset.add_argument("--phase", required=True)
    reset.add_argument("--force", action="store_true", help=f"needed for a phase other than {PRACTICE_PHASE}")
    reset.set_defaults(handler=command_reset, changes=True)

    return parser.parse_args(argv)


def repository(arguments):
    """The planning repository to work on. A command that commits needs its
    own clone, named on purpose: it never falls back to the default folder,
    where a person may be writing."""
    named = arguments.repo or os.environ.get(REPO_ENVIRONMENT_VARIABLE)
    if named:
        return Path(named)
    if arguments.changes or getattr(arguments, "commit", False):
        raise StatusError(
            EXIT_USAGE, f"{arguments.command} changes the server: give the clone with --repo or {REPO_ENVIRONMENT_VARIABLE}"
        )
    return default_repo()


def check_connection_switches(environment=None):
    """Check the switches before the script reads or changes anything and
    return the settings of the mirror in the tracker (Jira), None when it is off. TASKS_USE_GITHUB
    and TASKS_USE_ADO work only "off", or without the variable, in this version;
    TASKS_RUN_BY_PHASES and TASKS_TEST_EACH_TASK are "on", "off" or not set;
    TASKS_USE_JIRA "on" needs its address and its account file."""
    environment = os.environ if environment is None else environment
    for name in UNSUPPORTED_SWITCHES:
        value = environment.get(name, "").strip()
        if value and value.lower() != SWITCH_OFF:
            raise StatusError(
                EXIT_USAGE,
                f"{name}={value} is not supported in this version: only {SWITCH_OFF} works; "
                f"set {name}={SWITCH_OFF} or remove it",
            )
    check_build_switches(environment)
    for name in (PHASE_BRANCHES_VARIABLE, TEST_MODE_VARIABLE):
        if environment.get(name, "").strip():
            switch_value(environment, name, SWITCH_OFF)
    attempts_per_task(environment)
    return jira_settings(environment)


def jira_settings(environment):
    """The settings of the Jira mirror, or None when TASKS_USE_JIRA is off or
    not set; only then is the mirror, jira.py, loaded at all."""
    value = environment.get(JIRA_SWITCH, "").strip()
    if not value or value.lower() == SWITCH_OFF:
        return None
    return jira_mirror().jira_settings(environment)


def command_jira(repo, arguments):
    """The command `jira`, in the Jira mirror."""
    if arguments.mirror is None:
        raise StatusError(EXIT_USAGE, f"jira needs {JIRA_SWITCH}={SWITCH_ON}")
    jira_mirror().command_jira(repo, arguments)


JIRA_MODULE = "orchestrator_jira"


def jira_mirror():
    """The Jira mirror, jira.py next to this script, loaded by its path on
    first use (no package of the same name can take its place) and bound to
    this script."""
    mirror = sys.modules.get(JIRA_MODULE)
    if mirror is None:
        specification = importlib.util.spec_from_file_location(JIRA_MODULE, Path(__file__).resolve().parent / "jira.py")
        mirror = importlib.util.module_from_spec(specification)
        sys.modules[JIRA_MODULE] = mirror
        specification.loader.exec_module(mirror)
    mirror.bind(globals())
    return mirror


def attempts_per_task(environment=None):
    """How many failed attempts block a task: TASKS_ATTEMPTS_PER_TASK, a
    whole number from 1 to 9, or MAX_ATTEMPTS when it is not set. Any other
    value is a wrong call."""
    environment = os.environ if environment is None else environment
    text = environment.get(ATTEMPTS_VARIABLE, "").strip()
    if not text:
        return MAX_ATTEMPTS
    if not (text.isdigit() and 1 <= int(text) <= 9):
        raise StatusError(EXIT_USAGE, f"{ATTEMPTS_VARIABLE}={text}: allowed only a whole number from 1 to 9")
    return int(text)


def switch_value(environment, name, default):
    """The value of an on/off switch, in lower case; `default` when the
    variable is not set. Any other value is a wrong call."""
    value = environment.get(name, "").strip().lower() or default
    if value not in (SWITCH_ON, SWITCH_OFF):
        raise StatusError(EXIT_USAGE, f"{name}={value}: allowed only {SWITCH_ON} or {SWITCH_OFF}")
    return value


def check_build_switches(environment):
    """Check where the work is built and whose results decide that a task
    is done, and return the places whose results count. A run must not
    start when its tester would have nothing to judge by: no place builds,
    the results are taken from a place that does not build, or GitHub
    builds without the right to push to GitHub."""
    builds = {place: switch_value(environment, name, DEFAULT_BUILDS[place]) for place, name in BUILD_PLACES.items()}
    if all(value == SWITCH_OFF for value in builds.values()):
        raise StatusError(
            EXIT_USAGE, f"{BUILD_LOCAL_VARIABLE} and {BUILD_GITHUB_VARIABLE} are both off: the work would be built nowhere"
        )
    if builds[GITHUB_PLACE] == SWITCH_ON and switch_value(environment, GITHUB_SWITCH, SWITCH_OFF) != SWITCH_ON:
        raise StatusError(EXIT_USAGE, f"{BUILD_GITHUB_VARIABLE}=on needs {GITHUB_SWITCH}=on, the right to push to GitHub")
    text = environment.get(RESULTS_FROM_VARIABLE, "").strip().lower() or DEFAULT_RESULTS_FROM
    places = [place.strip() for place in text.split(",") if place.strip()]
    if not places:
        raise StatusError(EXIT_USAGE, f"{RESULTS_FROM_VARIABLE} names no place; allowed: {', '.join(BUILD_PLACES)}")
    for place in places:
        if place not in BUILD_PLACES:
            raise StatusError(EXIT_USAGE, f"{RESULTS_FROM_VARIABLE}: unknown place {place}; allowed: {', '.join(BUILD_PLACES)}")
        if builds[place] == SWITCH_OFF:
            raise StatusError(
                EXIT_USAGE,
                f"{RESULTS_FROM_VARIABLE} takes the results from {place}, but {BUILD_PLACES[place]} is off",
            )
    return places


def main(argv=None):
    # The text of a task and its marker may be in any language; the
    # console of Windows would refuse them in its own code page.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    arguments = parse_arguments(argv)
    try:
        arguments.mirror = check_connection_switches()
        arguments.handler(None if arguments.command == "slug" else repository(arguments), arguments)
    except StatusError as error:
        print(error, file=sys.stderr)
        return error.code
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
