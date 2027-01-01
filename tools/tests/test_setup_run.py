"""Tests of setup_run.py: what a first run of the orchestrator prepares by
itself, and that it changes nothing that is set up already.

Each test makes its folders in a fresh temporary folder, with a home folder
and a git configuration of its own, so that no setting of this machine
counts, and runs the script as a separate process in the folder of the
project, the way the orchestrator calls it.

Run from the repository root, without the bytecode cache:

    PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tools/tests -p "test_setup_run.py" -v
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "setup_run.py"
TASKS = "# Tasks\n\n### Task 1.1. Add\n\n*Phase 1 \u00b7 Add*\n\nDone when: it adds.\n"


def remove_tree(path):
    def clear_and_retry(function, failed_path, _error):
        os.chmod(failed_path, stat.S_IWRITE)
        function(failed_path)

    shutil.rmtree(path, onexc=clear_and_retry)


class SetupRunTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="orch-setup-"))
        self.addCleanup(remove_tree, self.root)
        self.home = self.root / "home"
        self.home.mkdir()
        self.gitconfig = self.root / "gitconfig"
        self.gitconfig.write_text("", encoding="utf-8")
        self.project = self.root / "project"
        self.project.mkdir()

    def environment(self, **extra):
        environment = dict(os.environ)
        for name in ("TASKS_TEMP_DIR", "TASKS_PRODUCT_DIR", "GIT_DIR", "GIT_WORK_TREE"):
            environment.pop(name, None)
        environment.update(HOME=str(self.home), USERPROFILE=str(self.home), GIT_CONFIG_GLOBAL=str(self.gitconfig),
                           GIT_CONFIG_NOSYSTEM="1", PYTHONDONTWRITEBYTECODE="1")
        environment.update(extra)
        return environment

    def git(self, folder, *arguments):
        result = subprocess.run(["git", "-C", str(folder), *arguments], capture_output=True, text=True,
                                encoding="utf-8", env=self.environment(), check=False)
        self.assertEqual(0, result.returncode, f"git {arguments}: {result.stderr}")
        return result.stdout

    def setup_run(self, *arguments, code=0, **extra):
        result = subprocess.run([sys.executable, str(SCRIPT), *arguments], cwd=self.project, capture_output=True,
                                text=True, encoding="utf-8", env=self.environment(**extra), check=False)
        self.assertEqual(code, result.returncode, f"{result.stdout}\n{result.stderr}")
        names = dict(line.split(": ", 1) for line in result.stdout.splitlines()
                     if line.split(": ", 1)[0] in ("plan", "server", "temp", "run", "inside"))
        return result.stdout + result.stderr, names

    def write_plan(self, folder):
        tasks = folder / "docs" / "tasks"
        tasks.mkdir(parents=True, exist_ok=True)
        (tasks / "tasks.md").write_text(TASKS, encoding="utf-8")

    def test_a_folder_with_only_a_plan_gets_git_a_server_and_a_temporary_folder(self):
        self.write_plan(self.project)
        (self.project / "main.py").write_text("print(1)\n", encoding="utf-8")
        output, names = self.setup_run()
        self.assertIn("made a git repository", output)
        self.assertEqual(("yes", "main"), (names["inside"], names["run"]))
        self.assertEqual(self.project.resolve(), Path(names["plan"]))
        temp = Path(names["temp"])
        self.assertEqual(self.project.resolve() / "tmp", temp.resolve(), "tmp in the folder where the tasks are run")
        self.assertEqual(temp / "status-server.git", Path(names["server"]))
        self.assertIn("docs/tasks/tasks.md", self.git(names["server"], "ls-tree", "-r", "--name-only", "main"))
        self.assertIn("main.py", self.git(self.project, "ls-files"))
        self.assertEqual("", self.git(self.project, "status", "--porcelain"), "the local settings are ignored")
        self.assertFalse((self.project / "orchestrator.local.json").exists(), "the settings of this machine are not in sight")
        local = json.loads((self.project / ".git" / "orchestrator.local.json").read_text(encoding="utf-8"))
        self.assertEqual((names["temp"], names["server"]), (local["temp"], local["status_server"]))
        again, names_again = self.setup_run()
        self.assertEqual(names, names_again)
        self.assertNotIn("made", again)
        excluded = (self.project / ".git" / "info" / "exclude").read_text(encoding="utf-8").split()
        self.assertEqual(1, excluded.count("/tmp"))

    def test_with_the_phase_branches_off_the_mode_phase_is_said_to_work_as_task(self):
        self.write_plan(self.project)
        output, _ = self.setup_run(TASKS_RUN_BY_PHASES="off", TASKS_TEST_EACH_TASK="off")
        self.assertIn("TASKS_TEST_EACH_TASK=off works as on", output)
        output, _ = self.setup_run(TASKS_RUN_BY_PHASES="on", TASKS_TEST_EACH_TASK="off")
        self.assertNotIn("works as task", output)

    def test_the_settings_of_an_older_version_move_into_git(self):
        self.write_plan(self.project)
        _, names = self.setup_run()
        new = self.project / ".git" / "orchestrator.local.json"
        old = self.project / "orchestrator.local.json"
        new.rename(old)
        _, names_again = self.setup_run()
        self.assertEqual(names, names_again, "the old file is read")
        self.assertEqual((True, False), (new.is_file(), old.exists()))

    def test_a_plan_written_after_the_first_commit_is_committed_and_reaches_the_server(self):
        self.write_plan(self.project)
        _, names = self.setup_run()
        (self.project / "docs" / "tasks" / "tasks.md").write_text(TASKS + "\n### Task 1.2. Print\n", encoding="utf-8")
        output, _ = self.setup_run()
        self.assertIn("committed the files of the tasks", output)
        self.assertIn("Task 1.2", self.git(names["server"], "show", "main:docs/tasks/tasks.md"))

    def test_the_statuses_of_the_server_come_back_into_a_plan_inside_the_project(self):
        self.write_plan(self.project)
        _, names = self.setup_run()
        clone = self.root / "clone"
        self.git(self.root, "clone", "--quiet", "-b", "main", names["server"], str(clone))
        self.git(clone, "config", "user.name", "Test")
        self.git(clone, "config", "user.email", "test@example.invalid")
        (clone / "docs" / "results").mkdir(parents=True, exist_ok=True)
        (clone / "docs" / "results" / "status.json").write_text('{"version": 3, "tasks": {}}\n', encoding="utf-8")
        self.git(clone, "add", ".")
        self.git(clone, "commit", "--quiet", "-m", "Status")
        self.git(clone, "push", "--quiet", "origin", "main")
        (self.project / "main.py").write_text("print(2)\n", encoding="utf-8")
        self.git(self.project, "add", ".")
        self.git(self.project, "commit", "--quiet", "-m", "Work of the run")
        output, _ = self.setup_run("--finish")
        self.assertTrue((self.project / "docs" / "results" / "status.json").is_file(), output)
        self.assertTrue((self.project / "main.py").is_file())

    def test_a_plan_written_straight_into_the_folder_moves_into_docs_tasks(self):
        (self.project / "tasks.md").write_text(TASKS, encoding="utf-8")
        (self.project / "phase-1.md").write_text("# Phase 1\n", encoding="utf-8")
        (self.project / "main.py").write_text("print(1)\n", encoding="utf-8")
        output, names = self.setup_run()
        self.assertIn("moved tasks.md, phase-1.md into docs/tasks/", output)
        self.assertEqual("yes", names["inside"])
        files = self.git(self.project, "ls-files").split()
        self.assertEqual(["docs/tasks/phase-1.md", "docs/tasks/tasks.md", "main.py"], sorted(files))
        self.assertFalse((self.project / "tasks.md").exists())
        self.assertEqual("", self.git(self.project, "status", "--porcelain"), "the move is committed")
        self.assertIn("docs/tasks/phase-1.md", self.git(names["server"], "ls-tree", "-r", "--name-only", "main"))
        again, _ = self.setup_run()
        self.assertNotIn("moved", again)

    def test_a_plan_added_into_a_repository_moves_without_being_committed_before(self):
        self.git(self.project, "init", "--quiet", "--initial-branch=main")
        self.git(self.project, "config", "user.name", "Test")
        self.git(self.project, "config", "user.email", "test@example.invalid")
        (self.project / "main.py").write_text("print(1)\n", encoding="utf-8")
        self.git(self.project, "add", ".")
        self.git(self.project, "commit", "--quiet", "-m", "Code")
        (self.project / "tasks.md").write_text(TASKS, encoding="utf-8")
        output, _ = self.setup_run()
        self.assertIn("moved tasks.md into docs/tasks/", output)
        self.assertIn("docs/tasks/tasks.md", self.git(self.project, "ls-files").split())
        self.assertEqual("", self.git(self.project, "status", "--porcelain"))

    def test_the_problems_file_of_an_older_version_moves_to_the_reports_of_the_run(self):
        self.write_plan(self.project)
        (self.project / "docs" / "tasks" / "problems.md").write_text("# Problems of the run\n", encoding="utf-8")
        output, names = self.setup_run()
        self.assertIn("moved docs/tasks/problems.md to docs/results/main/problems.md", output)
        files = self.git(self.project, "ls-files").split()
        self.assertIn("docs/results/main/problems.md", files)
        self.assertNotIn("docs/tasks/problems.md", files)
        self.assertEqual("", self.git(self.project, "status", "--porcelain"), "the move is committed")
        self.assertIn("docs/results/main/problems.md", self.git(names["server"], "ls-tree", "-r", "--name-only", "main"))

    def test_the_reports_of_a_run_follow_its_renamed_branch(self):
        self.write_plan(self.project)
        self.setup_run()
        reports = self.project / "docs" / "results" / "main"
        reports.mkdir(parents=True)
        (reports / "problems.md").write_text("# Problems of the run\n", encoding="utf-8")
        (reports / "phases.md").write_text("# Run\n", encoding="utf-8")
        self.git(self.project, "add", ".")
        self.git(self.project, "commit", "--quiet", "-m", "Reports")
        self.git(self.project, "branch", "-m", "main", "calculator")
        output, names = self.setup_run()
        self.assertIn("the branch main is now calculator", output)
        files = self.git(self.project, "ls-files").split()
        self.assertIn("docs/results/calculator/problems.md", files)
        self.assertNotIn("docs/results/main/phases.md", files)
        self.assertEqual("", self.git(self.project, "status", "--porcelain"))
        self.assertIn("docs/results/calculator/phases.md",
                      self.git(names["server"], "ls-tree", "-r", "--name-only", "calculator"))

    def test_an_old_problems_file_changed_on_the_server_moves_in_its_last_form(self):
        self.write_plan(self.project)
        (self.project / "docs" / "tasks" / "problems.md").write_text("# Problems of the run\n", encoding="utf-8")
        self.git(self.project, "init", "--quiet", "--initial-branch=main")
        self.git(self.project, "config", "user.name", "Test")
        self.git(self.project, "config", "user.email", "test@example.invalid")
        self.git(self.project, "add", ".")
        self.git(self.project, "commit", "--quiet", "-m", "Start")
        server = self.project / "tmp" / "status-server.git"
        server.parent.mkdir()
        self.git(server.parent, "init", "--quiet", "--bare", str(server))
        self.git(self.project, "push", "--quiet", str(server), "HEAD:refs/heads/main")
        clone = self.root / "clone"
        self.git(self.root, "clone", "--quiet", "-b", "main", str(server), str(clone))
        self.git(clone, "config", "user.name", "Test")
        self.git(clone, "config", "user.email", "test@example.invalid")
        (clone / "docs" / "tasks" / "problems.md").write_text("# Problems of the run\n\n- 1.1 - stopped\n", encoding="utf-8")
        self.git(clone, "commit", "--quiet", "-am", "Status - 1.1 blocked")
        self.git(clone, "push", "--quiet", "origin", "main")
        output, _ = self.setup_run()
        moved = self.project / "docs" / "results" / "main" / "problems.md"
        self.assertIn("1.1 - stopped", moved.read_text(encoding="utf-8"), output)
        self.assertFalse((self.project / "docs" / "tasks" / "problems.md").exists())

    def test_a_card_file_both_in_the_folder_and_in_docs_tasks_stops_the_move(self):
        (self.project / "tasks.md").write_text(TASKS, encoding="utf-8")
        (self.project / "phase-1.md").write_text("# Phase 1\n", encoding="utf-8")
        (self.project / "docs" / "tasks").mkdir(parents=True)
        (self.project / "docs" / "tasks" / "phase-1.md").write_text("# Phase 1, other\n", encoding="utf-8")
        output, _ = self.setup_run(code=1)
        self.assertIn("phase-1.md both in the folder and in docs/tasks/", output)
        self.assertTrue((self.project / "tasks.md").is_file(), "nothing moves")

    def test_without_a_plan_it_asks_and_keeps_the_answer(self):
        output, _ = self.setup_run(code=3)
        self.assertIn("ask where the plan is", output)
        plan = self.root / "plan"
        self.write_plan(plan)
        output, names = self.setup_run("--plan", str(plan))
        settings = json.loads((self.project / "orchestrator.json").read_text(encoding="utf-8"))
        self.assertEqual("../plan", settings["plan"])
        self.assertEqual("", self.git(self.project, "status", "--porcelain"), "the setting is committed")
        self.assertEqual(("no", plan.resolve()), (names["inside"], Path(names["plan"])))
        self.assertIn("docs/tasks/tasks.md", self.git(plan, "ls-files"))
        self.assertIn("docs/tasks/tasks.md", self.git(names["server"], "ls-tree", "-r", "--name-only", "main"))
        _, names_again = self.setup_run()
        self.assertEqual(names, names_again, "the answer is kept: no second question")

    def test_a_plan_of_its_own_with_an_origin_and_a_temporary_folder_stays_as_it_is(self):
        server = self.root / "server.git"
        self.git(self.root, "init", "--quiet", "--bare", "--initial-branch=main", str(server))
        plan = self.root / "plan"
        self.git(self.root, "clone", "--quiet", str(server), str(plan))
        self.git(plan, "config", "user.name", "Person")
        self.git(plan, "config", "user.email", "person@example.invalid")
        self.write_plan(plan)
        self.git(plan, "add", ".")
        self.git(plan, "commit", "--quiet", "-m", "Plan")
        self.git(plan, "push", "--quiet", "origin", "HEAD:main")
        self.git(self.root, "init", "--quiet", "--initial-branch=main", str(self.project))
        self.git(self.project, "config", "user.name", "Person")
        self.git(self.project, "config", "user.email", "person@example.invalid")
        (self.project / "orchestrator.json").write_text('{"plan": "../plan"}\n', encoding="utf-8")
        self.git(self.project, "add", ".")
        self.git(self.project, "commit", "--quiet", "-m", "Start")
        temp = self.root / "temp"
        output, names = self.setup_run(TASKS_TEMP_DIR=str(temp))
        self.assertEqual((str(server), str(temp), "no"), (names["server"], names["temp"], names["inside"]))
        self.assertFalse((self.project / ".git" / "orchestrator.local.json").exists(), output)
        self.assertEqual("Start", self.git(self.project, "log", "-1", "--format=%s").strip())
        self.assertEqual("Plan", self.git(plan, "log", "-1", "--format=%s").strip())


if __name__ == "__main__":
    unittest.main()
