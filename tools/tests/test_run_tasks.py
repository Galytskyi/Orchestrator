"""Tests of the script that runs each phase in a new session of the
orchestrator, `tools/orchestrator/run_tasks.py`.

The coding assistant is never started: a stand-in, a short Python script,
takes its place. For each session it is told what to do: move the statuses
on the status server of the test, as the orchestrator would through the
status script, write or remove the marker of the run, and end with the
message "result" that the real one writes, or with an error. It notes its
arguments and its environment, so that a test sees what a session got.

Each test makes its own folders in the temporary folder of the system: a
bare status server, the planning folder and the development folder next to
each other, and the temporary folder of the run.

Run from the repository root, without the bytecode cache:

    PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tools/orchestrator/tests -p test_run_tasks.py -v
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "run_tasks.py"
STATUS_SCRIPT = Path(__file__).resolve().parents[1] / "status.py"
RUN = "run1"
STATUS_FILE = "docs/results/status.json"
# Where each task of TASKS_MD is, as the agent task-finder answers.
INDEX = [
    {"marker": "1.1", "start": 3, "end": 5},
    {"marker": "\u041a1", "start": 7, "end": 9},
    {"marker": "2.1", "start": 11, "end": 13},
    {"marker": "\u041a2", "start": 15, "end": 17},
]

# Two phases with a checkpoint each; the letter K of a checkpoint is
# Cyrillic, as in the planning documents.
TASKS_MD = textwrap.dedent(
    """\
    # Tasks

    ### Task 1.1. One

    *Phase 1 \u00b7 Jira PRJ-1: One \u00b7 depends on: none \u00b7 next: \u041a1*

    ### Checkpoint \u041a1

    *Phase 1 \u00b7 Jira PRJ-2: Checkpoint K1 \u00b7 depends on: 1.1 \u00b7 next: 2.1*

    ### Task 2.1. Two

    *Phase 2 \u00b7 Jira PRJ-3: Two \u00b7 depends on: \u041a1 \u00b7 next: \u041a2*

    ### Checkpoint \u041a2

    *Phase 2 \u00b7 Jira PRJ-4: Checkpoint K2 \u00b7 depends on: 2.1*
    """
)

# The stand-in of the coding assistant. The plan of the test, a JSON file
# named by FAKE_PLAN, holds one entry for each session, in order:
#   "statuses"  {task: status} to set on the status server
#   "marker"    "write" or "remove": the marker of the run in its folder
#   "result"    the answer of the session; its last line is the outcome
#   "is_error"  true for a session that broke; "exit" its exit code
#   "index"     the answer of the agent task-finder: the session saves it
#               and gives it to status.py index, as the reading session does
# A session for which the plan has no entry fails, so a test sees it.
FAKE_CLAUDE = textwrap.dedent(
    """\
    import json, os, subprocess, sys, tempfile
    from pathlib import Path

    plan_path = Path(os.environ["FAKE_PLAN"])
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    calls = plan_path.with_suffix(".calls.jsonl")
    number = len(calls.read_text(encoding="utf-8").splitlines()) if calls.is_file() else 0
    with open(calls, "a", encoding="utf-8") as record:
        record.write(json.dumps({
            "argv": sys.argv[1:],
            "cwd": os.getcwd(),
            "phase": os.environ.get("TASKS_SESSION_PHASE"),
            "ceiling": os.environ.get("CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"),
            "enable_tasks": os.environ.get("CLAUDE_CODE_ENABLE_TASKS"),
        }) + "\\n")
    print(json.dumps({"type": "system", "subtype": "init", "session_id": f"session-{number + 1}"}), flush=True)
    if number >= len(plan["sessions"]):
        sys.exit(9)
    step = plan["sessions"][number]

    if step.get("statuses"):
        work = Path(tempfile.mkdtemp(prefix="fake-claude-", dir=plan_path.parent))
        subprocess.run(["git", "clone", "--quiet", "-b", plan["run"], plan["server"], str(work)], check=True)
        path = work / "docs" / "results" / "status.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        for task in (data["tasks"].values() if isinstance(data["tasks"], dict) else data["tasks"]):
            task["status"] = step["statuses"].get(task["id"], task["status"])
        path.write_text(json.dumps(data, indent=2) + "\\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(work), "commit", "--quiet", "-am", "Statuses of the session"], check=True)
        subprocess.run(["git", "-C", str(work), "push", "--quiet", "origin", plan["run"]], check=True)

    if step.get("index"):
        work = Path(tempfile.mkdtemp(prefix="fake-claude-", dir=plan_path.parent))
        subprocess.run(["git", "clone", "--quiet", "-b", plan["run"], plan["server"], str(work)], check=True)
        answer = work.parent / (work.name + ".json")
        answer.write_text(json.dumps(step["index"]), encoding="utf-8")
        subprocess.run([sys.executable, plan["status_script"], "--repo", str(work), "index", "--from", str(answer),
                        "--commit"], check=True, capture_output=True)

    marker = Path("out") / "run" / "active.json"
    if step.get("marker") == "write":
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"run": plan["run"]}), encoding="utf-8")
    elif step.get("marker") == "remove" and marker.is_file():
        marker.unlink()

    print(json.dumps({
        "type": "result", "subtype": "success", "session_id": f"session-{number + 1}",
        "total_cost_usd": 1.25, "is_error": bool(step.get("is_error")), "result": step.get("result", ""),
    }), flush=True)
    sys.exit(step.get("exit", 0))
    """
)


def git(folder, *arguments):
    result = subprocess.run(["git", "-C", str(folder), *arguments], capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(arguments)}: {result.stderr}")
    return result.stdout


def remove_tree(path):
    """Remove a test folder. Git makes its object files read-only, which
    Windows refuses to delete, so the flag is cleared first."""

    def clear_and_retry(function, failed_path, _error):
        os.chmod(failed_path, stat.S_IWRITE)
        function(failed_path)

    shutil.rmtree(path, onexc=clear_and_retry)


def environment_of_tests(extra=None):
    """The environment of the script: no switch of the user's run, an
    author for the commits, no bytecode cache, and a variable of a running
    session that must not reach a new one."""
    environment = {name: value for name, value in os.environ.items() if not name.startswith("TASKS_")}
    environment.update({
        "PYTHONDONTWRITEBYTECODE": "1",
        "GIT_AUTHOR_NAME": "Run Test", "GIT_AUTHOR_EMAIL": "run-test@example.invalid",
        "GIT_COMMITTER_NAME": "Run Test", "GIT_COMMITTER_EMAIL": "run-test@example.invalid",
        "CLAUDE_CODE_ENABLE_TASKS": "0",
    })
    environment.update(extra or {})
    return environment


class RunPhasesTest(unittest.TestCase):
    """A status server with the two phases, the planning folder, the
    development folder on the run branch, and the stand-in of the assistant."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="orch-run-phases-"))
        self.addCleanup(remove_tree, self.root)
        self.server = self.root / "server.git"
        self.temp = self.root / "temp"
        self.dev = self.root / "dev"
        self.plan_file = self.root / "plan.json"
        self.fake = self.root / "fake_claude.py"
        self.fake.write_text(FAKE_CLAUDE, encoding="utf-8")
        environment = environment_of_tests()
        git(self.root, "init", "--quiet", "--bare", f"--initial-branch={RUN}", str(self.server))

        seed = self.root / "seed"
        git(self.root, "init", "--quiet", f"--initial-branch={RUN}", str(seed))
        git(seed, "config", "core.autocrlf", "false")
        tasks = seed / "docs" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "tasks.md").write_text(TASKS_MD, encoding="utf-8")
        subprocess.run([sys.executable, str(STATUS_SCRIPT), "--repo", str(seed), "init", "--phase", "1", "2"],
                       check=True, capture_output=True, env=environment)
        answer = self.root / "index.json"
        answer.write_text(json.dumps(INDEX), encoding="utf-8")
        subprocess.run([sys.executable, str(STATUS_SCRIPT), "--repo", str(seed), "index", "--from", str(answer)],
                       check=True, capture_output=True, env=environment)
        self.commit_and_push(seed, "Start", environment)
        git(self.root, "clone", "--quiet", str(self.server), str(self.root / "plan"))

        git(self.root, "init", "--quiet", f"--initial-branch={RUN}", str(self.dev))
        settings = self.dev / ".claude" / "settings.local.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"env": {"TASKS_TEMP_DIR": self.temp.as_posix()}}), encoding="utf-8")
        (self.dev / "orchestrator.json").write_text(json.dumps({"plan": "../plan"}), encoding="utf-8")

    def commit_and_push(self, repo, message, environment):
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True, env=environment)
        subprocess.run(["git", "-C", str(repo), "commit", "--quiet", "-m", message], check=True, env=environment)
        git(repo, "remote", "add", "origin", str(self.server))
        git(repo, "push", "--quiet", "origin", RUN)

    def set_on_server(self, statuses):
        """Move tasks on the server before the run, as an earlier run did."""
        helper = self.root / "helper"
        git(self.root, "clone", "--quiet", str(self.server), str(helper))
        git(helper, "config", "core.autocrlf", "false")
        path = helper / STATUS_FILE
        data = json.loads(path.read_text(encoding="utf-8"))
        for task in (data["tasks"].values() if isinstance(data["tasks"], dict) else data["tasks"]):
            task["status"] = statuses.get(task["id"], task["status"])
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(helper), "commit", "--quiet", "-am", "Earlier run"], check=True,
                       env=environment_of_tests())
        git(helper, "push", "--quiet", "origin", RUN)

    def write_marker(self):
        marker = self.dev / "out" / "run" / "active.json"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"run": RUN}), encoding="utf-8")

    def run_script(self, *sessions):
        """Run the script with the stand-in; each argument is the plan of
        one session. Returns (exit code, output)."""
        plan = {"run": RUN, "server": self.server.as_posix(), "status_script": str(STATUS_SCRIPT),
                "sessions": list(sessions)}
        self.plan_file.write_text(json.dumps(plan), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--folder", str(self.dev), "--claude", str(self.fake)],
            capture_output=True, text=True, encoding="utf-8",
            env=environment_of_tests({"FAKE_PLAN": str(self.plan_file)}), timeout=600,
        )
        return result.returncode, result.stdout + result.stderr

    def calls(self):
        path = self.plan_file.with_suffix(".calls.jsonl")
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def sessions(self):
        path = self.dev / "out" / "runs" / RUN / "sessions.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def change_the_tasks(self):
        """Change the text of task 2.1 on the server, as a person does
        between two starts: the files of the tasks must be read again."""
        helper = self.root / "editor"
        git(self.root, "clone", "--quiet", str(self.server), str(helper))
        git(helper, "config", "core.autocrlf", "false")
        path = helper / "docs" / "tasks" / "tasks.md"
        text = path.read_text(encoding="utf-8").replace("### Task 2.1. Two\n", "### Task 2.1. Two, changed\n")
        path.write_text(text, encoding="utf-8")
        subprocess.run(["git", "-C", str(helper), "commit", "--quiet", "-am", "A task changed"], check=True,
                       env=environment_of_tests())
        git(helper, "push", "--quiet", "origin", RUN)

    def test_changed_tasks_are_read_by_a_session_before_the_phases(self):
        self.change_the_tasks()
        code, output = self.run_script(
            {"index": INDEX, "result": "Tasks: read"},
            {"marker": "write", "statuses": {"1.1": "done", "K1": "done"}, "result": "Phase 1: closed"},
            {"statuses": {"2.1": "done", "K2": "done"}, "marker": "remove", "result": "Phase 2: closed"},
        )
        self.assertEqual(0, code, output)
        calls = self.calls()
        self.assertEqual(["read-tasks", "1", "2"], [call["phase"] for call in calls])
        prompt = calls[0]["argv"][calls[0]["argv"].index("-p") + 1]
        self.assertIn("orchestrator:task-finder", prompt)
        self.assertIn("index --from", prompt)
        self.assertNotIn("/run-tasks", prompt)

    def test_tasks_that_cannot_be_read_start_no_phase(self):
        self.change_the_tasks()
        code, output = self.run_script({"result": "Tasks: not read: two tasks have the marker 1.1"})
        self.assertEqual(1, code, output)
        self.assertIn("the tasks were not read: Tasks: not read: two tasks have the marker 1.1", output)
        self.assertEqual(["read-tasks"], [call["phase"] for call in self.calls()])

    def test_unchanged_tasks_need_no_reading_session(self):
        code, output = self.run_script(
            {"marker": "write", "statuses": {"1.1": "done", "K1": "done"}, "result": "Phase 1: closed"},
            {"statuses": {"2.1": "done", "K2": "done"}, "marker": "remove", "result": "Phase 2: closed"},
        )
        self.assertEqual(0, code, output)
        self.assertNotIn("read-tasks", [call["phase"] for call in self.calls()])

    def test_two_phases_take_two_sessions_and_the_run_ends(self):
        code, output = self.run_script(
            {"marker": "write", "statuses": {"1.1": "done", "K1": "done"}, "result": "Phase 1 done.\nPhase 1: closed"},
            {"statuses": {"2.1": "done", "K2": "done"}, "marker": "remove", "result": "Phase 2: closed"},
        )
        self.assertEqual(0, code, output)
        calls = self.calls()
        self.assertEqual(["1", "2"], [call["phase"] for call in calls])
        for call in calls:
            self.assertEqual(["-p", "/run-tasks", "--plugin-dir", str(SCRIPT.parents[1]),
                              "--add-dir", str((self.root / "plan").resolve()),
                              "--permission-mode", "bypassPermissions",
                              "--output-format", "stream-json", "--verbose"], call["argv"])
            self.assertEqual("7200000", call["ceiling"])
            self.assertIsNone(call["enable_tasks"], "a variable of the running session does not reach a new one")
            self.assertEqual(self.dev.resolve(), Path(call["cwd"]).resolve())
        sessions = self.sessions()
        self.assertEqual([("1", 1), ("2", 1)], [(entry["phase"], entry["number"]) for entry in sessions])
        self.assertEqual(["session-1", "session-2"], [entry["session_id"] for entry in sessions])
        self.assertEqual(["Phase 1: closed", "Phase 2: closed"], [entry["last_line"] for entry in sessions])
        self.assertEqual([1.25, 1.25], [entry["total_cost_usd"] for entry in sessions])
        self.assertEqual([0, 0], [entry["exit_code"] for entry in sessions])
        self.assertTrue((self.dev / "out" / "runs" / RUN / "session-1-1.jsonl").is_file())
        self.assertIn("| 1 | 1 |", output)
        self.assertIn("| 1.25 |", output)
        self.assertIn("every phase is finished", output)

    def test_a_session_that_moves_nothing_ends_the_run(self):
        code, output = self.run_script(
            {"marker": "write", "statuses": {"1.1": "in_progress"}, "result": "Phase 1: not closed: stopped early"},
            {"result": "Phase 1: not closed: stopped early"},
        )
        self.assertEqual(1, code, output)
        self.assertEqual(["1", "1"], [call["phase"] for call in self.calls()])
        self.assertEqual([1, 2], [entry["number"] for entry in self.sessions()])
        self.assertIn("phase 1: the session ended and nothing moved", output)
        self.assertIn("the marker", output, "the marker of the run stays and is named")

    def test_a_failed_session_is_tried_once_more(self):
        code, output = self.run_script(
            {"is_error": True, "exit": 1, "result": "API error"},
            {"marker": "write", "statuses": {"1.1": "done", "K1": "done"}, "result": "Phase 1: closed"},
            {"statuses": {"2.1": "done", "K2": "done"}, "marker": "remove", "result": "Phase 2: closed"},
        )
        self.assertEqual(0, code, output)
        self.assertEqual(["1", "1", "2"], [call["phase"] for call in self.calls()])
        self.assertEqual([1, 0, 0], [entry["exit_code"] for entry in self.sessions()])

    def test_two_failed_sessions_in_a_row_end_the_run(self):
        code, output = self.run_script({"is_error": True, "exit": 1}, {"exit": 1})
        self.assertEqual(1, code, output)
        self.assertEqual(2, len(self.calls()))
        self.assertIn("phase 1: 2 sessions in a row failed", output)

    def test_a_phase_that_cannot_go_on_ends_the_run_after_its_session(self):
        code, output = self.run_script(
            {"marker": "write", "statuses": {"1.1": "blocked"}, "result": "Phase 1: not closed: 1.1 is blocked"},
        )
        self.assertEqual(1, code, output)
        self.assertEqual(1, len(self.calls()))
        self.assertIn("phase 1 cannot go on", output)
        self.assertIn("| 1 | 1 |", output)
        self.assertIn("Phase 1: not closed: 1.1 is blocked", output)

    def test_a_second_start_numbers_its_sessions_on(self):
        self.run_script({"marker": "write", "statuses": {"1.1": "in_progress"}, "exit": 1, "is_error": True},
                        {"exit": 1})
        # The stand-in counts its calls over both starts: the second start
        # begins with the third session of the plan.
        code, output = self.run_script(
            {}, {},
            {"statuses": {"1.1": "done", "K1": "done"}, "result": "Phase 1: closed"},
            {"statuses": {"2.1": "done", "K2": "done"}, "marker": "remove", "result": "Phase 2: closed"},
        )
        self.assertEqual(0, code, output)
        self.assertEqual([1, 2, 3, 1], [entry["number"] for entry in self.sessions()])

    def test_a_finished_run_with_its_marker_left_gets_one_session_to_end(self):
        self.set_on_server({"1.1": "done", "K1": "done", "2.1": "done", "K2": "done"})
        self.write_marker()
        code, output = self.run_script({"marker": "remove", "result": "Phase 2: closed"})
        self.assertEqual(0, code, output)
        self.assertEqual(["2"], [call["phase"] for call in self.calls()])

    def test_a_finished_run_without_its_marker_starts_no_session(self):
        self.set_on_server({"1.1": "done", "K1": "done", "2.1": "done", "K2": "done"})
        code, output = self.run_script()
        self.assertEqual(0, code, output)
        self.assertEqual([], self.calls())

    def test_without_a_temporary_folder_named_it_is_tmp_in_the_folder_and_git_ignores_it(self):
        (self.dev / ".claude" / "settings.local.json").write_text("{}", encoding="utf-8")
        code, output = self.run_script(
            {"marker": "write", "statuses": {"1.1": "done", "K1": "done"}, "result": "Phase 1: closed"},
            {"statuses": {"2.1": "done", "K2": "done"}, "marker": "remove", "result": "Phase 2: closed"},
        )
        self.assertEqual(0, code, output)
        self.assertTrue((self.dev / "tmp" / "status" / RUN).is_dir(), output)
        self.assertIn("/tmp", (self.dev / ".git" / "info" / "exclude").read_text(encoding="utf-8").split())

    def test_the_temporary_folder_may_come_from_the_settings_of_the_product(self):
        (self.dev / ".claude" / "settings.local.json").write_text("{}", encoding="utf-8")
        (self.dev / "orchestrator.json").write_text(
            json.dumps({"plan": "../plan", "temp": self.temp.as_posix()}), encoding="utf-8")
        code, output = self.run_script(
            {"marker": "write", "statuses": {"1.1": "done", "K1": "done"}, "result": "Phase 1: closed"},
            {"statuses": {"2.1": "done", "K2": "done"}, "marker": "remove", "result": "Phase 2: closed"},
        )
        self.assertEqual(0, code, output)
        self.assertTrue((self.temp / "status" / RUN).is_dir())

    def test_without_a_plan_in_the_settings_of_the_product_nothing_starts(self):
        (self.dev / "orchestrator.json").unlink()
        code, output = self.run_script({"result": "Phase 1: closed"})
        self.assertEqual(2, code, output)
        self.assertIn("orchestrator.json", output)
        self.assertEqual([], self.calls())

    def test_the_status_server_may_be_named_in_the_settings_of_the_product(self):
        git(self.root / "plan", "remote", "remove", "origin")
        (self.dev / "orchestrator.json").write_text(
            json.dumps({"plan": "../plan", "status_server": self.server.as_posix()}), encoding="utf-8")
        code, output = self.run_script(
            {"marker": "write", "statuses": {"1.1": "done", "K1": "done"}, "result": "Phase 1: closed"},
            {"statuses": {"2.1": "done", "K2": "done"}, "marker": "remove", "result": "Phase 2: closed"},
        )
        self.assertEqual(0, code, output)


if __name__ == "__main__":
    unittest.main()
