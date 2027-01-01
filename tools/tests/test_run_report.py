"""Tests of the report of a run, `tools/orchestrator/run_report.py`.

Each test builds a small run of its own in a fresh folder of the temporary
folder of the system: a status server (a bare git repository) and its clone
with the cards and the status commits of two phases, at times written in
UTC ("Z") and in "+02:00"; the problems file; this repository with the
merge of phase 1 on the run branch; the events of the run, the logs of the
merges, the journals of the agents and two sessions of the orchestrator.

The run, in UTC:

    09:59   session 1 of the orchestrator starts (an answer before phase 1)
    10:00   claims 1.1 and 1.2          10:20 hands in 1.1, 10:30 hands in 1.2
    10:35   1.1 done, 1.2 rejected      10:36 claims 1.2 again, 10:46 hands it in
    10:50   1.2 done                    10:51 claims K1, 11:01 hands it in, 11:05 done
    11:10   phase 1 merged; session 1 ends
    11:15   claims 2.1 (phase 2 has no checkpoint); 11:20 session 2 starts
    11:25   hands in 2.1, 11:30 done

Run from the repository root, without the bytecode cache:

    PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tools/orchestrator/tests -p test_run_report.py -v
"""

import contextlib
import datetime
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_report  # noqa: E402
import status  # noqa: E402

RUN = "run"
DAY = "2026-12-25"

TASKS_MD = textwrap.dedent(
    """\
    # Tasks

    ## Phase 1. First phase

    *Phase 1: First phase*

    ### Task 1.1. One

    *Phase 1 \u00b7 One \u00b7 depends on: none*

    ### Task 1.2. Two

    *Phase 1 \u00b7 Two \u00b7 depends on: none*

    ### Checkpoint K1

    *Phase 1 \u00b7 Checkpoint K1 \u00b7 depends on: 1.1, 1.2*

    ## Phase 2. Second phase

    *Jira PRJ-99: Phase 2: Second phase*

    ### Task 2.1. Three

    *Phase 2 \u00b7 Three \u00b7 depends on: K1*
    """
)

# The status file of the clone. The key of the issue of a phase lives only
# here, where the orchestrator wrote it when it opened the issue in the
# tracker; the other key that an older file wrote under the heading of
# phase 2 in the cards is not read.
STATUS_FILE_DATA = {
    "version": 3,
    "tasks": {},
    "phases": {"1": {"hash": None, "checked": False, "key": "PRJ-10"},
               "2": {"hash": None, "checked": False, "key": "PRJ-20"}},
}

# The status commits: (time, subject). Some times are in "+02:00": the
# report turns every time into the local time of the machine.
STATUS_COMMITS = [
    ("09:58:00Z", "PRJ-11: Status - tasks of phases 1, 2 added"),
    ("10:00:00Z", "PRJ-11: Status - 1.1 claimed by orchestrator"),
    ("12:00:00+02:00", "PRJ-12: Status - 1.2 claimed by orchestrator"),
    ("10:20:00Z", "PRJ-11: Status - 1.1 handed in for the test"),
    ("12:30:00+02:00", "PRJ-12: Status - 1.2 handed in for the test"),
    ("10:35:00Z", "PRJ-11: Status - 1.1 done"),
    ("10:35:10Z", "PRJ-12: Status - 1.2 rejected by the tester"),
    ("10:36:00Z", "PRJ-12: Status - 1.2 claimed by orchestrator"),
    ("10:46:00Z", "PRJ-12: Status - 1.2 handed in for the test"),
    ("10:50:00Z", "PRJ-12: Status - 1.2 done"),
    ("10:51:00Z", "PRJ-13: Status - K1 claimed by orchestrator"),
    ("11:01:00Z", "PRJ-13: Status - K1 handed in for the test"),
    ("11:05:00Z", "PRJ-13: Status - K1 done"),
    ("13:15:00+02:00", "PRJ-21: Status - 2.1 claimed by orchestrator"),
    ("11:25:00Z", "PRJ-21: Status - 2.1 handed in for the test"),
    ("11:30:00Z", "PRJ-21: Status - 2.1 done"),
]

PROBLEMS_MD = textwrap.dedent(
    f"""\
    # Problems of the run

    - {DAY}T10:35:10Z - 1.2 (PRJ-12) - the list is not sorted

    ## Later (minor findings)

    - {DAY}T10:35:00Z - 1.1 (PRJ-11) - a long line
    - {DAY}T11:04:00Z - K1 (PRJ-13) - a name could be shorter
    """
)


def utc(clock):
    """A moment of the day of the test from "10:00:00" (UTC)."""
    return run_report.moment(f"{DAY}T{clock}Z")


def local_clock(clock):
    """The local time of day of a moment of the test, as the report writes it."""
    return utc(clock).astimezone().strftime("%H:%M")


def git(folder, *arguments, when=None):
    environment = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    if when:
        environment.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
    return subprocess.run(["git", "-C", str(folder), *arguments], capture_output=True, text=True,
                          encoding="utf-8", env=environment, check=True).stdout


def entry(clock, kind, content=None, usage=None, message_id=None):
    """One entry of a journal of the coding assistant."""
    message = {"role": kind, "content": content if content is not None else []}
    if usage is not None:
        message["usage"] = usage
        message["id"] = message_id
    return {"type": kind, "timestamp": f"{DAY}T{clock}Z", "message": message}


def usage(output=0, new=0, written=0, read=0):
    return {"output_tokens": output, "input_tokens": new, "cache_creation_input_tokens": written,
            "cache_read_input_tokens": read}


def write_journal(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(item) + "\n" for item in entries), encoding="utf-8")


def developer_journal(start, job, prefix):
    """A developer of five minutes: one minute of the model, a build of three
    minutes, one more minute of the model; two answers with tokens."""
    hour, minute = int(start[:2]), int(start[3:5])

    def at(minutes):
        total = hour * 60 + minute + minutes
        return f"{total // 60:02d}:{total % 60:02d}:10"

    tool = {"type": "tool_use", "id": f"{prefix}-t1", "name": "Bash", "input": {"command": "cmake --build build"}}
    result = {"type": "tool_result", "tool_use_id": f"{prefix}-t1", "content": "built"}
    return [
        entry(at(0), "user", job),
        entry(at(1), "assistant", [tool], usage(output=1000, new=10, written=2000, read=100_000), f"{prefix}-m1"),
        entry(at(1), "assistant", [tool], usage(output=1000, new=10, written=2000, read=100_000), f"{prefix}-m1"),
        entry(at(4), "user", [result]),
        entry(at(5), "assistant", [{"type": "text", "text": "Done."}], usage(output=500, read=50_000), f"{prefix}-m2"),
    ]


class RunReportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """The status server, its clone and this repository, built with git
        once for all the tests; each test copies them."""
        cls.template = Path(tempfile.mkdtemp(prefix="orch-run-report-template-"))
        cls.addClassCleanup(shutil.rmtree, cls.template, ignore_errors=True)
        builder = cls.__new__(cls)
        builder.root = cls.template
        builder.make_status_server()
        builder.make_dev()
        # A path relative to the clone, so that a copy of the clone pushes to
        # the copy of the server next to it.
        git(builder.clone, "remote", "set-url", "origin", "../server.git")

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="orch-run-report-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        for name in ("server.git", "server-clone", "dev"):
            shutil.copytree(self.template / name, self.root / name)
        self.server = self.root / "server.git"
        self.clone = self.root / "server-clone"
        self.dev = self.root / "dev"
        self.logs = self.dev / "out" / "runs" / RUN
        self.sessions = self.root / "sessions"
        self.session_1 = self.sessions / "s1.jsonl"
        self.session_2 = self.sessions / "s2.jsonl"
        self.events = []
        self.make_agents_and_sessions()
        self.write_events()

    # -- the run -----------------------------------------------------------

    def make_status_server(self, commits=STATUS_COMMITS, name="server"):
        self.server = self.root / f"{name}.git"
        git(self.root, "init", "-q", "--bare", "-b", RUN, str(self.server))
        self.clone = self.root / f"{name}-clone"
        git(self.root, "clone", "-q", str(self.server), str(self.clone))
        git(self.clone, "config", "user.name", "Test")
        git(self.clone, "config", "user.email", "test@example.com")
        tasks = self.clone / "docs" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "tasks.md").write_text(TASKS_MD, encoding="utf-8")
        reports = self.clone / "docs" / "results" / RUN
        reports.mkdir(parents=True)
        (reports / "problems.md").write_text(PROBLEMS_MD, encoding="utf-8")
        (self.clone / status.STATUS_FILE).write_text(json.dumps(STATUS_FILE_DATA), encoding="utf-8")
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-q", "-m", "PRJ-10: Phase 1 - cards", when=f"{DAY}T09:00:00Z")
        # The empty status commits in one process of git, not one each.
        stream = []
        for number, (clock, subject) in enumerate(commits):
            moment = datetime.datetime.fromisoformat(f"{DAY}T{clock}".replace("Z", "+00:00"))
            offset = moment.strftime("%z")
            message = subject.encode("utf-8")
            stream.append(f"commit refs/heads/{RUN}\ncommitter Test <test@example.com> {int(moment.timestamp())} {offset}\n"
                          f"data {len(message)}\n{subject}\n" + (f"from refs/heads/{RUN}^0\n" if number == 0 else "") + "\n")
        subprocess.run(["git", "-C", str(self.clone), "fast-import", "--quiet"], input="".join(stream).encode("utf-8"),
                       capture_output=True, check=True)
        git(self.clone, "push", "-q", "origin", RUN)

    def make_dev(self):
        """This repository: the run branch with the merge of phase 1."""
        self.dev = self.root / "dev"
        self.dev.mkdir()
        git(self.dev, "init", "-q", "-b", RUN)
        git(self.dev, "config", "user.name", "Test")
        git(self.dev, "config", "user.email", "test@example.com")
        git(self.dev, "commit", "-q", "--allow-empty", "-m", "base", when=f"{DAY}T09:00:00Z")
        message = "PRJ-10: Phase 1 - First phase\n\nCommit 1: Merge - phase 1 into run\n\nThe phase."
        git(self.dev, "commit", "-q", "--allow-empty", "-m", message, when=f"{DAY}T11:10:00Z")
        self.logs = self.dev / "out" / "runs" / RUN
        self.logs.mkdir(parents=True)
        (self.logs / "1.1-1-merge.log").write_text("Total Test time (real) =   2.50 sec\n", encoding="utf-8")

    def agent(self, agent_id, kind, session, journal, job, launched=None, stopped=True, description=""):
        """An agent of the run: its journal, its start and, when it ended, its end."""
        path = session.with_suffix("") / "subagents" / f"agent-{agent_id}.jsonl"
        write_journal(path, journal)
        start = launched or journal[0]["timestamp"]
        lines = job.splitlines()
        tasks = [part.strip() for line in lines if line.startswith("Task")
                 for part in line.partition(":")[2].split(",")]
        phase = next((line.partition(":")[2].strip() for line in lines if line.startswith("Phase:")), None)
        common = {"session": session.stem, "session_log": str(session), "agent": agent_id, "type": kind,
                  "tasks": tasks, "phase": phase, "phase_check": job.startswith("Tasks:")}
        self.events.append(dict(common, time=start, event="agent-launched", description=description, background=True))
        if stopped:
            self.events.append(dict(common, time=journal[-1]["timestamp"], event="agent-stopped", agent_log=str(path)))

    def make_agents_and_sessions(self):
        write_journal(self.session_1, [
            entry("09:59:00", "user", "/run-tasks"),
            entry("09:59:30", "assistant", [], usage(output=100), "o1"),
            entry("10:30:00", "assistant", [], usage(output=1000), "o2"),
            entry("11:10:00", "user", "merged"),
        ])
        write_journal(self.session_2, [
            entry("11:20:00", "user", "/run-tasks"),
            entry("11:21:00", "assistant", [], usage(output=2000), "o3"),
        ])
        self.agent("a1", "developer", self.session_1, developer_journal("10:00", "Task: 1.1\nPhase: 1", "a1"), "Task: 1.1\nPhase: 1")
        self.agent("a2", "developer", self.session_1, developer_journal("10:01", "Task: 1.2", "a2"), "Task: 1.2")
        self.agent("a3", "developer", self.session_1, developer_journal("10:36", "Task: 1.2", "a3"), "Task: 1.2")
        self.agent("a4", "tester", self.session_1, developer_journal("10:31", "Tasks: 1.1, 1.2", "a4"),
                   "Tasks: 1.1, 1.2\nPhase: 1")
        self.agent("a5", "reviewer", self.session_1, developer_journal("10:52", "Task: K1", "a5"), "Task: K1")
        # The code search for 2.1 never ended, and its job has no lines: its
        # task comes from its description.
        self.agent("a6", "Explore", self.session_2, developer_journal("11:15", "Look at the code.", "a6"), "",
                   stopped=False, description="Note on the code for 2.1")
        self.agent("a7", "developer", self.session_2, developer_journal("11:16", "Task: 2.1", "a7"), "Task: 2.1")
        self.events.append({"time": f"{DAY}T10:24:00Z", "event": "check", "command": "run", "phase": "1",
                            "log": str(self.logs / "1.1-1-merge.log"), "start": f"{DAY}T10:21:00Z",
                            "end": f"{DAY}T10:24:00Z", "exit": 0, "built": True})

    def write_events(self):
        lines = [json.dumps(event) for event in self.events]
        lines.insert(2, '{"time": "broken')  # two hooks that wrote at once
        (self.logs / "events.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # -- calls -------------------------------------------------------------

    def arguments(self, *extra):
        return run_report.parse_arguments(["--repo", str(self.clone), "--dev", str(self.dev), "--run", RUN, *extra])

    def report(self, *extra):
        """Write the report into the clone and return its three texts."""
        files = run_report.make_report(self.arguments(*extra), now=utc("12:00:00"))
        return {path.name: path.read_text(encoding="utf-8") for path in files}

    def read_run(self):
        events = run_report.read_events(self.logs / "events.jsonl")
        sessions = run_report.session_logs(events)
        since = run_report.start_of_run(self.dev, events, sessions, None)
        return run_report.Run(self.clone, self.dev, RUN, self.logs, events, sessions, since, utc("12:00:00"))

    # -- phases.md ---------------------------------------------------------

    def test_the_lengths_of_a_phase_with_a_checkpoint(self):
        phases = self.report()["phases.md"]
        self.assertIn("## Phase 1. First phase\n", phases)
        self.assertIn(f"Start {local_clock('10:00:00')}, end {local_clock('11:10:00')}, length 1 h 10 min; "
                      "2 tasks and checkpoint K1.", phases)
        self.assertIn("| Work of the developers, sum | 1 h 00 min |", phases)
        self.assertIn("| Work of the developers by the clock (two slots) | 40 min |", phases)
        self.assertIn("| Check of the whole phase by the tester | — |", phases)
        self.assertIn(f"| Checkpoint K1 (review, fixes, check) | 14 min; review ready at {local_clock('10:57:10')} |",
                      phases)
        self.assertIn("| Merge of the phase after the checkpoint | 5 min |", phases)
        self.assertIn("| Idle (nothing going on) | 11 min |", phases)

    def test_a_task_row_holds_its_check_tests_returns_and_problems(self):
        phases = self.report()["phases.md"]
        self.assertIn("| 1.1 | 20 min | ≈18 k | 3 min | 2.5 | 0 | 1 | — |", phases)
        self.assertIn("| 1.2 | 40 min | ≈35 k | — | 0.0 | 1 | 0 | the list is not sorted |", phases)
        self.assertIn("Checkpoint: important entries 0, minor 1.", phases)

    def test_a_phase_without_a_checkpoint_ends_with_its_last_task(self):
        phases = self.report()["phases.md"]
        self.assertIn(f"Start {local_clock('11:15:00')}, end {local_clock('11:30:00')}, length 15 min; "
                      "1 tasks, no checkpoint.", phases)
        self.assertIn("| Merge of the phase after the last task | — |", phases)
        # The tester of 2.1: from its hand-in to its acceptance.
        self.assertIn("| Check of the whole phase by the tester | 5 min |", phases)
        self.assertIn("| Idle (nothing going on) | 0 min |\n| Between the sessions of the orchestrator | 5 min |", phases)
        self.assertIn("Between the end of the previous phase and the start of this one: 5 min.", phases)
        self.assertIn("Between the sessions of the orchestrator: "
                      f"{local_clock('11:10:00')}–{local_clock('11:20:00')} (10 min).", phases)

    def test_the_tokens_of_a_phase_hold_its_agents_and_the_orchestrator(self):
        phases = self.report()["phases.md"]
        # Phase 1: five agents of 17 510 each and the answer of 10:30 (5 000).
        self.assertIn("| Tokens of the phase, all agents and the orchestrator | ≈93 k |", phases)
        # Phase 2: the developer, the code search and session 2 (10 000).
        self.assertIn("| Tokens of the phase, all agents and the orchestrator | ≈45 k |", phases)

    # -- agents.md and tokens.md -------------------------------------------

    def test_the_columns_of_an_agent_add_up_to_its_total(self):
        for agent in self.read_run().agents:
            self.assertAlmostEqual(agent["total"], sum(agent["sums"].values()))
            self.assertEqual((300.0, 120.0, 180.0), (agent["total"], agent["sums"]["model"],
                                                     agent["sums"]["build_test"]))

    def test_the_rows_of_the_agents(self):
        agents = self.report()["agents.md"]
        row = "0:05 | 0:02 | 0:03 | 0:00 | 0:00 | 0:00 | ≈18 k"
        self.assertIn(f"| {local_clock('10:00:10')} | developer | 1.1 | {row} |", agents)
        self.assertIn(f"| {local_clock('10:31:10')} | tester | phase 1 | {row} |", agents)
        self.assertIn(f"| {local_clock('11:15:10')} | code search | 2.1 (not finished) | {row} |", agents)
        self.assertIn("| 1 | developers | 0:15 | 0:06 | 0:09 | 0:00 | 0:00 | 0:00 | ≈53 k |", agents)
        self.assertIn("| 1 | orchestrator | — | — | — | — | — | — | ≈5 k |", agents)
        self.assertIn("| **Total** | 0:35 | 0:14 | 0:21 | 0:00 | 0:00 | 0:00 | ≈138 k |", agents)

    def test_the_check_of_the_cards_of_the_next_phase(self):
        # At the checkpoint of phase 1 the cards of phase 2 are checked: the
        # job names only the phase, so the agent goes to phase 2.
        self.agent("a8", "card-checker", self.session_1, developer_journal("10:53", "Phase: 2", "a8"), "Phase: 2")
        self.write_events()
        agents = self.report()["agents.md"]
        row = "0:05 | 0:02 | 0:03 | 0:00 | 0:00 | 0:00 | ≈18 k"
        self.assertIn(f"| {local_clock('10:53:10')} | card check | phase 2 | {row} |", agents)
        self.assertIn(f"| 2 | card check | {row} |", agents)

    def test_a_developer_under_its_old_name_counts_as_a_developer(self):
        # In a run of an older version the developer was called worker.
        self.agent("a8", "worker", self.session_2, developer_journal("11:30", "Task: 2.1", "a8"), "Task: 2.1")
        self.write_events()
        agents = self.report()["agents.md"]
        self.assertIn(f"| {local_clock('11:30:10')} | developer | 2.1 |", agents)
        self.assertNotIn("worker", agents)

    def test_an_agent_of_the_plugin_counts_under_its_own_name(self):
        self.agent("a8", "orchestrator:developer", self.session_2, developer_journal("11:30", "Task: 2.1", "a8"),
                   "Task: 2.1")
        self.write_events()
        agents = self.report()["agents.md"]
        self.assertIn(f"| {local_clock('11:30:10')} | developer | 2.1 |", agents)
        self.assertNotIn("orchestrator:developer", agents)

    def test_the_build_commands_of_the_product(self):
        self.addCleanup(run_report.use_build_commands, run_report.product.DEFAULT_BUILD_COMMANDS)
        self.assertEqual("build_test", run_report.kind_of_command("python -m unittest discover -s tests"))
        self.assertEqual("other", run_report.kind_of_command("node tests/page/run.mjs"))
        run_report.use_build_commands(r"\bnode\b.*\.mjs")
        self.assertEqual("build_test", run_report.kind_of_command("node tests/page/run.mjs"))
        self.assertEqual("build_test", run_report.kind_of_command("sleep 30; node tests/page/run.mjs"))

    def test_the_check_of_a_run_without_events_by_the_report_under_either_name(self):
        for take, name in ((1, "worker"), (2, "developer")):
            report = self.logs / f"1.1-{take}-{name}.md"
            code = self.logs / f"1.1-{take}-merge.code"
            report.write_text("report\n", encoding="utf-8")
            code.write_text("0\n", encoding="utf-8")
            os.utime(report, (1_000_000, 1_000_000))
            os.utime(code, (1_000_060, 1_000_060))
        self.assertEqual(datetime.timedelta(minutes=2), run_report.estimated_check(self.logs, "1.1"))

    def test_a_finding_on_a_card_of_a_phase_not_started(self):
        # The check of the cards of phase 2 runs at the checkpoint of phase 1,
        # so a finding on 2.1 reaches the history before anything of phase 2
        # is taken: the report after phase 1 leaves phase 2 out.
        till_k1 = STATUS_COMMITS[:STATUS_COMMITS.index(("11:05:00Z", "PRJ-13: Status - K1 done")) + 1]
        self.make_status_server(till_k1 + [("11:06:00Z", "PRJ-21: Status - 2.1 minor finding")], "early")
        phases = self.report("--phase", "1")["phases.md"]
        self.assertIn("Phase 1", phases)
        self.assertNotIn("Phase 2", phases)

    def test_the_tokens_follow_the_weights(self):
        tokens = self.report()["tokens.md"]
        # 1 500 written by the model, 10 new, 2 000 written to the cache,
        # 150 000 read: 1 500×5 + 2 000×1.25 + 10 + 150 000×0.05.
        self.assertIn(f"| {local_clock('10:00:10')} | developer | 1.1 | ≈18 k | 154 k | 2 k | <1 k | 2 k | 150 k |",
                      tokens)
        self.assertIn("For example, task 1.1: 2 k×5 + 2 k×1.25 + <1 k + 150 k×0.05 = ≈18 k tokens.", tokens)
        self.assertIn("| ×0.05 |", tokens)

    def test_the_orchestrator_of_two_sessions_by_phase(self):
        tokens = self.report()["tokens.md"]
        self.assertIn("| before the first phase | orchestrator | ≈<1 k |", tokens)
        self.assertIn("| 1 | orchestrator | ≈5 k |", tokens)
        self.assertIn("| 2 | orchestrator | ≈10 k |", tokens)
        self.assertIn("| orchestrator | ≈16 k |", tokens)

    def test_the_start_of_the_run_is_the_marker_when_there_is_one(self):
        marker = self.dev / run_report.MARKER
        marker.parent.mkdir(parents=True)
        marker.write_text(json.dumps({"run": RUN, "started": f"{DAY}T10:30:00Z"}), encoding="utf-8")
        phases = self.report()["phases.md"]
        # Only what happened since: the claims of 10:00 are before the start.
        self.assertIn("| 1.1 | 0 min |", phases)
        self.assertIn("| 1.2 | 10 min |", phases)

    # -- an old run and the commit -----------------------------------------

    def test_an_old_session_without_events(self):
        session = self.sessions / "s1"
        for path in (session / "subagents").glob("agent-*.jsonl"):
            # The developer of a run of an older version was called worker.
            description = {"a1": "Worker for task 1.1", "a4": "Tester for phase 1"}.get(path.stem[6:], "Other")
            meta = {"agentType": "tester" if path.stem.endswith("a4") else "worker", "description": description}
            path.with_suffix(".meta.json").write_text(json.dumps(meta), encoding="utf-8")
        texts = self.report("--session", str(session), "--out", str(self.root / "old"))
        self.assertIn(f"| {local_clock('10:00:10')} | developer | 1.1 |", texts["agents.md"])
        self.assertIn(f"| {local_clock('10:31:10')} | tester | phase 1 |", texts["agents.md"])
        self.assertIn("this run has no events of the build check", texts["phases.md"])

    def test_the_commit_after_a_phase_reaches_the_server(self):
        files = run_report.make_report(self.arguments("--phase", "1", "--commit"), now=utc("12:00:00"))
        self.assertEqual(self.clone.resolve() / "docs" / "results" / RUN, files[0].parent)
        subject = git(self.server, "log", "-1", "--format=%s", RUN).strip()
        self.assertEqual("PRJ-10: Status - run report after phase 1", subject)
        listed = git(self.server, "ls-tree", "--name-only", f"{RUN}:docs/results/{RUN}").split()
        self.assertEqual(sorted([*run_report.REPORT_FILES, "problems.md"]), listed,
                         "the report and the problems file of the run, which lives with it")

    def test_the_key_of_a_phase_comes_only_from_the_status_file(self):
        # The cards write PRJ-99 under the heading of phase 2: not read; the
        # title of that line is.
        titles = run_report.read_plan(self.clone)[2]
        self.assertEqual(("PRJ-10", "First phase"), titles["1"])
        self.assertEqual(("PRJ-20", "Second phase"), titles["2"])

    def test_a_phase_without_a_key_in_the_status_file_has_none(self):
        # A product without a tracker: no key anywhere, none in the commit.
        data = json.loads(json.dumps(STATUS_FILE_DATA))
        data["phases"]["2"]["key"] = None
        (self.clone / status.STATUS_FILE).write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(("", "Second phase"), run_report.read_plan(self.clone)[2]["2"])

    def test_the_commit_is_dated_in_utc_in_any_time_zone(self):
        # The status script dates its commits so; the report goes into the
        # same history.
        with unittest.mock.patch.dict(os.environ, {"TZ": "EET-2"}):
            run_report.make_report(self.arguments("--phase", "1", "--commit"), now=utc("12:00:00"))
        date = git(self.server, "log", "-1", "--format=%ai", RUN).strip()
        self.assertTrue(date.endswith("+0000"), date)

    def test_the_commit_of_the_run_takes_the_key_of_the_last_phase(self):
        run_report.make_report(self.arguments("--commit"), now=utc("12:00:00"))
        self.assertEqual("PRJ-20: Status - run report of the run",
                         git(self.server, "log", "-1", "--format=%s", RUN).strip())

    def test_the_commit_goes_on_from_a_server_that_moved(self):
        other = self.root / "other"
        git(self.root, "clone", "-q", str(self.server), str(other))
        git(other, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty",
            "-m", "PRJ-21: Status - 2.1 minor finding", when=f"{DAY}T11:40:00Z")
        git(other, "push", "-q", "origin", RUN)
        run_report.make_report(self.arguments("--phase", "1", "--commit"), now=utc("12:00:00"))
        subjects = git(self.server, "log", "-2", "--format=%s", RUN).splitlines()
        self.assertEqual(["PRJ-10: Status - run report after phase 1", "PRJ-21: Status - 2.1 minor finding"],
                         subjects)

    def test_the_command_line(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            code = run_report.main(["--repo", str(self.clone), "--dev", str(self.dev), "--run", RUN,
                                    "--out", str(self.root / "out")])
        self.assertEqual((0, str((self.root / "out").resolve())), (code, output.getvalue().strip()))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = run_report.main(["--repo", str(self.clone), "--dev", str(self.dev), "--run", RUN,
                                    "--out", str(self.root / "out"), "--commit"])
        self.assertEqual(1, code, "with --commit the report goes into the clone")


class ReportsFolderTest(unittest.TestCase):
    def test_the_reports_go_next_to_the_folder_of_the_tasks(self):
        with tempfile.TemporaryDirectory() as temp:
            clone = Path(temp)
            self.assertEqual(Path("docs") / "results", run_report.reports_folder(clone))
            # A clone made before the documents of the plan moved keeps
            # its reports in the old folder too.
            (clone / "docs" / "work" / "tasks").mkdir(parents=True)
            self.assertEqual(Path("docs") / "work" / "run-reports", run_report.reports_folder(clone))


class FormatTest(unittest.TestCase):
    def test_lengths_hours_and_amounts(self):
        self.assertEqual(("—", "12 min", "2 h 07 min"),
                         (run_report.length(None), run_report.length(datetime.timedelta(minutes=12)),
                          run_report.length(datetime.timedelta(minutes=127))))
        self.assertEqual(("0:00", "<0:01", "1:05"), (run_report.hours(0), run_report.hours(20), run_report.hours(3900)))
        self.assertEqual(("0", "<1 k", "523 k", "6.6 M"),
                         (run_report.amount(0), run_report.amount(400), run_report.amount(523_400),
                          run_report.amount(6_640_000)))

    def test_the_union_of_intervals(self):
        a, b, c, d = (utc(clock) for clock in ("10:00:00", "10:10:00", "10:05:00", "10:20:00"))
        self.assertEqual(datetime.timedelta(minutes=20), run_report.union_length([(a, b), (c, d)]))


if __name__ == "__main__":
    unittest.main()
