"""Report of a run of tasks by agents: where the time and the tokens of each phase went.

The report is three Markdown files in the planning repository, written
after every phase and at the end of the run:

    phases.md  each phase: its start, end and length; for each task the
               work of its developer (from the claim to the hand-in), its
               tokens, the check after its merge, the time of the tests in
               that check, the returns and the findings; the check of the
               whole phase, the checkpoint, the merge of the phase, the
               idle time and the tokens of the phase
    agents.md  the time of every agent, split by what went on: the model
               thinking and writing, the build and the tests, the
               mechanical checks, other commands, waiting; with tokens
    tokens.md  the tokens of every agent, of every phase and of the
               orchestrator, by kind

It only reads, and changes nothing but these files:

- the history of the status file: the commits of `status.json` in the
  clone of the status server (`--repo`), since the start of the run;
- the problems file of the run, `docs/results/<run>/problems.md` of the clone;
- the cards, through `read_cards` of the status script: the phase of each
  task and the order of the phases; the line under the heading of a phase,
  `*Phase <N>: <title>*`, gives its title;
- the status file of the clone: the key of the issue of each phase, when
  the product mirrors its tasks to a tracker;
- the events of the run, `out/runs/<run>/events.jsonl`: the hooks write
  the start and the end of every agent with the task of its job, and the
  build check writes the start and the end of each check;
- the journals of the agents and of the sessions of the orchestrator, the
  JSON Lines files of the coding assistant: the time of every step and the
  tokens of every answer of the model;
- the merges of the phases on the run branch of the product, and the
  logs of the merges of the tasks, `<id>-<take>-merge.log` (the time of the
  tests).

The start of the run is the time `started` of the marker of the run, or
else the earliest event or step of a session. Every time in the report is
the local time of this machine.

A run of an older version had no events. For it, `--session <folder of the
session>` makes the events from the files that the coding assistant keeps
next to each journal of an agent, `subagents/agent-<id>.meta.json` (its type
and its description); those files are not documented, so this serves only
to compare the report with an old one.

Run with Python and only its standard library, from the main folder of the
repository of the product, without the bytecode cache:

    PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/run_report.py --repo <clone>
    PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/run_report.py --repo <clone> --phase 1 --commit

With `--commit` the three files go into one commit of the clone,
"<key>: Status - run report after phase <N>" (or "... of the run" without
`--phase`; without "<key>: " when the phase has no key of a tracker), pushed to the status server; a refused push is tried again on
the fresh history, as the status script does.

Exit codes: 0 the report is written, 1 it failed, 2 a wrong call.
"""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import product  # noqa: E402  (the settings of the product, next to this one)
import status  # noqa: E402  (the status script next to this one)

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2

MARKER = Path("out") / "run" / "active.json"
RUN_LOGS = Path("out") / "runs"
EVENTS_NAME = "events.jsonl"
REPORTS = Path("docs") / "results"
# The folder of the reports before the documents of the plan moved: a clone
# that still has the old folder of the tasks gets its report there.
OLD_REPORTS = Path("docs") / "work" / "run-reports"
REPORT_FILES = ("phases.md", "agents.md", "tokens.md")
PUSH_TRIES = 5

# How many tokens of plain input each kind of token is worth: the output of
# the model costs 5 times the input, writing to the cache 1.25 times,
# reading from the cache 0.05 times. The column "Tokens, ≈" is the sum of
# every kind times its weight: one number that grows with what is paid.
WEIGHTS = {
    "output_tokens": 5,
    "cache_creation_input_tokens": 1.25,
    "input_tokens": 1,
    "cache_read_input_tokens": 0.05,
}
# The kinds in the order of the columns of tokens.md.
KINDS = ("output_tokens", "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")

# The names of the agents in a row of one agent, and in a row of all the
# agents of a type; the order of the rows of a phase.
AGENT_ONE = {
    "developer": "developer",
    "tester": "tester",
    "reviewer": "reviewer",
    "Explore": "code search",
    "card-checker": "card check",
    "general-purpose": "general-purpose agent",
}
AGENT_MANY = {
    "developer": "developers",
    "tester": "tester",
    "reviewer": "reviewer",
    "Explore": "code search",
    "card-checker": "card check",
    "general-purpose": "general-purpose agent",
    "orchestrator": "orchestrator",
}
ORCHESTRATOR = "orchestrator"
# The agent that writes the code was called worker in older runs: its
# events and journals keep that type, and its reports are named
# <id>-<take>-worker.md. Such an agent is counted as a developer.
OLD_AGENT_TYPES = {"worker": "developer"}
BEFORE_FIRST_PHASE = "before the first phase"

# What a step of an agent was, by the command it waited for. A command is
# the build and the tests when it runs one of the build and test commands
# of the product (`build_commands` of its settings, or those of the usual
# tool chains), or waits in a loop for the result of a build; a mechanical
# check when it runs tools/check.sh or a check script of the orchestrator;
# any other command is "other". `use_build_commands` sets the product's.
BUILD_TEST = re.compile(product.DEFAULT_BUILD_COMMANDS, re.I)
WAIT = re.compile(r"sleep\s+\d+")
WAITED_ALWAYS = r"(?<!agent)\.exit\b|build\.log"
WAITED = re.compile(f"{WAITED_ALWAYS}|{product.DEFAULT_BUILD_COMMANDS}", re.I)
CHECK = re.compile(r"tools/check\.sh|check_build\.py|check_phase\.py")
COLUMNS = ("model", "build_test", "check", "other", "waiting")
TIME_HEADER = (
    "Total | Model thinking and writing | Build and tests | Mechanical checks | "
    "Other commands: reading, edits, git, running the service | Waiting for background tasks | Tokens, ≈"
)
TOKEN_HEADER = "Tokens, ≈ | Total | Written by the model | New input | Written to the cache | Read from the cache"

# The status commits, "<key>: Status - <id> <what happened>", the key only
# for a task with a key of a tracker; a line of the problems file, "- <time> - <id>
# (<key>) - <text>", the key in brackets likewise; the merge of a phase on
# the run branch, "Commit 1: Merge - phase <N> into <run>" in its body; the
# line under the heading of a phase, whose text before "Phase" (a key an
# older file wrote there) is not read; the time of the tests in a merge log.
STATUS_EVENT = re.compile(r"^(?:[A-Z][A-Z0-9]+-\d+(?:, [A-Z][A-Z0-9]+-\d+)*: )?Status - (?P<rest>.+)$")
STATUS_REST = re.compile(r"^(?P<id>\S+) (?P<what>.+)$")
PROBLEM_LINE = re.compile(
    r"^- (?P<time>\S+Z) - (?P<id>.+?)(?: \((?P<key>[A-Z][A-Z0-9]+-\d+)\))? - (?P<text>.+)$"
)
PHASE_MERGE = re.compile(r"^Commit \d+: Merge - phase (?P<phase>\S+) into ", re.M)
PHASE_LINE = re.compile(
    r"^\*(?:[^*:]+: )?Phase (?P<phase>[^:*]+): (?P<title>[^*]+)\*\s*$"
)
TEST_TIME = re.compile(r"Total Test time \(real\) =\s*([0-9.]+) sec")
# The log of the check after the merge of a task: `<id>-<take>-merge.log`.
MERGE_LOG = re.compile(r"^(?P<id>.+?)-(?P<take>\d+)-merge")
# A phase named in the description of an agent of an old run.
PHASE_IN_DESCRIPTION = re.compile(r"\bphase\s+(?P<phase>\w+)", re.I)
# A note on a problem is cut to this length in a table, and in a list.
NOTE_IN_TABLE = 90
NOTE_IN_LIST = 160


class ReportError(Exception):
    """A failure: the report cannot be made."""


# ---------------------------------------------------------------------------
# Time


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc)


def moment(text):
    """A moment from ISO 8601 text with any time zone, "Z" among them."""
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def local(when):
    """A moment in the local time of this machine."""
    return when.astimezone()


def clock(when):
    """The local time of day, 03:30, or a dash."""
    return local(when).strftime("%H:%M") if when else "—"


def minutes(delta):
    return round(delta.total_seconds() / 60)


def length(delta):
    """A length as "1 h 05 min" or "12 min"; a dash when there is none."""
    if delta is None:
        return "—"
    total = minutes(delta)
    return f"{total // 60} h {total % 60:02d} min" if total >= 60 else f"{total} min"


def hours(seconds):
    """A length in hours and minutes, 1:05; "<0:01" for less than half a minute."""
    if 0 < seconds < 30:
        return "<0:01"
    whole = round(seconds / 60)
    return f"{whole // 60}:{whole % 60:02d}"


def union_length(intervals):
    """The length of the union of intervals: how long anything went on."""
    total, end = datetime.timedelta(), None
    for start, stop in sorted(intervals):
        if end is None or start > end:
            total += stop - start
            end = stop
        elif stop > end:
            total += stop - end
            end = stop
    return total


def overlap(intervals, start, end):
    """How long the intervals cover of the time from start to end."""
    return union_length([(max(a, start), min(b, end)) for a, b in intervals if min(b, end) > max(a, start)])


# ---------------------------------------------------------------------------
# Tokens


def amount(number):
    """A number of tokens, rounded: 6.6 M, 523 k, <1 k."""
    if number == 0:
        return "0"
    if number >= 1_000_000:
        return f"{number / 1_000_000:.1f} M"
    if number < 1000:
        return "<1 k"
    return f"{round(number / 1000)} k"


def weighted(total):
    """The tokens in plain input: every kind times its weight."""
    return sum(total[kind] * WEIGHTS[kind] for kind in KINDS)


def approx(number):
    return "—" if number is None else "≈" + amount(round(number))


def token_cells(total):
    """The cells of a row of tokens.md: weighted, all, and each kind."""
    return " | ".join([approx(weighted(total)), amount(sum(total.values()))] + [amount(total[kind]) for kind in KINDS])


# ---------------------------------------------------------------------------
# Journals of the coding assistant


def journal_entries(path):
    """The entries of a journal, JSON Lines, that have a time; a line that
    cannot be read (a journal still being written) is skipped."""
    entries = []
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return entries
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("timestamp"):
            entries.append(entry)
    return entries


def answers(entries):
    """(moment, usage) of every answer of the model, once each: an answer
    written over several entries is counted by its id."""
    seen = set()
    for entry in entries:
        message = entry.get("message") or {}
        usage = message.get("usage")
        if entry.get("type") != "assistant" or not isinstance(usage, dict):
            continue
        if message.get("id") is not None:
            if message["id"] in seen:
                continue
            seen.add(message["id"])
        yield moment(entry["timestamp"]), usage


def count(usages):
    """The tokens of a list of usages, by kind."""
    total = Counter()
    for usage in usages:
        for kind in KINDS:
            total[kind] += usage.get(kind) or 0
    return total


def use_build_commands(pattern):
    """Count the commands that `pattern` finds as the build and the tests,
    also when an agent waits for them in a loop."""
    global BUILD_TEST, WAITED
    BUILD_TEST = re.compile(pattern, re.I)
    WAITED = re.compile(f"{WAITED_ALWAYS}|{pattern}", re.I)


def kind_of_command(command):
    """What a shell command of an agent is: see BUILD_TEST and CHECK."""
    if WAIT.search(command) and WAITED.search(command):
        return "build_test"
    if BUILD_TEST.search(command):
        return "build_test"
    if CHECK.search(command):
        return "check"
    return "other"


def split_time(entries):
    """The time of a journal split by what went on, in seconds by column.

    Every gap between two entries is given to what ended it: a step of the
    model when the later entry is an answer of the model; the command whose
    result came when it is the result of a tool; waiting when it is a note
    that a task in the background ended. The columns add up to the time
    from the first entry to the last."""
    kinds = {}
    sums = defaultdict(float)
    for before, entry in zip(entries, entries[1:]):
        gap = (moment(entry["timestamp"]) - moment(before["timestamp"])).total_seconds()
        content = (entry.get("message") or {}).get("content")
        items = [item for item in content if isinstance(item, dict)] if isinstance(content, list) else []
        for item in items:
            if item.get("type") == "tool_use":
                command = (item.get("input") or {}).get("command", "") if item.get("name") == "Bash" else ""
                kinds[item.get("id")] = kind_of_command(command) if command else "other"
        results = [item for item in items if item.get("type") == "tool_result"]
        if entry.get("type") == "assistant":
            sums["model"] += gap
        elif results:
            sums[kinds.get(results[0].get("tool_use_id"), "other")] += gap
        else:
            sums["waiting"] += gap
    return sums


# ---------------------------------------------------------------------------
# Events of the run


def read_events(path):
    """The events of a run, in the order of the file; a broken line (two
    hooks that wrote at the same moment) is skipped."""
    events = []
    if not Path(path).is_file():
        return events
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("event"):
            events.append(event)
    return events


def events_of_session(session):
    """Events made from an old session that has no events: one start and
    one end for every journal of an agent, from the file next to it with
    the type and the description of the agent."""
    events = []
    session_log = str(Path(session).with_suffix(".jsonl"))
    for meta_path in sorted((Path(session) / "subagents").glob("agent-*.meta.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        agent = meta_path.name[len("agent-"):-len(".meta.json")]
        journal = meta_path.with_name(f"agent-{agent}.jsonl")
        common = {"agent": agent, "type": meta.get("agentType"), "session_log": session_log}
        events.append(dict(common, event="agent-launched", description=meta.get("description", "")))
        events.append(dict(common, event="agent-stopped", agent_log=str(journal)))
    return events


def task_ids(texts, names=None):
    """The task ids in the given texts, as the status script reads them:
    the known markers of the cards, or their names in the names of files
    (`names` maps both to the marker), then every identifier of the form of
    the planning documents."""
    names = names or {}
    found = []
    for text in texts:
        text = str(text).translate(status.CYRILLIC_LOOKALIKES)
        named, rest = status.find_markers(text, list(names))
        for task_id in [names[name] for name in named] + status.TASK_ID_PATTERN.findall(rest):
            if task_id not in found:
                found.append(task_id)
    return found


def agent_type(name):
    """The type of an agent by its current name, also for an agent of an
    older run that still has its old name. An agent of a plugin has the
    name of the plugin in front, `orchestrator:developer`: it counts as
    `developer`."""
    name = name.rsplit(":", 1)[-1]
    return OLD_AGENT_TYPES.get(name, name)


def developer_report(logs, task_id, take):
    """The report of the developer of a take: `<id>-<take>-developer.md`, or
    in a run of an older version `<id>-<take>-worker.md`; None when neither
    is there."""
    for name in ("developer", *OLD_AGENT_TYPES):
        report = Path(logs) / f"{status.slug(task_id)}-{take}-{name}.md"
        if report.exists():
            return report
    return None


def job_of_agent(launched, stopped, names=None):
    """The task of an agent: (ids, check of a phase, phase). From the lines
    of its job that the hooks wrote, or else from its description: "Developer
    for task 1.2", "Tester for phase 1"."""
    for event in (launched, stopped):
        ids = task_ids(event.get("tasks") or [], names)
        if ids or event.get("phase"):
            return ids, bool(event.get("phase_check")), event.get("phase")
    description = str(launched.get("description") or stopped.get("description") or "")
    ids = task_ids([description], names)[:1]
    named_phase = PHASE_IN_DESCRIPTION.search(description)
    return ids, not ids and bool(named_phase), named_phase.group("phase") if named_phase else None


def journal_of_agent(agent, launched, stopped):
    """The journal of an agent: as its end names it, or else in the folder
    of the session of the orchestrator that started it."""
    if stopped.get("agent_log"):
        return Path(stopped["agent_log"]).expanduser()
    session_log = launched.get("session_log") or stopped.get("session_log")
    if session_log and agent:
        return Path(session_log).expanduser().with_suffix("") / "subagents" / f"agent-{agent}.jsonl"
    return None


def read_agents(events, phase_of_task, names=None):
    """Every agent of the events, in the order of its start, as a dictionary:
    its type, its task and phase, the name of its row, its start, its time
    split by column, its tokens and whether it ended."""
    launches, stops, order = {}, {}, []
    for event in events:
        agent = event.get("agent")
        if event.get("event") not in ("agent-launched", "agent-stopped") or not agent:
            continue
        if agent not in order:
            order.append(agent)
        if event["event"] == "agent-launched":
            launches.setdefault(agent, event)
        else:
            stops[agent] = event  # a tester held by its hook stops more than once: the last one counts
    agents = []
    for agent in order:
        launched, stopped = launches.get(agent, {}), stops.get(agent, {})
        ids, phase_check, phase = job_of_agent(launched, stopped, names)
        if ids and not phase_check:
            phase = phase_of_task(ids[0])
        elif ids and not phase:
            phase = phase_of_task(ids[0])
        if ids and not phase_check:
            name = ids[0]
        elif phase:
            name = f"phase {phase}"
        else:
            name = str(launched.get("description") or "—")
        journal = journal_of_agent(agent, launched, stopped)
        entries = journal_entries(journal) if journal else []
        start = moment(entries[0]["timestamp"]) if entries else None
        if launched.get("time") and (start is None or moment(launched["time"]) < start):
            start = moment(launched["time"])
        agents.append({
            "id": agent,
            "type": agent_type(launched.get("type") or stopped.get("type") or "?"),
            "task": ids[0] if ids and not phase_check else None,
            "phase": phase,
            "name": name,
            "start": start,
            "end": moment(entries[-1]["timestamp"]) if entries else None,
            "total": (moment(entries[-1]["timestamp"]) - moment(entries[0]["timestamp"])).total_seconds()
            if entries else 0.0,
            "sums": split_time(entries),
            "tokens": count(usage for _, usage in answers(entries)),
            "finished": bool(stopped),
            "journal": bool(entries),
        })
    agents.sort(key=lambda agent: agent["start"] or datetime.datetime.max.replace(tzinfo=datetime.timezone.utc))
    return agents


def session_logs(events, session=None):
    """The journals of the sessions of the orchestrator: every session the
    events name, or the one session of an old run."""
    if session:
        return [Path(session).with_suffix(".jsonl")]
    logs = []
    for event in events:
        if event.get("session_log") and Path(event["session_log"]) not in logs:
            logs.append(Path(event["session_log"]))
    return logs


def check_times(events, names=None):
    """The checks after the merge of each task, from the events of the
    build check: {task id: [(start, end)]}."""
    found = defaultdict(list)
    for event in events:
        if event.get("event") != "check" or not event.get("start") or not event.get("end"):
            continue
        named = MERGE_LOG.match(Path(str(event.get("log", "")).replace("\\", "/")).name)
        if named:
            found[(names or {}).get(named.group("id"), named.group("id"))].append(
                (moment(event["start"]), moment(event["end"])))
    return found


# ---------------------------------------------------------------------------
# History of the statuses, problems, cards, merges


def git(folder, *arguments):
    result = subprocess.run(
        ["git", "-C", str(folder), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
    )
    if result.returncode != 0:
        raise ReportError(f"git {' '.join(arguments)}: {result.stderr.strip()}")
    return result.stdout


def status_events(clone, since, markers=()):
    """The status events of the run, oldest first: (moment, id, what). The
    task is a known marker of the cards, the longest that starts the rest
    of the subject, or else an identifier of the form of the planning
    documents."""
    found = []
    for line in git(clone, "log", "--reverse", "--format=%aI|%s").splitlines():
        stamp, _, subject = line.partition("|")
        match = STATUS_EVENT.match(subject)
        if not match or moment(stamp) < since:
            continue
        rest = match["rest"]
        marker = next((one for one in sorted(markers, key=len, reverse=True) if rest.startswith(one + " ")), None)
        if marker:
            found.append((moment(stamp), marker, rest[len(marker) + 1:]))
            continue
        plain = STATUS_REST.match(rest)
        if plain and status.TASK_ID_PATTERN.fullmatch(plain["id"]):
            found.append((moment(stamp), plain["id"], plain["what"]))
    return found


def read_problems(clone, since):
    """The problems and minor findings of the run by task: {id: [(important, text)]}."""
    found = defaultdict(list)
    path = status.problems_in(clone)
    if not path.is_file():
        return found
    later = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(status.LATER_HEADING):
            later = True
        match = PROBLEM_LINE.match(line)
        if match and moment(match["time"]) >= since:
            found[match["id"]].append((not later, match["text"]))
    return found


def phase_merges(dev, run, since):
    """The time of the merge of each phase into the run branch: {phase: moment}."""
    merged = {}
    try:
        listed = git(dev, "log", "--first-parent", "--format=%aI%x1f%B%x1e", run)
    except ReportError:
        return merged
    for record in listed.split("\x1e"):
        stamp, _, body = record.strip().partition("\x1f")
        match = PHASE_MERGE.search(body)
        if match and moment(stamp) >= since:
            merged.setdefault(match["phase"], moment(stamp))
    return merged


def phase_name(text):
    """The id of a phase as the status file has it: "1", or "orchestrator"
    for "Orchestrator"."""
    text = text.strip()
    return text if text.isdigit() else text.lower()


def read_plan(clone):
    """What the plan says: the phase of every task and the order of the
    phases from the cards, and the title and the key of each phase
    ({phase: (key, title)}). The title comes from the line under the heading
    of the phase; the key, only when the product mirrors its tasks to a
    tracker, from the status file: the orchestrator opened that issue and
    wrote its key there. The cards name a task by its marker only, so no
    key is read from them."""
    tasks_file = Path(clone) / status.in_tasks_folder(clone, status.TASKS_FILE)
    if not tasks_file.is_file():
        return {}, [], {}
    cards = status.read_cards(tasks_file)
    phase_of_card = {card["id"]: status.phase_of_card(card) for card in cards}
    order = []
    for card in cards:
        if phase_of_card[card["id"]] not in order:
            order.append(phase_of_card[card["id"]])
    phase_keys = {phase: record.get("key") or ""
                  for phase, record in status.phase_records(status.load(Path(clone))).items()}
    titles = {}
    for path in status.card_files(tasks_file):
        for line in path.read_text(encoding="utf-8").splitlines():
            match = PHASE_LINE.match(line)
            if match:
                phase = phase_name(match["phase"])
                titles.setdefault(phase, (phase_keys.get(phase, ""), match["title"].strip()))
    for phase in order:
        titles.setdefault(phase, (phase_keys.get(phase, ""), ""))
    return phase_of_card, order, titles


def tests_seconds(logs, task_id):
    """The time of the tests in the checks after the merges of a task, by
    the line of ctest in their logs, over every take."""
    total = 0.0
    for log in sorted(Path(logs).glob(f"{status.slug(task_id)}-*-merge*.log")):
        total += sum(float(x) for x in TEST_TIME.findall(log.read_text(encoding="utf-8", errors="replace")))
    return total


def estimated_check(logs, task_id):
    """The check after the merge of a task in a run without events, an
    estimate: from the report of the developer to the file of the exit code of
    the check, by the times of the files, over every take."""
    total = datetime.timedelta()
    name = status.slug(task_id)
    for code in sorted(Path(logs).glob(f"{name}-*-merge*.code")):
        take = code.name[len(name) + 1:].split("-")[0]
        developer = developer_report(logs, task_id, take)
        if developer:
            total += datetime.timedelta(seconds=max(0.0, code.stat().st_mtime - developer.stat().st_mtime))
    return total


def file_time(path):
    path = Path(path)
    return datetime.datetime.fromtimestamp(path.stat().st_mtime, datetime.timezone.utc) if path.exists() else None


# ---------------------------------------------------------------------------
# The report


def work_intervals(events):
    """The work of the developers: from the claim of a task to its hand-in or
    release, {id: [(start, end)]}, and the claims not ended yet."""
    open_claims, intervals = {}, defaultdict(list)
    for when, task_id, what in events:
        if what.startswith("claimed"):
            open_claims[task_id] = when
        elif (what.startswith("handed in") or what.startswith("released")) and task_id in open_claims:
            intervals[task_id].append((open_claims.pop(task_id), when))
    return intervals, open_claims


def phase_at(when, starts):
    """The phase that went on at a moment: the last one started before it."""
    found = None
    for phase, start in starts:
        if when >= start:
            found = phase
    return found


def cut(text, limit):
    return text[:limit] + ("…" if len(text) > limit else "")


class Run:
    """Everything the report reads about one run."""

    def __init__(self, clone, dev, run, logs, events, sessions, since, now):
        self.clone, self.run, self.logs, self.now = Path(clone), run, Path(logs), now
        self.phase_of_card, self.phase_order, self.titles = read_plan(clone)
        self.since = since
        markers = list(self.phase_of_card)
        self.names = {**{status.slug(marker): marker for marker in markers}, **{marker: marker for marker in markers}}
        self.status = status_events(clone, since, markers)
        self.problems = read_problems(clone, since)
        self.merged = phase_merges(dev, run, since)
        self.agents = read_agents(events, self.phase_of, self.names)
        self.checks = check_times(events, self.names)
        self.with_events = any(event.get("event") == "check" for event in events)
        self.sessions = sessions
        self.intervals, self.still_open = work_intervals(self.status)
        self.phases = self.phases_of_run()

    def phase_of(self, task_id):
        return self.phase_of_card.get(task_id) or status.phase_of(task_id)

    def phases_of_run(self):
        """The phases that the status history of the run touches, in the
        order of the cards."""
        touched = []
        for _, task_id, what in self.status:
            # Only what was taken: the check of the cards writes findings on the
            # tasks of the next phase before any of them is taken.
            if what.startswith("claimed") and self.phase_of(task_id) not in touched:
                touched.append(self.phase_of(task_id))
        known = [phase for phase in self.phase_order if phase in touched]
        return known + [phase for phase in touched if phase not in known]

    def title(self, phase):
        return self.titles.get(phase, ("", ""))[1]

    def key(self, phase):
        return self.titles.get(phase, ("", ""))[0]

    def phase_starts(self):
        """The start of each phase for its tokens: the minute of its first
        claim. The orchestrator prepares the claim in the moments before it
        (the branch of the phase, the card), and that belongs to the phase."""
        starts = []
        for phase in self.phases:
            claims = [when for when, task_id, what in self.status
                      if self.phase_of(task_id) == phase and what.startswith("claimed")]
            if claims:
                starts.append((phase, min(claims).replace(second=0, microsecond=0)))
        return sorted(starts, key=lambda pair: pair[1])

    def tokens_of_task(self, task_id):
        """The tokens of the agents made for one task: its developer, the code
        search for it, its tester in the mode "task"."""
        return weighted(sum((agent["tokens"] for agent in self.agents if agent["task"] == task_id), Counter()))

    def orchestrator_tokens(self):
        """The tokens of the orchestrator by phase, over all its sessions:
        each answer goes to the phase that went on at its time; before the
        first phase, to None."""
        starts = self.phase_starts()
        by_phase = defaultdict(Counter)
        for log in self.sessions:
            for when, usage in answers(journal_entries(log)):
                if when >= self.since:
                    by_phase[phase_at(when, starts)] += count([usage])
        return by_phase

    def session_gaps(self):
        """The gaps between the sessions of the orchestrator: (end of one, start of the next)."""
        spans = []
        for log in self.sessions:
            entries = journal_entries(log)
            if entries:
                spans.append((moment(entries[0]["timestamp"]), moment(entries[-1]["timestamp"])))
        gaps, end = [], None
        for start, stop in sorted(spans):
            if end is not None and start > end:
                gaps.append((end, start))
            end = stop if end is None else max(end, stop)
        return gaps


def phase_heading(phase, title):
    """The name of a phase: "Phase 1. Service skeleton", or "Phase 1"."""
    return f"Phase {phase}. {title}" if title else f"Phase {phase}"


def phase_section(run, phase, previous_end, orchestrator):
    """The lines of one phase in phases.md, its end and its summary row."""
    ids = []
    for _, task_id, _ in run.status:
        if run.phase_of(task_id) == phase and task_id not in ids:
            ids.append(task_id)
    tasks = [task_id for task_id in ids if not status.is_checkpoint(task_id)]
    checkpoint = next((task_id for task_id in ids if status.is_checkpoint(task_id)), None)
    events = [event for event in run.status if run.phase_of(event[1]) == phase]
    start = min(when for when, _, what in events if what.startswith("claimed"))
    handed = [when for when, task_id, what in events if task_id in tasks and what.startswith("handed in")]
    done = [when for when, task_id, what in events if task_id in tasks and what == "done"]
    checkpoint_claimed = next((w for w, t, what in events if t == checkpoint and what.startswith("claimed")), None)
    checkpoint_done = next((w for w, t, what in events if t == checkpoint and what == "done"), None)
    end = run.merged.get(phase)
    if end is None and checkpoint_done:
        end = checkpoint_done
    elif end is None and not checkpoint and tasks and all(
        [what for _, t, what in events if t == task_id][-1] == "done" for task_id in tasks
    ):
        end = max(done)
    finished = end is not None

    busy, rows, work_sum, developer_parts = [], [], datetime.timedelta(), []
    for task_id in tasks:
        parts = list(run.intervals.get(task_id, []))
        if task_id in run.still_open:
            parts.append((run.still_open[task_id], run.now))
        busy += parts
        developer_parts += parts
        work = sum((b - a for a, b in parts), datetime.timedelta())
        work_sum += work
        if run.checks.get(task_id):
            check = length(sum((b - a for a, b in run.checks[task_id]), datetime.timedelta()))
        else:
            estimate = estimated_check(run.logs, task_id)
            check = "≈" + length(estimate) if estimate else "—"
        returns = sum(1 for _, t, what in events if t == task_id and what.startswith("rejected"))
        important = [text for big, text in run.problems.get(task_id, []) if big]
        minor = [text for big, text in run.problems.get(task_id, []) if not big]
        note = "; ".join(cut(text, NOTE_IN_TABLE) for text in important) or "—"
        rows.append(f"| {task_id} | {length(work)} | {approx(run.tokens_of_task(task_id))} | {check} | "
                    f"{tests_seconds(run.logs, task_id):.1f} | {returns} | {len(minor)} | {note} |")

    phase_check = (min(done) - max(handed)) if handed and done and min(done) > max(handed) else None
    if phase_check:
        busy.append((max(handed), min(done)))
    checkpoint_time = (checkpoint_done or run.now) - checkpoint_claimed if checkpoint_claimed else None
    if checkpoint_claimed:
        busy.append((checkpoint_claimed, checkpoint_done or run.now))
    review = None
    if checkpoint:
        review = file_time(run.logs / f"{checkpoint}-review.md")
        reviewers = [agent["end"] for agent in run.agents
                     if agent["type"] == "reviewer" and agent["end"] and agent["phase"] == phase]
        if review is None and reviewers:
            review = max(reviewers)
    last_done = checkpoint_done or (max(done) if done and not checkpoint else None)
    merge_time = (run.merged[phase] - last_done) if phase in run.merged and last_done else None
    if merge_time:
        busy.append((last_done, run.merged[phase]))
    span = (end or run.now) - start
    idle = span - union_length(busy)
    between_sessions = overlap(run.session_gaps(), start, end or run.now)
    returns = sum(1 for _, t, what in events if t == checkpoint and what.startswith("rejected"))
    tokens = sum(weighted(agent["tokens"]) for agent in run.agents if agent["phase"] == phase)
    tokens += weighted(orchestrator.get(phase, Counter()))

    title = run.title(phase)
    heading = "## " + phase_heading(phase, title)
    tasks_text = f"{len(tasks)} tasks" + (f" and checkpoint {checkpoint}" if checkpoint else ", no checkpoint")
    if checkpoint_time is None:
        checkpoint_row = f"| Checkpoint {checkpoint} (review, fixes, check) | — |" if checkpoint else None
    else:
        checkpoint_row = (f"| Checkpoint {checkpoint} (review, fixes, check) | {length(checkpoint_time)}"
                          f"{'' if checkpoint_done else ', going on'}"
                          f"{f'; returns {returns}' if returns else ''}; review ready at {clock(review)} |")
    lines = [
        heading + ("" if finished else " — not finished"), "",
        f"Start {clock(start)}, end {clock(end) if finished else 'still going'}, length {length(span)}; {tasks_text}.", "",
        "| Task | Developer's work | Tokens, ≈ | Check after the merge | Tests in it, s | Returns | Minor findings "
        "| Important problems |",
        "|---|---|---|---|---|---|---|---|", *rows, "",
        "| Item | Time |", "|---|---|",
        f"| Work of the developers, sum | {length(work_sum)} |",
        f"| Work of the developers by the clock (two slots) | {length(union_length(developer_parts))} |",
        f"| Check of the whole phase by the tester | {length(phase_check)} |",
        *([checkpoint_row] if checkpoint_row else []),
        f"| Merge of the phase after the {'checkpoint' if checkpoint else 'last task'} | {length(merge_time)} |",
        f"| Idle (nothing going on) | {length(idle)} |",
        *([f"| Between the sessions of the orchestrator | {length(between_sessions)} |"] if minutes(between_sessions) else []),
        f"| Tokens of the phase, all agents and the orchestrator | {approx(tokens)} |", "",
    ]
    checkpoint_problems = run.problems.get(checkpoint, []) if checkpoint else []
    if checkpoint_problems:
        important = [text for big, text in checkpoint_problems if big]
        lines.append(f"Checkpoint: important entries {len(important)}, "
                     f"minor {len(checkpoint_problems) - len(important)}.")
        lines += [f"- {cut(text, NOTE_IN_LIST)}" for text in important]
        lines.append("")
    if previous_end:
        lines += [f"Between the end of the previous phase and the start of this one: {length(start - previous_end)}.", ""]
    return lines, start, end, (phase, title, span, len(tasks), finished, idle)


def formula(run):
    """The section that explains the column "Tokens, ≈", with the first task
    of the run as its example."""
    first = next((task_id for _, task_id, what in run.status
                  if what.startswith("claimed") and not status.is_checkpoint(task_id)
                  and any(agent["task"] == task_id for agent in run.agents)), None)
    lines = [
        "## How the tokens are counted", "",
        "\"Tokens, ≈\" is one number for an agent, a task or a phase: all the tokens of the journals of Claude Code",
        "as plain input. Each kind of token is multiplied by its weight: how many times it costs more or less than",
        "plain input:", "",
        "| Kind | Weight |", "|---|---|",
        *[f"| {name} | ×{WEIGHTS[kind]:g} |" for kind, name in (
            ("output_tokens", "written by the model"),
            ("cache_creation_input_tokens", "written to the cache"),
            ("input_tokens", "new input"),
            ("cache_read_input_tokens", "read from the cache"),
        )], "",
    ]
    if first:
        total = sum((agent["tokens"] for agent in run.agents if agent["task"] == first), Counter())
        lines += [f"For example, task {first}: {amount(total['output_tokens'])}×5 + "
                  f"{amount(total['cache_creation_input_tokens'])}×1.25 + {amount(total['input_tokens'])} + "
                  f"{amount(total['cache_read_input_tokens'])}×0.05 = {approx(weighted(total))} tokens.", ""]
    lines += [
        "A task: the agents made for it (its developer, the code search for it, its tester in the mode \"task\").",
        "A phase: all its agents (the tasks, the tester of the phase, the checkpoint) and the orchestrator while it",
        "went on. Agents of another model are counted with the same weights.", "",
    ]
    return lines


def intro(run):
    return [
        f"The tasks of `docs/tasks/tasks.md` were carried out by agents of Claude Code on the branch `{run.run}`:",
        "the developers wrote the code, the tester checked it, the reviewer looked at the work at the checkpoints,",
        "the orchestrator gave out the tasks and merged them.", "",
    ]


def phases_report(run, orchestrator):
    lines = [
        "# Run of the tasks: phases", "",
        *intro(run),
        f"Report at {clock(run.now)}. From the status commits on the status server, `problems.md`, the events and",
        f"the logs of `out/runs/{run.run}/` and the merges of the phases on the branch `{run.run}`. Local time.", "",
    ]
    totals, previous_end, first_start, last_end = [], None, None, None
    for phase in run.phases:
        section, start, end, total = phase_section(run, phase, previous_end, orchestrator)
        lines += section
        totals.append(total)
        previous_end = end
        first_start = first_start or start
        last_end = end or run.now
    lines += ["## Summary", "", "| Phase | Tasks | Length | Finished |", "|---|---|---|---|"]
    lines += [f"| {phase_heading(phase, title)} | {tasks} | {length(span)} | {'yes' if finished else 'no'} |"
              for phase, title, span, tasks, finished, _ in totals]
    lines.append("")
    if first_start:
        whole = last_end - first_start
        in_phases = sum((span for _, _, span, _, _, _ in totals), datetime.timedelta())
        idle_in_phases = sum((idle for *_, idle in totals), datetime.timedelta())
        lines += [f"The work went from {local(first_start).strftime('%d.%m.%Y %H:%M')} to {clock(last_end)}: "
                  f"{length(whole)}; between the phases {length(whole - in_phases)}, idle inside the phases "
                  f"{length(idle_in_phases)}.", ""]
    gaps = run.session_gaps()
    if gaps:
        lines += ["Between the sessions of the orchestrator: "
                  + ", ".join(f"{clock(a)}–{clock(b)} ({length(b - a)})" for a, b in gaps) + ".", ""]
    check_note = ("from the events of the build check" if run.with_events
                  else "estimated from the times of the files (≈): this run has no events of the build check")
    lines += [
        "## What is not measured here", "",
        "- The build, the tests and the writing of code inside the work of a developer: in `agents.md`, from the",
        "  journals of the agents; here the work of a developer is the time from the claim to the hand-in.",
        f"- The check after the merge: {check_note}.",
        "- The work of the tester inside a checkpoint apart from the fixes: in `agents.md`.", "",
    ]
    return lines + formula(run)


def time_cells(total, sums, tokens):
    return " | ".join([hours(total)] + [hours(sums[name]) for name in COLUMNS] + [approx(tokens)])


def by_type(agents):
    """The agents summed by type: {type: (seconds, sums by column, tokens)}."""
    found = {}
    for agent in agents:
        total, sums, tokens = found.get(agent["type"], (0.0, Counter(), Counter()))
        sums = sums + Counter(agent["sums"])
        found[agent["type"]] = (total + agent["total"], sums, tokens + agent["tokens"])
    return found


def type_order(kind):
    order = list(AGENT_MANY)
    return order.index(kind) if kind in order else len(order) - 1


def agent_label(agent):
    label = agent["name"]
    if not agent["journal"]:
        return label + " (no journal)"
    return label if agent["finished"] else label + " (not finished)"


def agents_report(run, orchestrator):
    dash = " | ".join(["—"] * (len(COLUMNS) + 1))
    lines = [
        "# Run of the tasks: time of the agents", "",
        *intro(run),
        "From the journals of the agents. Every gap between two entries of a journal is given to what ended it:", "",
        "- **model thinking and writing**: from the answer of a command to the next step of the model;",
        "- **build and tests**: the build and test commands of the product, and waiting for",
        "  them in a loop of `sleep`; the build and the tests almost always go in one command, so in one column;",
        "- **mechanical checks**: `tools/check.sh`, `check_build.py`, `check_phase.py` (not the review: the review is",
        "  the row \"reviewer\");",
        "- **other commands**: reading files, edits, git, running the product;",
        "- **waiting**: while a task in the background went on and the agent did nothing.", "",
        "The columns add up to \"Total\". All the time in hours and minutes (h:min), roughly; `<0:01` is less than",
        "a minute; the start is local time. The check after a merge by the orchestrator is not here: it is in",
        "`phases.md`.", "",
        f"*Updated: {clock(run.now)}.*", "",
        "## By phase", "",
        f"| Phase | Who | {TIME_HEADER} |", "|---|---|---|---|---|---|---|---|---|",
    ]
    for phase in run.phases:
        of_phase = [agent for agent in run.agents if agent["phase"] == phase]
        types = by_type(of_phase)
        for kind in sorted(types, key=type_order):
            total, sums, tokens = types[kind]
            lines.append(f"| {phase} | {AGENT_MANY.get(kind, kind)} | {time_cells(total, sums, weighted(tokens))} |")
        orchestrator_tokens = weighted(orchestrator.get(phase, Counter()))
        if phase in orchestrator:
            lines.append(f"| {phase} | {AGENT_MANY[ORCHESTRATOR]} | {dash} | {approx(orchestrator_tokens)} |")
        everything = sum(weighted(agent["tokens"]) for agent in of_phase) + orchestrator_tokens
        lines.append(f"| {phase} | **whole phase** | {dash} | **{approx(everything)}** |")
    lines += ["", "## By agent", "", f"| Start | Agent | Task | {TIME_HEADER} |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for agent in run.agents:
        lines.append(f"| {clock(agent['start'])} | {AGENT_ONE.get(agent['type'], agent['type'])} | {agent_label(agent)} | "
                     f"{time_cells(agent['total'], agent['sums'], weighted(agent['tokens']))} |")
    lines += ["", f"| Agent | {TIME_HEADER} |", "|---|---|---|---|---|---|---|---|"]
    grand_total, grand_sums, grand_tokens = 0.0, Counter(), 0.0
    types = by_type(run.agents)
    for kind in sorted(types, key=type_order):
        total, sums, tokens = types[kind]
        lines.append(f"| {AGENT_MANY.get(kind, kind)} | {time_cells(total, sums, weighted(tokens))} |")
        grand_total, grand_sums, grand_tokens = grand_total + total, grand_sums + sums, grand_tokens + weighted(tokens)
    if orchestrator:
        all_orchestrator = weighted(sum(orchestrator.values(), Counter()))
        lines.append(f"| {AGENT_MANY[ORCHESTRATOR]} | {dash} | {approx(all_orchestrator)} |")
        grand_tokens += all_orchestrator
    lines += [f"| **Total** | {time_cells(grand_total, grand_sums, grand_tokens)} |", ""]
    return lines + formula(run)


def phase_label(phase):
    return BEFORE_FIRST_PHASE if phase is None else phase


def tokens_report(run, orchestrator):
    lines = [
        "# Run of the tasks: tokens", "",
        *intro(run),
        "From the journals of Claude Code: every answer of the model records how many tokens it took. \"Read from",
        "the cache\" is the whole conversation that the model reads again at each step; it costs less than new",
        "input. The orchestrator is the main conversation, all its sessions; by phase, by the time of the start of",
        "each phase. The price in money is by the counter of the quota, not from here. The time of the agents is",
        "in `agents.md` next to this file.", "",
        f"*Updated: {clock(run.now)}.*", "",
        "## By phase", "",
        f"| Phase | Who | {TOKEN_HEADER} |", "|---|---|---|---|---|---|---|---|",
    ]
    phase_totals = []
    if None in orchestrator:
        lines.append(f"| {BEFORE_FIRST_PHASE} | {AGENT_MANY[ORCHESTRATOR]} | {token_cells(orchestrator[None])} |")
        phase_totals.append((None, orchestrator[None]))
    for phase in run.phases:
        of_phase = [agent for agent in run.agents if agent["phase"] == phase]
        types = by_type(of_phase)
        whole = Counter()
        for kind in sorted(types, key=type_order):
            lines.append(f"| {phase} | {AGENT_MANY.get(kind, kind)} | {token_cells(types[kind][2])} |")
            whole += types[kind][2]
        if phase in orchestrator:
            lines.append(f"| {phase} | {AGENT_MANY[ORCHESTRATOR]} | {token_cells(orchestrator[phase])} |")
            whole += orchestrator[phase]
        phase_totals.append((phase, whole))
    lines += ["", f"| Phase | {TOKEN_HEADER} |", "|---|---|---|---|---|---|---|"]
    lines += [f"| {phase_label(phase)} | {token_cells(total)} |" for phase, total in phase_totals]
    lines += ["", "## By agent", "", f"| Agent | {TOKEN_HEADER} |", "|---|---|---|---|---|---|---|"]
    grand = Counter()
    types = by_type(run.agents)
    for kind in sorted(types, key=type_order):
        lines.append(f"| {AGENT_MANY.get(kind, kind)} | {token_cells(types[kind][2])} |")
        grand += types[kind][2]
    if orchestrator:
        all_orchestrator = sum(orchestrator.values(), Counter())
        lines.append(f"| {AGENT_MANY[ORCHESTRATOR]} | {token_cells(all_orchestrator)} |")
        grand += all_orchestrator
    lines += [f"| **Total** | {token_cells(grand)} |", "",
              "## By task", "", f"| Start | Agent | Task | {TOKEN_HEADER} |", "|---|---|---|---|---|---|---|---|---|"]
    for agent in run.agents:
        if sum(agent["tokens"].values()):
            lines.append(f"| {clock(agent['start'])} | {AGENT_ONE.get(agent['type'], agent['type'])} | "
                         f"{agent_label(agent)} | {token_cells(agent['tokens'])} |")
    # One number for each task, for the table of the tasks in the result of the run.
    ids = []
    for agent in run.agents:
        if isinstance(agent["task"], str) and agent["task"] not in ids:
            ids.append(agent["task"])
    lines += ["", "## Total by task", "",
              "All the agents of a task together: its developers, the code search for it, its tester when it is",
              "checked alone; for a checkpoint, its reviewer, the fixes and their check. The check of a whole phase",
              "belongs to the phase, not to its tasks.", "",
              "| Task | Tokens, ≈ |", "|---|---|"]
    lines += [f"| {task_id} | {approx(run.tokens_of_task(task_id))} |" for task_id in ids]
    return lines + [""] + formula(run)


def write_report(run, out):
    """Write the three files of the report into the folder `out`."""
    orchestrator = run.orchestrator_tokens()
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    texts = {
        "phases.md": phases_report(run, orchestrator),
        "agents.md": agents_report(run, orchestrator),
        "tokens.md": tokens_report(run, orchestrator),
    }
    for name, lines in texts.items():
        (out / name).write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8", newline="\n")
    return [out / name for name in REPORT_FILES]


# ---------------------------------------------------------------------------
# The call


def reports_folder(clone, results=None):
    """The folder of the reports of the runs in a clone: `results` of the
    settings of the product (docs/results by default), or the old
    docs/work/run-reports in a clone that has only the old folder of the
    tasks."""
    if status.status_in(clone).parent == status.OLD_TASKS_FOLDER:
        return OLD_REPORTS
    return Path(results) if results else REPORTS


def parse_arguments(argv):
    parser = argparse.ArgumentParser(description="Report of the time and the tokens of a run of tasks by agents.")
    parser.add_argument("--repo", required=True, help="the clone of the status server")
    parser.add_argument("--dev", help="the main folder of the product, with the run branch (default: the current one)")
    parser.add_argument("--run", help="the branch of the run (default: the current branch of --dev)")
    parser.add_argument("--logs", help="the logs and the events of the run (default: <dev>/out/runs/<run>)")
    parser.add_argument("--out", help="the folder of the report (default: <repo>/<results of the product>/<run>)")
    parser.add_argument("--since", help="the start of the run, ISO 8601 (default: the marker, the events, the sessions)")
    parser.add_argument("--session", help="an old run without events: the folder of the session of the orchestrator")
    parser.add_argument("--phase", help="with --commit: the phase just closed; without it, the report of the whole run")
    parser.add_argument("--commit", action="store_true", help="commit the report in the clone and push it to the server")
    return parser.parse_args(argv)


def start_of_run(dev, events, sessions, since):
    """The start of the run: as given, or the time `started` of the marker,
    or else the earliest event or step of a session of the orchestrator."""
    if since:
        return moment(since)
    marker = Path(dev) / MARKER
    if marker.is_file():
        try:
            started = json.loads(marker.read_text(encoding="utf-8")).get("started")
            if started:
                return moment(started)
        except (OSError, ValueError):
            pass
    times = [moment(event["time"]) for event in events if event.get("time")]
    for log in sessions:
        entries = journal_entries(log)
        if entries:
            times.append(moment(entries[0]["timestamp"]))
    if not times:
        raise ReportError("no start of the run: no marker, no events and no session; give --since")
    return min(times)


def commit_and_push(clone, files, subject, body):
    """Commit the files of the report and push the commit to the server.
    Returns False when the server refused the push: the commit is then
    dropped, and the caller makes the report again on the fresh history."""
    branch = git(clone, "symbolic-ref", "--short", "HEAD").strip()
    git(clone, "add", "--", *[str(path.relative_to(clone)).replace("\\", "/") for path in files])
    if not git(clone, "diff", "--cached", "--name-only").strip():
        print("the report has not changed: nothing to commit")
        return True
    before = git(clone, "rev-parse", "HEAD").strip()
    status.commit(clone, subject, body)
    pushed = subprocess.run(["git", "-C", str(clone), "push", "--quiet", status.REMOTE, f"HEAD:refs/heads/{branch}"],
                            capture_output=True, text=True, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    if pushed.returncode == 0:
        return True
    git(clone, "reset", "--quiet", "--hard", before)
    return False


def make_report(arguments, now=None):
    """Read the run and write its report; with --commit, also commit and
    push it. Returns the paths of the files."""
    clone = Path(arguments.repo).resolve()
    dev = Path(arguments.dev) if arguments.dev else product.product_folder()
    settings = product.load_folder(dev)
    use_build_commands(settings.build_commands)
    run = arguments.run or git(dev, "rev-parse", "--abbrev-ref", "HEAD").strip()
    logs = Path(arguments.logs) if arguments.logs else dev / RUN_LOGS / run
    out = Path(arguments.out).resolve() if arguments.out else clone / reports_folder(clone, settings.results) / run
    events = events_of_session(arguments.session) if arguments.session else read_events(logs / EVENTS_NAME)
    sessions = session_logs(events, arguments.session)
    since = start_of_run(dev, events, sessions, arguments.since)
    if not arguments.commit:
        return write_report(Run(clone, dev, run, logs, events, sessions, since, now or utc_now()), out)
    try:
        out.relative_to(clone)
    except ValueError:
        raise ReportError(f"with --commit the report goes into the clone, not {out}") from None
    status.check_server(clone)
    for _ in range(PUSH_TRIES):
        status.bring_to_server(clone, git(clone, "symbolic-ref", "--short", "HEAD").strip())
        report = Run(clone, dev, run, logs, events, sessions, since, now or utc_now())
        files = write_report(report, out)
        phase = arguments.phase or (report.phases[-1] if report.phases else None)
        key = report.key(phase) if phase else ""
        what = f"after phase {arguments.phase}" if arguments.phase else "of the run"
        body = (f"The report of the run {run} {what}: phases.md, agents.md and tokens.md in "
                f"{out.relative_to(clone).as_posix()}, made by run_report.py of the orchestrator from the status "
                "history, the events of the run and the journals of the agents.")
        if commit_and_push(clone, files, f"{key + ': ' if key else ''}Status - run report {what}", body):
            return files
    raise ReportError(f"the server refused the report {PUSH_TRIES} times")


def main(argv=None):
    arguments = parse_arguments(argv)
    try:
        files = make_report(arguments)
    except (ReportError, status.StatusError, product.ProductError) as error:
        print(error, file=sys.stderr)
        return EXIT_FAILED
    except (OSError, ValueError) as error:
        print(f"the report cannot be made: {error}", file=sys.stderr)
        return EXIT_FAILED
    print(Path(files[0]).parent)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
