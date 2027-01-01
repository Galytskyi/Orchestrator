"""Tests of the hooks of a run, `hooks/run_guard.py` of the orchestrator.

Each test makes a project folder of its own in a temporary folder, with or
without the marker of a run and a clone holding a status file, and calls
the script the way the coding assistant does: the call as JSON on standard
input, the project folder in CLAUDE_PROJECT_DIR.

Run from the root of the repository:

    python -m unittest discover -s hooks/tests
"""

import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "run_guard.py"
sys.path.insert(0, str(SCRIPT.parent))

import run_guard  # noqa: E402


LIVE_LEASE = "2999-01-01T00:00:00Z"
LEASE_RUN_OUT = "2000-01-01T00:00:00Z"


def task(task_id, status, deps=(), lease=None):
    return {"id": task_id, "phase": "1", "status": status, "deps": list(deps), "lease_until": lease}


class Project:
    """A project folder for one test: the marker, the status file, the transcript."""

    def __init__(self, root):
        self.root = Path(root)
        self.clone = self.root / "clone"
        self.transcript = self.root / "transcript.jsonl"
        self.transcript.write_text('{"text": "plain session"}\n', encoding="utf-8")

    def start_run(self, tasks):
        marker = self.root / "out" / "run" / "active.json"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"run": "test", "status_repo": str(self.clone)}), encoding="utf-8")
        self.write_status(tasks)

    def write_status(self, tasks, mode=None):
        status = self.clone / "docs" / "results" / "status.json"
        status.parent.mkdir(parents=True, exist_ok=True)
        data = {"version": 2, "tasks": tasks}
        if mode:
            data["modes"] = {"1": mode}
        status.write_text(json.dumps(data), encoding="utf-8")

    def use_skill(self):
        self.transcript.write_text('{"text": "Skill run-tasks loaded"}\n', encoding="utf-8")

    def call(self, hook, payload, session_phase=None):
        """Call the hook as the coding assistant does. `session_phase` sets
        TASKS_SESSION_PHASE, a session of one phase; without it the variable
        is not set, whatever the environment of the tests holds."""
        environment = dict(os.environ, CLAUDE_PROJECT_DIR=str(self.root))
        environment.pop("TASKS_SESSION_PHASE", None)
        if session_phase:
            environment["TASKS_SESSION_PHASE"] = session_phase
        payload = dict(payload, transcript_path=str(self.transcript))
        return subprocess.run(
            [sys.executable, str(SCRIPT), hook],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=environment,
            check=False,
        )


class RunGuardTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.project = Project(self.folder.name)

    def tearDown(self):
        self.folder.cleanup()

    def edit(self, path):
        return self.project.call("pre-tool", {"tool_name": "Edit", "tool_input": {"file_path": path}})

    def bash(self, command):
        return self.project.call("pre-tool", {"tool_name": "Bash", "tool_input": {"command": command}})

    def stop(self):
        result = self.project.call("stop", {"hook_event_name": "Stop"})
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else None

    # pre-tool, outside a run

    def test_status_file_is_never_edited_by_hand(self):
        result = self.edit("E:/tmp/status/run/docs/tasks/status.json")
        self.assertEqual(result.returncode, 2)
        self.assertIn("status.py", result.stderr)

    def test_status_file_is_never_written_by_a_shell_command(self):
        self.assertEqual(self.bash("echo {} > docs/tasks/status.json").returncode, 2)
        self.assertEqual(self.bash("sed -i 's/todo/done/' status.json").returncode, 2)

    def test_status_file_may_be_read_and_status_script_may_run(self):
        self.assertEqual(self.bash("cat clone/docs/tasks/status.json").returncode, 0)
        self.assertEqual(self.bash("python tools/orchestrator/status.py --repo c done 1.2 --tester-log x").returncode, 0)

    def test_task_documents_may_be_edited_outside_a_run(self):
        self.assertEqual(self.edit("../product-plan/docs/tasks/tasks.md").returncode, 0)
        self.assertEqual(self.edit("../product-plan/docs/tasks/phase-1.md").returncode, 0)

    def test_other_files_pass(self):
        self.assertEqual(self.edit("src/main.cpp").returncode, 0)
        self.assertEqual(self.bash("git status").returncode, 0)

    # pre-tool, during a run

    def test_task_documents_are_not_edited_during_a_run(self):
        self.project.start_run([task("1.1", "todo")])
        self.assertEqual(self.edit("../product-plan/docs/tasks/tasks.md").returncode, 2)
        self.assertEqual(self.edit("../product-plan/docs/tasks/phase-orchestrator.md").returncode, 2)
        self.assertEqual(self.bash("sed -i 's/не начата/готова/' ../product-plan/docs/tasks/tasks.md").returncode, 2)

    def test_logs_named_after_a_phase_are_written_during_a_run(self):
        self.project.start_run([task("1.1", "todo")])
        self.assertEqual(self.edit("out/runs/main/phase-1-1-tester.md").returncode, 0)
        self.assertEqual(self.edit("out/runs/main/check-phase-1-1-tester.md").returncode, 0)
        self.assertEqual(self.edit("out/runs/main/phase-2-cards.md").returncode, 0)
        self.assertEqual(self.bash("rm -f out/runs/main/phase-1-1-tester.md").returncode, 0)

    def test_a_check_in_the_background_with_an_old_log_removed_passes(self):
        # The skill removes the old exit file, then runs the check of the
        # build in the background with its output to the logs of the run.
        self.project.start_run([task("1.1", "todo")])
        command = (
            "rm -f out/runs/main/1.1-1-merge.code; (python tools/orchestrator/check_build.py --plan c "
            "--log out/runs/main/1.1-1-merge.log run --phase 1 --folder d; echo $? > out/runs/main/1.1-1-merge.code) "
            "> out/runs/main/1.1-1-merge.out 2>&1 &"
        )
        self.assertEqual(self.bash(command).returncode, 0)

    def test_the_check_of_a_developer_with_the_file_of_checked_trees_passes(self):
        # A developer ends its task with the same script in its own folder; the
        # script adds to the file of checked trees in the logs of the run.
        self.project.start_run([task("1.1", "in_progress")])
        command = (
            "rm -f out/1.1-1-check.exit; (python tools/orchestrator/check_build.py --plan E:/temp/status/main "
            "--log out/1.1-1-check-output.log run --phase 1 --folder E:/temp/wt/main/1 "
            "--checked D:/dev/out/runs/main/checked-trees.txt --base main; echo $? > out/1.1-1-check.exit) "
            "> out/1.1-1-check.log 2>&1"
        )
        self.assertEqual(self.bash(command).returncode, 0)

    def test_files_of_the_run_are_not_changed_during_a_run(self):
        self.project.start_run([task("1.1", "todo")])
        self.assertEqual(self.bash("rm -f tools/orchestrator/status.py").returncode, 2)
        self.assertEqual(self.bash("git checkout -- .claude/hooks/run_guard.py").returncode, 2)
        self.assertEqual(self.bash("cp other.md .claude/skills/run-tasks/SKILL.md").returncode, 2)
        self.assertEqual(self.bash("sed -i 's/a/b/' .claude/agents/developer.md").returncode, 2)

    def test_the_developer_under_its_old_name_is_a_file_of_the_run_too(self):
        self.project.start_run([task("1.1", "todo")])
        self.assertEqual(self.bash("sed -i 's/a/b/' .claude/agents/worker.md").returncode, 2)

    def test_commands_that_only_name_a_file_pass(self):
        self.project.start_run([task("1.1", "todo")])
        self.assertEqual(self.bash("grep -n 'Задача 1.1' ../product-plan/docs/tasks/tasks.md 2>&1 | head").returncode, 0)
        self.assertEqual(self.bash("git commit -m 'Say why status.json and tasks.md matter'").returncode, 0)
        self.assertEqual(self.bash("python -c \"import json; print(json.load(open('status.json')))\"").returncode, 0)

    def test_writing_through_tee_or_python_is_refused(self):
        self.assertEqual(self.bash("echo {} | tee docs/tasks/status.json").returncode, 2)
        self.assertEqual(self.bash("python -c \"open('status.json', 'w').write('{}')\"").returncode, 2)

    def test_task_documents_may_be_read_during_a_run(self):
        self.project.start_run([task("1.1", "todo")])
        self.assertEqual(self.bash("grep -n 'Задача 1.1' ../product-plan/docs/tasks/tasks.md").returncode, 0)

    def test_problems_file_is_written_only_by_the_status_script_during_a_run(self):
        self.assertEqual(self.edit("../product-plan/docs/tasks/problems.md").returncode, 0)
        self.project.start_run([task("1.1", "todo")])
        self.assertEqual(self.edit("../product-plan/docs/tasks/problems.md").returncode, 2)
        self.assertEqual(self.bash("echo '- x' >> E:/tmp/status/run/docs/tasks/problems.md").returncode, 2)
        self.assertEqual(self.bash("cat E:/tmp/status/run/docs/tasks/problems.md").returncode, 0)
        self.assertEqual(self.bash("python tools/orchestrator/status.py --repo c problem 1.1 --text slow").returncode, 0)

    def test_problems_file_may_be_read_during_a_run_in_any_command(self):
        self.project.start_run([task("1.1", "todo")])
        problems = "E:/tmp/status/run/docs/tasks/problems.md"
        commands = [
            f"grep -n 1.1 {problems}",
            f"grep -n 1.1 {problems}; rm -f out/tmp.txt",
            f"cat {problems} > E:/tmp/copy.md",
            f"cp {problems} E:/tmp/copy.md",
            "git -C E:/tmp/status/run show HEAD:docs/tasks/problems.md && mv a.txt b.txt",
            f"python -c \"import sys; sys.stdout.write(open('{problems}').read())\"",
        ]
        for command in commands:
            self.assertEqual(self.bash(command).returncode, 0, command)

    def test_problems_file_is_not_written_by_a_shell_command_during_a_run(self):
        problems = "E:/tmp/status/run/docs/tasks/problems.md"
        commands = [
            f"echo x | tee -a {problems}",
            f"sed -i 's/a/b/' {problems}",
            f"cp E:/tmp/copy.md {problems}",
            "cp E:/tmp/problems.md docs/tasks/",
            f"cat a.txt; mv {problems} E:/tmp/old.md",
            f"rm -f {problems}",
            "git -C E:/tmp/status/run checkout -- docs/tasks/problems.md",
            f"python -c \"open('{problems}', 'a').write('x')\"",
            f"python -c \"from pathlib import Path; Path('{problems}').write_text('x')\"",
        ]
        for command in commands:
            self.assertEqual(self.bash(command).returncode, 0, f"outside a run: {command}")
        self.project.start_run([task("1.1", "todo")])
        for command in commands:
            self.assertEqual(self.bash(command).returncode, 2, f"during a run: {command}")

    def test_files_of_the_run_are_not_changed_during_a_run_in_any_folder(self):
        paths = [
            ".claude/skills/run-tasks/SKILL.md",
            "E:/tmp/wt/run/1/.claude/skills/run-tasks/SKILL.md",
            "E:\\tmp\\wt\\run\\2\\.claude\\agents\\developer.md",
            ".claude/hooks/run_guard.py",
            ".claude/settings.json",
            ".claude/settings.local.json",
            "E:/tmp/wt/run/1/.claude/settings.local.json",
            "E:/tmp/wt/run/1/tools/orchestrator/status.py",
        ]
        for path in paths:
            self.assertEqual(self.edit(path).returncode, 0, f"outside a run: {path}")
        self.project.start_run([task("1.1", "todo")])
        for path in paths:
            result = self.edit(path)
            self.assertEqual(result.returncode, 2, f"during a run: {path}")
            self.assertIn("status.py problem", result.stderr)
        self.assertEqual(self.bash("sed -i 's/a/b/' E:/tmp/wt/run/1/.claude/agents/developer.md").returncode, 2)
        self.assertEqual(self.bash("echo x > tools/orchestrator/status.py").returncode, 2)
        self.assertEqual(self.bash("git -C E:/tmp/wt/run/1 checkout -- .claude/hooks").returncode, 2)
        self.assertEqual(self.bash("sed -i 's/off/on/' .claude/settings.local.json").returncode, 2)
        self.assertEqual(self.bash("cat .claude/settings.local.json").returncode, 0)

    def test_the_orchestrator_and_the_settings_of_the_product_are_files_of_the_run(self):
        plugin = SCRIPT.parents[1]
        paths = [
            str(plugin / "skills" / "run-tasks" / "SKILL.md"),
            (plugin / "agents" / "tester.md").as_posix(),
            str(plugin / "tools" / "status.py"),
            "orchestrator.json",
            "E:/tmp/wt/run/1/orchestrator.json",
            "E:/tmp/wt/run/1/.claude/orchestrator/tester.md",
        ]
        for path in paths:
            self.assertEqual(self.edit(path).returncode, 0, f"outside a run: {path}")
        self.project.start_run([task("1.1", "todo")])
        for path in paths:
            self.assertEqual(self.edit(path).returncode, 2, f"during a run: {path}")
        bash_path = "/" + plugin.as_posix()[0].lower() + plugin.as_posix()[2:]
        self.assertEqual(self.bash(f"echo x > {bash_path}/tools/product.py").returncode, 2)
        self.assertEqual(self.bash("sed -i 's/a/b/' .claude/orchestrator/developer.md").returncode, 2)
        self.assertEqual(self.bash(f"python {plugin.as_posix()}/tools/status.py --repo c ready").returncode, 0)
        self.assertEqual(self.bash(f"cat {plugin.as_posix()}/agents/tester.md").returncode, 0)

    def test_the_notes_that_orchestrator_json_names_are_files_of_the_run(self):
        (self.project.root / "orchestrator.json").write_text(
            json.dumps({"notes": {"developer": "docs/notes/developer.md", "tester": "notes\\tester.md"}}),
            encoding="utf-8")
        paths = ["docs/notes/developer.md", str(self.project.root / "docs" / "notes" / "developer.md"),
                 "E:/tmp/wt/run/1/docs/notes/developer.md", "E:\\tmp\\wt\\run\\1\\notes\\tester.md"]
        for path in paths:
            self.assertEqual(self.edit(path).returncode, 0, f"outside a run: {path}")
        self.project.start_run([task("1.1", "todo")])
        for path in paths:
            self.assertEqual(self.edit(path).returncode, 2, f"during a run: {path}")
        self.assertEqual(self.edit("docs/notes/other.md").returncode, 0)
        self.assertEqual(self.bash("echo x >> docs/notes/developer.md").returncode, 2)
        self.assertEqual(self.bash("cat docs/notes/developer.md").returncode, 0)

    def test_the_checker_of_the_cards_is_a_file_of_the_run(self):
        path = "E:/tmp/wt/run/1/.claude/agents/card-checker.md"
        self.assertEqual(self.edit(path).returncode, 0)
        self.assertEqual(self.bash("sed -i 's/a/b/' .claude/agents/card-checker.md").returncode, 0)
        self.project.start_run([task("1.1", "todo")])
        result = self.edit(path)
        self.assertEqual(result.returncode, 2)
        self.assertIn("card-checker", result.stderr)
        self.assertEqual(self.bash("sed -i 's/a/b/' .claude/agents/card-checker.md").returncode, 2)
        self.assertEqual(self.bash("cat .claude/agents/card-checker.md").returncode, 0)

    def test_other_files_of_the_assistant_pass_during_a_run(self):
        self.project.start_run([task("1.1", "todo")])
        self.assertEqual(self.edit("E:/tmp/wt/run/1/.claude/skills/build/SKILL.md").returncode, 0)
        self.assertEqual(self.edit("E:/tmp/wt/run/1/tools/check.sh").returncode, 0)
        self.assertEqual(self.bash("cat .claude/agents/developer.md").returncode, 0)

    def test_a_new_agent_of_a_task_passes_and_the_agents_of_the_run_stay(self):
        self.project.start_run([task("2.2", "todo")])
        self.assertEqual(self.edit("E:/tmp/wt/run/1/.claude/agents/domain-expert.md").returncode, 0)
        self.assertEqual(self.bash("sed -i 's/a/b/' .claude/agents/domain-expert.md").returncode, 0)
        self.assertEqual(self.edit("E:/tmp/wt/run/1/.claude/agents/tester.md").returncode, 2)
        self.assertEqual(self.bash("sed -i 's/a/b/' .claude/agents/reviewer.md").returncode, 2)
        self.assertEqual(self.bash("rm -r .claude/agents").returncode, 2)
        self.assertEqual(self.bash("rm -r .claude/agents/ && ls").returncode, 2)
        self.assertEqual(self.bash("python -m pytest -p no:cacheprovider tools/orchestrator/tests").returncode, 0)

    # stop

    def test_stop_passes_outside_a_run(self):
        self.project.use_skill()
        self.assertIsNone(self.stop())

    def test_stop_passes_in_a_session_that_is_not_the_orchestrator(self):
        self.project.start_run([task("1.1", "todo")])
        self.assertIsNone(self.stop())

    def test_stop_is_refused_while_a_task_can_be_taken(self):
        self.project.start_run([task("1.1", "done"), task("1.2", "todo", ["1.1"])])
        self.project.use_skill()
        decision = self.stop()
        self.assertEqual(decision["decision"], "block")
        self.assertIn("1.2", decision["reason"])

    def test_stop_reads_the_status_file_of_a_clone_made_before_the_move(self):
        # A clone of a run started before the documents of the plan moved
        # has its status file in docs/work/tasks.
        self.project.start_run([task("1.1", "done"), task("1.2", "todo", ["1.1"])])
        old = self.project.clone / "docs" / "work" / "tasks"
        old.mkdir(parents=True)
        (self.project.clone / "docs" / "results" / "status.json").rename(old / "status.json")
        self.project.use_skill()
        decision = self.stop()
        self.assertEqual(decision["decision"], "block")
        self.assertIn("1.2", decision["reason"])

    def test_stop_is_refused_while_a_task_has_a_lease_that_ran_out(self):
        self.project.start_run([task("1.1", "in_progress", lease=LEASE_RUN_OUT), task("1.2", "todo", ["1.1"])])
        self.project.use_skill()
        decision = self.stop()
        self.assertEqual(decision["decision"], "block")
        self.assertIn("1.1", decision["reason"])

    def test_stop_passes_while_a_task_is_with_a_developer_in_the_background(self):
        self.project.start_run([task("1.1", "in_progress", lease=LIVE_LEASE), task("1.2", "todo", ["1.1"])])
        self.project.use_skill()
        self.assertIsNone(self.stop())

    def test_stop_passes_while_a_task_waits_for_the_tester(self):
        # Mode task: the tester of this one task is at work.
        self.project.start_run([])
        self.project.write_status([task("1.1", "test")], mode="task")
        self.project.use_skill()
        self.assertIsNone(self.stop())

    def test_stop_passes_when_every_task_left_is_with_agents_in_the_background(self):
        self.project.start_run([
            task("1.1", "in_progress", lease=LIVE_LEASE),
            task("1.2", "test"),
            task("1.3", "todo", ["1.1", "1.2"]),
        ])
        self.project.use_skill()
        self.assertIsNone(self.stop())

    def test_a_task_that_can_be_taken_holds_the_stop_while_others_are_in_the_background(self):
        self.project.start_run([task("1.1", "in_progress", lease=LIVE_LEASE), task("1.2", "todo")])
        self.project.use_skill()
        decision = self.stop()
        self.assertEqual(decision["decision"], "block")
        self.assertIn("can be taken: 1.2", decision["reason"])
        self.assertIn("do not start them again", decision["reason"])

    def test_stop_passes_when_every_task_left_is_blocked_or_waits(self):
        self.project.start_run([task("1.1", "blocked"), task("1.2", "todo", ["1.1"]), task("1.3", "done")])
        self.project.use_skill()
        self.assertIsNone(self.stop())

    def test_in_phase_mode_a_task_in_test_lets_the_next_one_start(self):
        self.project.start_run([])
        self.project.write_status([task("1.1", "test"), task("1.2", "todo", ["1.1"])], mode="phase")
        self.project.use_skill()
        decision = self.stop()
        self.assertEqual(decision["decision"], "block")
        self.assertIn("1.2", decision["reason"])

    def test_with_the_phase_branches_off_the_mode_phase_works_as_task(self):
        self.project.start_run([])
        self.project.write_status([task("1.1", "test"), task("1.2", "todo", ["1.1"])])
        self.project.use_skill()
        from unittest import mock
        with mock.patch.dict(os.environ, {"TASKS_TEST_EACH_TASK": "off", "TASKS_RUN_BY_PHASES": "on"}):
            self.assertIn("1.2", self.stop()["reason"], "phase mode: the next task can start")
        with mock.patch.dict(os.environ, {"TASKS_TEST_EACH_TASK": "off", "TASKS_RUN_BY_PHASES": "off"}):
            decision = self.stop()
        self.assertNotIn("can be taken: 1.2", (decision or {}).get("reason", ""), "off: 1.2 waits for the tester of 1.1")

    def test_without_the_switch_a_plan_without_phases_means_the_mode_task(self):
        self.project.start_run([])
        self.project.write_status([dict(task("A", "test"), phase="none"), dict(task("B", "todo", ["A"]), phase="none")])
        self.project.use_skill()
        from unittest import mock
        with mock.patch.dict(os.environ, {}):
            os.environ.pop("TASKS_TEST_EACH_TASK", None)
            os.environ.pop("TASKS_RUN_BY_PHASES", None)
            decision = self.stop()
        self.assertNotIn("can be taken: B", (decision or {}).get("reason", ""), "no phase: B waits for the tester of A")

    def test_without_the_switch_a_phase_means_the_mode_phase(self):
        self.project.start_run([])
        self.project.write_status([task("1.1", "test"), task("1.2", "todo", ["1.1"]), dict(task("2.1", "todo", ["1.2"]), phase="2")])
        self.project.use_skill()
        from unittest import mock
        with mock.patch.dict(os.environ, {}):
            os.environ.pop("TASKS_TEST_EACH_TASK", None)
            os.environ.pop("TASKS_RUN_BY_PHASES", None)
            self.assertIn("1.2", self.stop()["reason"], "two phases: mode phase, the next task can start")

    def test_in_phase_mode_a_checkpoint_waits_until_its_tasks_are_done(self):
        # The checkpoint cannot be taken, but the phase waits for its check,
        # which the orchestrator starts itself: the stop is refused for it.
        self.project.start_run([])
        self.project.write_status([task("1.1", "test"), task("K1", "todo", ["1.1"])], mode="phase")
        self.project.use_skill()
        decision = self.stop()
        self.assertNotIn("can be taken", decision["reason"])
        self.assertIn("all the tasks of phase 1 are handed in: start the check of phase 1", decision["reason"])

    def write_events(self, *events):
        path = self.project.root / "out" / "runs" / "test" / "events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")

    def test_in_phase_mode_a_phase_handed_in_holds_the_stop_until_its_check_runs(self):
        self.project.start_run([])
        self.project.write_status([task("1.1", "test"), task("1.2", "done"), task("K1", "todo", ["1.1", "1.2"])],
                                  mode="phase")
        self.project.use_skill()
        self.assertIn("start the check of phase 1", self.stop()["reason"])
        launched = {"event": "agent-launched", "agent": "t1", "type": "tester", "phase_check": True,
                    "tasks": ["1.1"], "phase": None, "session": None}
        self.write_events(launched)
        self.assertIsNone(self.stop(), "the tester of the phase is at work in the background")
        self.write_events(launched, {"event": "agent-stopped", "agent": "t1", "type": "tester"})
        self.assertIn("start the check of phase 1", self.stop()["reason"])

    def test_the_tester_of_the_plugin_counts_as_the_check_of_the_phase(self):
        # The events name the agent with the plugin in front, as in a real run.
        self.project.start_run([])
        self.project.write_status([task("1.1", "test"), task("1.2", "test"), task("K1", "todo", ["1.1", "1.2"])],
                                  mode="phase")
        self.project.use_skill()
        self.write_events({"event": "agent-launched", "agent": "t1", "type": "orchestrator:tester",
                           "phase_check": True, "tasks": ["1.1", "1.2"], "phase": "1", "session": None})
        self.assertIsNone(self.stop(), "the tester orchestrator:tester checks the phase in the background")

    def test_a_task_in_test_in_a_phase_with_work_left_is_not_a_phase_to_check(self):
        self.project.start_run([])
        self.project.write_status([task("1.1", "test"), task("1.2", "blocked"), task("K1", "todo", ["1.1", "1.2"])],
                                  mode="phase")
        self.project.use_skill()
        self.assertIsNone(self.stop())

    def test_in_phase_mode_a_task_of_the_next_phase_waits_for_the_checkpoint(self):
        # A checkpoint in the test lets nothing start: the next phase waits
        # until it is done, as status.py next has it.
        self.project.start_run([])
        later = dict(task("2.1", "todo", ["K1"]), phase="2")
        self.project.write_status([task("1.1", "done"), task("K1", "test", ["1.1"]), later], mode="phase")
        self.project.use_skill()
        self.assertIsNone(self.stop())

    def test_a_task_of_the_next_phase_waits_until_the_phase_before_is_finished(self):
        # 2.1 depends on nothing, but phase 1 before it is not checked yet;
        # a task without a phase waits for no phase.
        tasks = [of_phase("1.1", "done", "1"), of_phase("K1", "todo", "1", ["1.1"]), of_phase("2.1", "todo", "2"),
                 of_phase("A", "todo", "none")]
        ready, _ = run_guard.work_left(tasks, {}, order=["1", "2"])
        self.assertEqual(ready, ["K1", "A"])
        tasks[1]["status"] = "done"
        self.assertEqual(run_guard.work_left(tasks, {}, order=["1", "2"])[0], ["2.1", "A"])

    def test_the_order_of_the_phases_is_that_of_the_file_not_of_their_markers(self):
        tasks = [of_phase("9.1", "todo", "9"), of_phase("1.1", "todo", "1")]
        self.assertEqual(run_guard.work_left(tasks, {}, order=["9", "1"])[0], ["9.1"])

    def test_a_phase_that_waits_for_a_later_phase_does_not_hold_it(self):
        tasks = [of_phase("1.1", "todo", "1", ["2.1"]), of_phase("2.1", "todo", "2")]
        self.assertEqual(run_guard.work_left(tasks, {}, order=["1", "2"])[0], ["2.1"])

    def test_in_task_mode_a_task_in_test_holds_the_next_one(self):
        self.project.start_run([])
        self.project.write_status([task("1.1", "blocked"), task("1.2", "test"), task("1.3", "todo", ["1.2"])], mode="task")
        self.project.use_skill()
        self.assertIsNone(self.stop())

    def test_stop_passes_when_all_is_done(self):
        self.project.start_run([task("1.1", "done"), task("K1", "done", ["1.1"])])
        self.project.use_skill()
        self.assertIsNone(self.stop())

    def test_stop_gives_way_after_three_refusals_with_no_change(self):
        self.project.start_run([task("1.1", "todo")])
        self.project.use_skill()
        for _ in range(3):
            self.assertEqual(self.stop()["decision"], "block")
        self.assertIsNone(self.stop())

    def test_a_change_of_the_status_file_starts_the_count_again(self):
        self.project.start_run([task("1.1", "todo"), task("1.2", "todo")])
        self.project.use_skill()
        for _ in range(3):
            self.stop()
        self.project.write_status([task("1.1", "done"), task("1.2", "todo")])
        self.assertEqual(self.stop()["decision"], "block")

    # after-compact

    def test_after_compact_gives_the_rules_back_during_a_run(self):
        self.project.start_run([task("1.1", "todo")])
        result = self.project.call("after-compact", {"source": "compact"})
        self.assertIn("run-tasks", result.stdout)

    def test_after_compact_says_nothing_outside_a_run(self):
        result = self.project.call("after-compact", {"source": "compact"})
        self.assertEqual(result.stdout.strip(), "")


def of_phase(task_id, status, phase, deps=(), lease=None):
    """A task of the status file of a given phase."""
    return dict(task(task_id, status, deps, lease), phase=phase)


def git(folder, *arguments):
    result = subprocess.run(["git", "-C", str(folder), *arguments], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(arguments)}: {result.stderr}")
    return result.stdout


class PhaseSessionStopTest(unittest.TestCase):
    """The stop hook in a session of one phase (TASKS_SESSION_PHASE): only
    the tasks of its phase hold it, also while they are with agents, and a
    finished phase holds it until its branch is merged into the run branch."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.project = Project(self.folder.name)
        self.project.use_skill()

    def tearDown(self):
        self.folder.cleanup()

    def stop(self, phase):
        result = self.project.call("stop", {"hook_event_name": "Stop"}, session_phase=phase)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else None

    def make_branches(self, merged):
        """The project folder as a git repository: the run branch "test" and
        the branch of phase 1, merged into it or one commit ahead of it."""
        root = self.project.root
        git(root, "init", "--quiet", "--initial-branch=test")
        git(root, "config", "user.name", "Hook Test")
        git(root, "config", "user.email", "hook-test@example.invalid")
        git(root, "config", "commit.gpgsign", "false")
        git(root, "config", "core.hooksPath", str(root / ".git" / "hooks"))
        git(root, "commit", "--quiet", "--allow-empty", "-m", "Start")
        git(root, "branch", "test-phase-1")
        git(root, "switch", "--quiet", "test-phase-1")
        git(root, "commit", "--quiet", "--allow-empty", "-m", "Work of phase 1")
        git(root, "switch", "--quiet", "test")
        if merged:
            git(root, "merge", "--quiet", "--no-ff", "-m", "Merge phase 1", "test-phase-1")

    def finished_phase_1(self):
        return [of_phase("1.1", "done", "1"), of_phase("K1", "done", "1", ["1.1"]), of_phase("2.1", "todo", "2", ["K1"])]

    def test_a_task_of_another_phase_does_not_hold_the_session(self):
        self.project.start_run(self.finished_phase_1())
        self.assertIsNone(self.stop("1"))

    def test_a_task_of_its_phase_holds_the_session(self):
        self.project.start_run(self.finished_phase_1())
        decision = self.stop("2")
        self.assertEqual("block", decision["decision"])
        self.assertIn("can be taken: 2.1", decision["reason"])
        self.assertIn("phase 2 only", decision["reason"])

    def test_a_task_of_its_phase_with_an_agent_holds_the_session(self):
        self.project.start_run([of_phase("1.1", "in_progress", "1", lease=LIVE_LEASE), of_phase("1.2", "test", "1")])
        decision = self.stop("1")
        self.assertEqual("block", decision["decision"])
        self.assertIn("in progress or in the test: 1.1, 1.2", decision["reason"])
        self.assertIn("do not end your turn", decision["reason"])
        self.assertIn("wait with tools/wait_agent.py and renew", decision["reason"])

    def test_a_phase_handed_in_in_phase_mode_holds_its_session_for_its_check(self):
        self.project.start_run([])
        self.project.write_status([of_phase("1.1", "test", "1"), of_phase("K1", "todo", "1", ["1.1"]),
                                   of_phase("2.1", "test", "2")], mode="phase")
        decision = self.stop("1")
        self.assertIn("all the tasks of phase 1 are handed in: start the check of phase 1", decision["reason"])
        self.assertNotIn("wait_agent.py", decision["reason"])
        self.assertNotIn("phase 2", decision["reason"].split("Go on")[0])

    def test_a_finished_phase_with_its_branch_not_merged_holds_the_session(self):
        self.make_branches(merged=False)
        self.project.start_run(self.finished_phase_1())
        decision = self.stop("1")
        self.assertEqual("block", decision["decision"])
        self.assertIn("test-phase-1 is not merged into test: close the phase 1", decision["reason"])

    def test_a_finished_phase_with_its_branch_merged_lets_the_session_end(self):
        self.make_branches(merged=True)
        self.project.start_run(self.finished_phase_1())
        self.assertIsNone(self.stop("1"))

    def test_a_finished_phase_without_a_branch_lets_the_session_end(self):
        self.project.start_run(self.finished_phase_1())
        self.assertIsNone(self.stop("1"), "no phase branches: the work is on the run branch already")

    def test_a_phase_whose_tasks_cannot_move_lets_the_session_end(self):
        self.project.start_run([of_phase("1.1", "blocked", "1"), of_phase("K1", "todo", "1", ["1.1"]),
                                of_phase("2.1", "todo", "2")])
        self.assertIsNone(self.stop("1"), "2.1 can be taken, but it is of phase 2")

    def test_the_session_gives_way_after_three_refusals_with_no_change(self):
        self.project.start_run([of_phase("1.1", "todo", "1")])
        for _ in range(3):
            self.assertEqual("block", self.stop("1")["decision"])
        self.assertIsNone(self.stop("1"))

    def test_without_a_phase_the_whole_run_holds_and_agents_do_not(self):
        self.project.start_run([of_phase("1.1", "in_progress", "1", lease=LIVE_LEASE), of_phase("2.1", "todo", "none")])
        result = self.project.call("stop", {"hook_event_name": "Stop"})
        self.assertIn("can be taken: 2.1", json.loads(result.stdout)["reason"])
        self.project.start_run([of_phase("1.1", "in_progress", "1", lease=LIVE_LEASE)])
        self.assertEqual("", self.project.call("stop", {"hook_event_name": "Stop"}).stdout.strip())

    def test_after_compact_names_the_phase_of_the_session(self):
        self.project.start_run([of_phase("1.1", "todo", "1")])
        result = self.project.call("after-compact", {"source": "compact"}, session_phase="1")
        self.assertIn("This session is for phase 1 only", result.stdout)
        self.assertNotIn("phase 1 only", self.project.call("after-compact", {"source": "compact"}).stdout)


COMPLETE_TASK_LOG = "| build | passed |\n\nBuild: passed\nReason: all items hold\nVerdict: done\n"
COMPLETE_PHASE_LOG = (
    "Build: passed\nNot verified 1.2: the page - browser\n"
    "Reason 1.1: all items hold\nVerdict 1.1: done\n"
    "Reason 1.2: no list on the page\nVerdict 1.2: not done\nPhase verdict: not done\n"
)


class SubagentStopTest(unittest.TestCase):
    """The hook of the stop of the tester: the tester may not stop before its
    log holds a complete verdict, which the hook writes next to the log."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.project = Project(self.folder.name)
        self.journal = self.project.root / "agent-a1.jsonl"
        self.log = self.project.root / "out" / "runs" / "r" / "1.2-1-tester.md"
        self.log.parent.mkdir(parents=True)

    def tearDown(self):
        self.folder.cleanup()

    def give_job(self, *lines):
        """Write the journal of the agent: its job as the first message."""
        entry = {"type": "user", "message": {"role": "user", "content": "\n".join(lines) + "\nCheck the task."}}
        self.journal.write_text(json.dumps(entry) + "\n" + json.dumps({"type": "assistant"}) + "\n", encoding="utf-8")

    def stop(self, agent_type="tester", answer="Verdict: done.", agent="a1"):
        result = self.project.call("subagent-stop", {
            "hook_event_name": "SubagentStop", "stop_hook_active": False, "agent_id": agent,
            "agent_type": agent_type, "agent_transcript_path": str(self.journal), "last_assistant_message": answer,
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else None

    def verdict(self, log=None):
        path = (log or self.log).with_suffix(".verdict.json")
        return json.loads(path.read_text(encoding="utf-8"))

    def test_a_complete_log_lets_the_tester_stop_and_writes_the_verdict(self):
        self.give_job("Task: 1.2", f"Log: {self.log}")
        self.log.write_text(COMPLETE_TASK_LOG, encoding="utf-8")
        self.assertIsNone(self.stop())
        verdict = self.verdict()
        self.assertEqual((True, 0, "task", "passed"),
                         (verdict["complete"], verdict["blocks"], verdict["kind"], verdict["build"]))
        self.assertEqual({"1.2": {"verdict": "done", "reason": "all items hold"}}, verdict["verdicts"])
        self.assertEqual(("a1", str(self.log)), (verdict["agent"], verdict["log"]))

    def test_the_log_of_a_phase_gives_the_verdict_of_each_card(self):
        log = self.log.with_name("check-phase-1-1-tester.md")
        self.give_job("Tasks: 1.1, 1.2", f"Log: {log}")
        log.write_text(COMPLETE_PHASE_LOG, encoding="utf-8")
        self.assertIsNone(self.stop())
        verdict = self.verdict(log)
        self.assertEqual(("phase", "not done", True), (verdict["kind"], verdict["phase_verdict"], verdict["complete"]))
        self.assertEqual(["done", "not done"], [verdict["verdicts"][i]["verdict"] for i in ("1.1", "1.2")])
        self.assertEqual([{"id": "1.2", "text": "the page - browser"}], verdict["not_verified"])

    def test_a_log_without_a_verdict_holds_the_tester(self):
        self.give_job("Task: 1.2", f"Log: {self.log}")
        self.log.write_text("Build: passed\nReason: all items hold\n", encoding="utf-8")
        refusal = self.stop()
        self.assertEqual("block", refusal["decision"])
        self.assertIn('no last line "Verdict: done" or "Verdict: not done"', refusal["reason"])
        self.assertIn(str(self.log), refusal["reason"])
        self.assertEqual((False, 1), (self.verdict()["complete"], self.verdict()["blocks"]))

    def test_a_missing_log_holds_the_tester(self):
        self.give_job("Task: 1.2", f"Log: {self.log}")
        self.assertIn("does not exist", self.stop()["reason"])

    def test_a_verdict_without_an_id_in_the_log_of_a_phase_holds_the_tester(self):
        self.give_job("Tasks: 1.1, 1.2", f"Log: {self.log}")
        self.log.write_text(COMPLETE_PHASE_LOG + "Verdict: done\n", encoding="utf-8")
        self.assertIn("without an id", self.stop()["reason"])
        self.assertEqual({}, self.verdict()["verdicts"])

    def test_the_hook_gives_way_on_the_third_stop(self):
        self.give_job("Task: 1.2", f"Log: {self.log}")
        self.log.write_text("Build: passed\n", encoding="utf-8")
        self.assertEqual("block", self.stop()["decision"])
        self.assertEqual("block", self.stop()["decision"])
        self.assertIsNone(self.stop())
        self.assertEqual((False, 2), (self.verdict()["complete"], self.verdict()["blocks"]))

    def test_a_block_after_a_refusal_keeps_its_count(self):
        self.give_job("Task: 1.2", f"Log: {self.log}")
        self.stop()
        self.log.write_text(COMPLETE_TASK_LOG, encoding="utf-8")
        self.assertIsNone(self.stop())
        self.assertEqual((True, 1), (self.verdict()["complete"], self.verdict()["blocks"]))

    def test_another_agent_on_the_same_log_counts_from_zero(self):
        self.give_job("Task: 1.2", f"Log: {self.log}")
        self.stop(agent="a1")
        self.stop(agent="a1")
        self.assertEqual("block", self.stop(agent="a2")["decision"])
        self.assertEqual(1, self.verdict()["blocks"])

    def test_a_job_without_a_log_is_not_checked(self):
        self.give_job("Task: 1.2")
        self.assertIsNone(self.stop(answer="All checks passed."))
        self.assertFalse(self.log.with_suffix(".verdict.json").exists())

    def test_the_tester_of_the_plugin_is_checked(self):
        self.give_job("Task: 1.2", f"Log: {self.log}")
        self.assertEqual("block", self.stop(agent_type="orchestrator:tester")["decision"])
        self.assertIsNone(self.stop(agent_type="orchestrator:developer"))

    def test_another_agent_is_not_checked(self):
        self.give_job("Task: 1.2", f"Log: {self.log}")
        self.assertIsNone(self.stop(agent_type="developer"))
        self.assertFalse(self.log.with_suffix(".verdict.json").exists())

    def test_the_log_is_found_in_the_last_answer(self):
        self.give_job("Check task 1.2.")
        self.log.write_text("Build: passed\n", encoding="utf-8")
        refusal = self.stop(answer=f"Verdict: done. Log: `{self.log}`")
        self.assertEqual("block", refusal["decision"])
        self.assertEqual(("task", ["1.2"]), (self.verdict()["kind"], self.verdict()["tasks"]))

    def test_a_relative_log_is_taken_from_the_project_folder(self):
        self.give_job("Task: 1.2", "Log: out/runs/r/1.2-1-tester.md")
        self.log.write_text(COMPLETE_TASK_LOG, encoding="utf-8")
        self.assertIsNone(self.stop())
        self.assertEqual("out/runs/r/1.2-1-tester.md", self.verdict()["log"])

    def test_a_status_script_that_cannot_be_loaded_lets_the_tester_stop(self):
        # A copy of the hook in a folder without the scripts of the orchestrator.
        copy = self.project.root / "copy" / ".claude" / "hooks" / "run_guard.py"
        copy.parent.mkdir(parents=True)
        copy.write_text(SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
        self.give_job("Task: 1.2", f"Log: {self.log}")
        payload = {"agent_type": "tester", "agent_id": "a1", "agent_transcript_path": str(self.journal)}
        result = subprocess.run(
            [sys.executable, str(copy), "subagent-stop"], input=json.dumps(payload), capture_output=True,
            text=True, encoding="utf-8", env=dict(os.environ, CLAUDE_PROJECT_DIR=str(self.project.root)), check=False,
        )
        self.assertEqual((0, ""), (result.returncode, result.stdout.strip()))
        self.assertIn("cannot be loaded", result.stderr)

    def test_a_job_given_as_blocks_of_text(self):
        entry = {"type": "user", "message": {"content": [{"type": "text", "text": f"Task: 1.2\nLog: {self.log}"}]}}
        self.journal.write_text(json.dumps(entry) + "\n", encoding="utf-8")
        self.log.write_text(COMPLETE_TASK_LOG, encoding="utf-8")
        self.assertIsNone(self.stop())
        self.assertTrue(self.verdict()["complete"])


class AgentEventsTest(unittest.TestCase):
    """The events of the agents of a run: the hook of the tool Agent writes
    the start of an agent, the hook of the stop of an agent its end, both to
    out/runs/<run>/events.jsonl, and only during a run."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.project = Project(self.folder.name)
        self.events = self.project.root / "out" / "runs" / "test" / "events.jsonl"
        self.journal = self.project.root / "agent-a1.jsonl"

    def tearDown(self):
        self.folder.cleanup()

    def launch(self, response, prompt="Task: 3.5\nPhase: 3\nCard: the section of task 3.5.", agent_type="developer"):
        result = self.project.call("agent-launched", {
            "hook_event_name": "PostToolUse", "tool_name": "Agent", "session_id": "s1",
            "tool_input": {"subagent_type": agent_type, "description": "Developer for task 3.5", "prompt": prompt},
            "tool_response": response,
        })
        self.assertEqual((0, ""), (result.returncode, result.stdout.strip()), result.stderr)

    def stop(self, agent_type="developer", job="Task: 3.5\nPhase: 3"):
        entry = {"type": "user", "message": {"role": "user", "content": job}}
        self.journal.write_text(json.dumps(entry) + "\n", encoding="utf-8")
        return self.project.call("subagent-stop", {
            "hook_event_name": "SubagentStop", "session_id": "s1", "agent_id": "a1", "agent_type": agent_type,
            "agent_transcript_path": str(self.journal), "last_assistant_message": "Done.",
        })

    def written(self):
        return [json.loads(line) for line in self.events.read_text(encoding="utf-8").splitlines()]

    def test_the_launch_of_an_agent_in_the_background_is_its_start(self):
        self.project.start_run([])
        self.launch({"status": "async_launched", "agentId": "a1", "description": "Developer for task 3.5"})
        [event] = self.written()
        self.assertEqual(
            ("agent-launched", "a1", "developer", ["3.5"], "3", False, True, "s1"),
            (event["event"], event["agent"], event["type"], event["tasks"], event["phase"], event["phase_check"],
             event["background"], event["session"]),
        )
        self.assertEqual(str(self.project.transcript), event["session_log"])
        self.assertRegex(event["time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_an_agent_in_the_foreground_starts_its_length_before_the_answer(self):
        self.project.start_run([])
        self.launch({"status": "completed", "agentId": "a1", "totalDurationMs": 3_600_000, "usage": {}},
                    prompt="Tasks: 1.1, 1.2\nLog: out/runs/test/check-phase-1-1-tester.md", agent_type="tester")
        [event] = self.written()
        started = datetime.datetime.strptime(event["time"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
        hour_ago = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=1)
        self.assertLess(abs((started - hour_ago).total_seconds()), 60)
        self.assertEqual((["1.1", "1.2"], True, None, False),
                         (event["tasks"], event["phase_check"], event["phase"], event["background"]))

    def test_an_answer_as_text_still_names_the_agent(self):
        self.project.start_run([])
        self.launch("Async agent launched. agentId: a7 (use it to continue)", prompt="Look for the files.",
                    agent_type=None)
        [event] = self.written()
        self.assertEqual(("a7", "general-purpose", []), (event["agent"], event["type"], event["tasks"]))

    def test_no_event_outside_a_run(self):
        self.launch({"status": "async_launched", "agentId": "a1"})
        self.assertEqual(0, self.stop().returncode)
        self.assertFalse(self.events.exists())

    def test_the_stop_of_a_developer_is_its_end(self):
        self.project.start_run([])
        result = self.stop()
        self.assertEqual((0, ""), (result.returncode, result.stdout.strip()), result.stderr)
        [event] = self.written()
        self.assertEqual(("agent-stopped", "a1", "developer", str(self.journal), ["3.5"], "3"),
                         (event["event"], event["agent"], event["type"], event["agent_log"], event["tasks"],
                          event["phase"]))

    def test_the_stop_of_the_tester_is_an_event_and_its_log_is_checked(self):
        self.project.start_run([])
        log = self.project.root / "out" / "runs" / "test" / "1.2-1-tester.md"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(COMPLETE_TASK_LOG, encoding="utf-8")
        result = self.stop(agent_type="tester", job=f"Task: 1.2\nLog: {log}")
        self.assertEqual((0, ""), (result.returncode, result.stdout.strip()), result.stderr)
        self.assertTrue(json.loads(log.with_suffix(".verdict.json").read_text(encoding="utf-8"))["complete"])
        [event] = self.written()
        self.assertEqual(("agent-stopped", "tester", ["1.2"]), (event["event"], event["type"], event["tasks"]))

    def test_a_tester_held_by_its_log_writes_an_event_at_each_stop(self):
        self.project.start_run([])
        log = self.project.root / "out" / "runs" / "test" / "1.2-1-tester.md"
        refusal = self.stop(agent_type="tester", job=f"Task: 1.2\nLog: {log}")
        self.assertEqual("block", json.loads(refusal.stdout)["decision"])
        self.stop(agent_type="tester", job=f"Task: 1.2\nLog: {log}")
        self.assertEqual(2, len(self.written()))

    def test_events_are_added_to_the_file(self):
        self.project.start_run([])
        self.launch({"status": "async_launched", "agentId": "a1"})
        self.stop()
        self.assertEqual(["agent-launched", "agent-stopped"], [event["event"] for event in self.written()])


if __name__ == "__main__":
    unittest.main()
