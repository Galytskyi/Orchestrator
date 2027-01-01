"""Tests of tools/orchestrator/check_build.py: the check commands of a phase,
running them in a folder, and the search for the merge that broke them.

Each test makes its own git repository and planning folder in the temporary
folder of the system (`tempfile` takes it from TEMP) and removes it at the
end. The check command is a small Python script of the repository, so the
tests need no compiler. Run from the root of this repository:

    PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tools/orchestrator/tests -p "test_check_build.py"
"""

import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import check_build  # noqa: E402
import product  # noqa: E402

# The settings of a product whose page needs no build.
PAGE_NEEDS_NO_BUILD = {"files_without_build": ["*.md", "frontend/*"]}

# The check of the test repository: it passes while value.txt says "good".
CHECK_SCRIPT = """import sys
from pathlib import Path
value = Path("value.txt").read_text().strip()
if value != "good":
    print(f"error: value is {value}")
    sys.exit(1)
"""

PHASE_DESCRIPTION = """# Phase 1

**Команды проверки.** The tester runs them.

```text
# a comment line is skipped
"{python}" check.py
```

## Tasks
"""


def git(folder, *arguments):
    return subprocess.run(
        ["git", "-C", str(folder), *arguments], check=True, capture_output=True, text=True
    ).stdout.strip()


class CheckCommandsTest(unittest.TestCase):
    def setUp(self):
        self.plan = Path(tempfile.mkdtemp(prefix="orch-check-build-plan-"))
        self.addCleanup(shutil.rmtree, self.plan, ignore_errors=True)
        (self.plan / check_build.TASKS_DIR).mkdir(parents=True)

    def write_phase(self, phase, text):
        path = self.plan / check_build.TASKS_DIR / check_build.PHASE_FILE.format(phase=phase)
        path.write_text(text, encoding="utf-8")

    def test_the_block_after_the_label_without_comments_and_empty_lines(self):
        text = PHASE_DESCRIPTION.format(python="py") + "\n```text\nnot this block\n```\n"
        self.assertEqual(check_build.read_check_block(text), ['"py" check.py'])

    def test_the_label_is_found_in_any_form_a_person_writes(self):
        block = "\n\n```text\ncmake --build\n```\n"
        for label in ("**Команды проверки.**", "**Команды проверки:**", "**Команды проверки**",
                      "## Команды проверки", "### Команды проверки.", "Команды проверки:",
                      "команды проверки.", "**Check commands.**", "## Check commands"):
            self.assertEqual(check_build.read_check_block(f"# Phase\n\n{label}{block}"), ["cmake --build"], label)

    def test_the_words_in_a_sentence_are_not_the_label(self):
        text = "# Phase\n\nКоманды проверки берутся из фазы 1.\n\n```text\ncmake\n```\n"
        self.assertEqual(check_build.read_check_block(text), [])

    def test_a_heading_before_the_block_ends_the_section_of_the_label(self):
        text = "## Команды проверки\n\nКак в фазе 1.\n\n## Что не входит\n\n```text\nnot a check\n```\n"
        self.assertEqual(check_build.read_check_block(text), [])

    def test_a_description_without_the_label_has_no_commands(self):
        self.assertEqual(check_build.read_check_block("# Phase\n\n```text\ncmake\n```\n"), [])

    def test_a_phase_without_commands_takes_those_of_the_nearest_earlier_phase(self):
        self.write_phase("1", PHASE_DESCRIPTION.format(python="one"))
        self.write_phase("2", "# Phase 2\n\nNo commands here.\n")
        self.write_phase("3", "# Phase 3\n")
        self.assertEqual(check_build.check_commands(self.plan, "3"), ['"one" check.py'])

    def test_the_earlier_phase_is_the_one_before_it_in_tasks_md_whatever_its_marker(self):
        cards = "".join(
            f"### Задача {number}. Task\n\n*Фаза {phase} \u00b7 \u00b7 Зависит от: —*\n\n---\n\n"
            for number, phase in (("1.1", "MVP"), ("2.1", "R2"), ("3.1", "1")))
        (self.plan / check_build.TASKS_DIR / "tasks.md").write_text("# Tasks\n\n" + cards, encoding="utf-8")
        self.write_phase("MVP", PHASE_DESCRIPTION.format(python="mvp"))
        self.write_phase("R2", "# Phase R2\n")
        self.write_phase("1", "# Phase 1\n")
        self.assertEqual(check_build.check_commands(self.plan, "1"), ['"mvp" check.py'])
        self.assertEqual(check_build.phases_to_look_in("1", ["MVP", "R2", "1"]), ["1", "R2", "MVP"])

    def test_with_no_commands_in_any_phase_those_of_the_product(self):
        self.write_phase("1", "# Phase 1\n")
        self.assertEqual(check_build.check_commands(self.plan, "1", ("python -m unittest",)), ["python -m unittest"])

    def test_a_phase_that_is_not_a_number_has_only_its_own_commands(self):
        self.write_phase("1", PHASE_DESCRIPTION.format(python="one"))
        with self.assertRaisesRegex(check_build.CheckError, "no check commands for phase orchestrator"):
            check_build.check_commands(self.plan, "orchestrator")


class GitRepository(unittest.TestCase):
    """A repository on the branch "phase" made from the base "main", with
    the planning folder of phase 1, both in a temporary folder."""

    @classmethod
    def setUpClass(cls):
        """The repository and the planning folder, built with git once for
        all the tests of the class; each test copies them."""
        cls.template = Path(tempfile.mkdtemp(prefix="orch-check-build-template-"))
        cls.addClassCleanup(shutil.rmtree, cls.template, ignore_errors=True)
        builder = cls.__new__(cls)
        builder.root = cls.template
        builder.build()

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="orch-check-build-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        shutil.copytree(self.template, self.root, dirs_exist_ok=True)
        self.plan = self.root / "plan"
        self.repo = self.root / "repo"
        self.worktree = self.root / "search"

    def build(self):
        self.plan = self.root / "plan"
        (self.plan / check_build.TASKS_DIR).mkdir(parents=True)
        description = PHASE_DESCRIPTION.format(python=sys.executable)
        (self.plan / check_build.TASKS_DIR / "phase-1.md").write_text(description, encoding="utf-8")
        self.repo = self.root / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "user.email", "test@example.com")
        (self.repo / "check.py").write_text(CHECK_SCRIPT, encoding="utf-8")
        (self.repo / "value.txt").write_text("good\n", encoding="utf-8")
        # The product names the files of its page as files that need no build.
        (self.repo / "orchestrator.json").write_text(json.dumps(PAGE_NEEDS_NO_BUILD), encoding="utf-8")
        self.commit("base")
        git(self.repo, "switch", "-q", "-c", "phase")
        self.worktree = self.root / "search"

    def commit(self, message):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", message)

    def merge_without_commit(self, branch):
        """A merge of the branch into the current one that waits uncommitted,
        as the orchestrator makes it before the check."""
        git(self.repo, "merge", "-q", "--no-commit", "--no-ff", branch)


class RepositoryTest(GitRepository):
    """Three merges of tasks on the branch "phase"; the merge of task 1.2
    breaks the check."""

    def merge_task(self, task_id, file_name, value=None):
        """A task branch from the phase branch with one commit, merged back
        with the message the orchestrator writes."""
        branch = f"task/{task_id}"
        git(self.repo, "switch", "-q", "-c", branch)
        (self.repo / file_name).write_text(task_id, encoding="utf-8")
        if value is not None:
            (self.repo / "value.txt").write_text(value, encoding="utf-8")
        self.commit(f"work of {task_id}")
        git(self.repo, "switch", "-q", "phase")
        message = f"PRJ-1: Phase 1 - title\n\nTask {task_id}: title\nCommit 2: Merge - task {task_id} into phase\n"
        git(self.repo, "merge", "-q", "--no-ff", "-m", message, branch)

    def find(self):
        commands = check_build.check_commands(self.plan, "1")
        return check_build.find_breaking_merge(self.repo, self.worktree, "main", "phase", commands)

    def test_run_passes_in_a_folder_where_the_check_passes(self):
        commands = check_build.check_commands(self.plan, "1")
        self.assertIsNone(check_build.run_commands(self.repo, commands))

    def test_run_names_the_command_and_its_first_error_line(self):
        (self.repo / "value.txt").write_text("bad\n", encoding="utf-8")
        log = io.StringIO()
        reason = check_build.run_commands(self.repo, check_build.check_commands(self.plan, "1"), log)
        self.assertIn("check.py", reason)
        self.assertIn("error: value is bad", reason)
        self.assertIn("error: value is bad", log.getvalue())

    def test_find_goes_in_order_and_names_the_first_task_that_breaks_the_check(self):
        self.merge_task("1.1", "a.txt")
        self.merge_task("1.2", "b.txt", value="bad")
        self.merge_task("1.3", "c.txt")
        code, lines = self.find()
        self.assertEqual(code, check_build.FOUND)
        self.assertRegex(lines[0], r"^base \w+: passed$")
        self.assertRegex(lines[1], r"^after task 1\.1 \(\w+\): passed$")
        self.assertRegex(lines[2], r"^after task 1\.2 \(\w+\): failed: .*error: value is bad")
        self.assertEqual(lines[-1], "1.2")
        self.assertEqual(len(lines), 4, "the search stops at the first failure")

    def test_find_with_every_merge_passing_says_nothing_is_broken(self):
        self.merge_task("1.1", "a.txt")
        self.merge_task("1.2", "b.txt")
        code, lines = self.find()
        self.assertEqual(code, check_build.NOTHING_BROKEN)
        self.assertIn("nothing broken", lines[-1])

    def break_the_base(self):
        git(self.repo, "switch", "-q", "main")
        (self.repo / "value.txt").write_text("bad\n", encoding="utf-8")
        self.commit("broken base")
        git(self.repo, "switch", "-q", "phase")
        git(self.repo, "reset", "-q", "--hard", "main")

    def test_find_with_a_base_that_fails_and_no_merge_names_no_task(self):
        self.break_the_base()
        code, lines = self.find()
        self.assertEqual(code, check_build.EXIT_BASE_FAILS)
        self.assertEqual(len(lines), 1)
        self.assertIn("error: value is bad", lines[0])

    def test_find_goes_on_past_a_base_that_fails_until_the_check_passes(self):
        """The first phase: nothing builds before its first task."""
        self.break_the_base()
        self.merge_task("1.1", "a.txt", value="good")
        self.merge_task("1.2", "b.txt")
        self.merge_task("1.3", "c.txt", value="bad")
        code, lines = self.find()
        self.assertEqual(code, check_build.FOUND)
        self.assertRegex(lines[0], r"^base \w+: failed: .*the search goes on$")
        self.assertRegex(lines[1], r"^after task 1\.1 \(\w+\): passed$")
        self.assertEqual(lines[-1], "1.3")

    def test_find_with_a_base_that_fails_and_a_check_that_never_passes_names_the_first_task(self):
        self.break_the_base()
        self.merge_task("1.1", "a.txt")
        self.merge_task("1.2", "b.txt")
        code, lines = self.find()
        self.assertEqual(code, check_build.FOUND)
        self.assertIn("never passed", lines[-2])
        self.assertEqual(lines[-1], "1.1")

    def test_find_with_a_base_that_fails_and_every_merge_passing_says_nothing_is_broken(self):
        self.break_the_base()
        self.merge_task("1.1", "a.txt", value="good")
        code, lines = self.find()
        self.assertEqual(code, check_build.NOTHING_BROKEN)

    def test_find_reuses_its_working_folder_and_leaves_the_repository_on_its_branch(self):
        self.merge_task("1.1", "a.txt", value="bad")
        self.assertEqual(self.find()[0], check_build.FOUND)
        (self.worktree / "build-output.txt").write_text("kept", encoding="utf-8")
        self.assertEqual(self.find()[0], check_build.FOUND)
        self.assertTrue((self.worktree / "build-output.txt").is_file(), "the folder is reused, not made anew")
        self.assertEqual(git(self.repo, "branch", "--show-current"), "phase")

    def run_same_as(self, branch):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = check_build.main(
                ["--plan", str(self.plan), "run", "--phase", "1", "--folder", str(self.repo), "--same-as", branch]
            )
        return code, output.getvalue()

    def fixes_branch_with_a_bad_value(self):
        """A branch of fixes whose files would fail the check: a build that
        really runs on them fails, so a pass proves that nothing was built."""
        git(self.repo, "switch", "-q", "-c", "fixes")
        (self.repo / "value.txt").write_text("bad\n", encoding="utf-8")
        self.commit("fixes")
        git(self.repo, "switch", "-q", "phase")

    def test_run_builds_nothing_for_the_tree_of_a_branch_checked_already(self):
        self.fixes_branch_with_a_bad_value()
        self.merge_without_commit("fixes")
        code, output = self.run_same_as("fixes")
        self.assertEqual(code, check_build.EXIT_PASSED)
        self.assertIn("same tree of files as fixes", output)

    def test_run_builds_when_the_merge_gives_other_files(self):
        self.fixes_branch_with_a_bad_value()
        (self.repo / "other.txt").write_text("moved on\n", encoding="utf-8")
        self.commit("the phase moved on")
        self.merge_without_commit("fixes")
        code, output = self.run_same_as("fixes")
        self.assertEqual(code, check_build.EXIT_FAILED)
        self.assertIn("error: value is bad", output)

    def test_run_builds_when_a_file_differs_from_the_merge_or_the_branch_is_unknown(self):
        self.fixes_branch_with_a_bad_value()
        self.merge_without_commit("fixes")
        (self.repo / "check.py").write_text(CHECK_SCRIPT + "\n# changed by hand\n", encoding="utf-8")
        self.assertEqual(self.run_same_as("fixes")[0], check_build.EXIT_FAILED)
        self.assertEqual(self.run_same_as("no-such-branch")[0], check_build.EXIT_FAILED)

    def test_a_new_file_not_added_makes_the_folder_hold_no_tree(self):
        self.assertIsNotNone(check_build.tree_of_folder(self.repo))
        (self.repo / "forgotten.cpp").write_text("int x;\n", encoding="utf-8")
        self.assertIsNone(check_build.tree_of_folder(self.repo))

    def test_the_command_line_exit_codes(self):
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        plan = ["--plan", str(self.plan)]
        self.assertEqual(check_build.main([*plan, "run", "--phase", "1", "--folder", str(self.repo)]), 0)
        self.assertEqual(check_build.main([*plan, "run", "--phase", "7x", "--folder", str(self.repo)]), 2)
        self.assertEqual(check_build.main([*plan, "run", "--phase", "1", "--folder", str(self.root / "none")]), 2)
        self.merge_task("1.1", "a.txt", value="bad")
        find = ["find", "--phase", "1", "--branch", "phase", "--base", "main"]
        arguments = [*plan, *find, "--worktree", str(self.worktree), "--repo", str(self.repo)]
        self.assertEqual(check_build.main(arguments), 0)



class CheckEventTest(GitRepository):
    """With --log the script adds the line of its check to events.jsonl
    next to the log: the report of a run takes the time of a check from it."""

    def run_logged(self, *extra, folder=None):
        log = self.root / "logs" / "1.2-1-merge.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        arguments = ["--plan", str(self.plan), "--log", str(log), "run", "--phase", "1",
                     "--folder", str(folder or self.repo), *extra]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = check_build.main(arguments)
        events = (log.parent / "events.jsonl").read_text(encoding="utf-8").splitlines()
        return code, [json.loads(line) for line in events], log

    def test_a_check_that_builds_writes_its_start_end_and_exit(self):
        code, [event], log = self.run_logged()
        self.assertEqual((0, "check", "run", "1", str(log), 0, True),
                         (code, event["event"], event["command"], event["phase"], event["log"], event["exit"],
                          event["built"]))
        self.assertLessEqual(event["start"], event["end"])
        self.assertEqual(event["end"], event["time"])

    def test_a_check_that_builds_nothing_says_so(self):
        _, [event], _ = self.run_logged("--same-as", "phase")
        self.assertEqual((0, False), (event["exit"], event["built"]))

    def test_a_wrong_call_is_written_with_its_code(self):
        code, [event], _ = self.run_logged(folder=self.root / "none")
        self.assertEqual((2, 2, False), (code, event["exit"], event["built"]))

    def test_each_check_adds_a_line(self):
        self.run_logged()
        _, events, _ = self.run_logged()
        self.assertEqual(2, len(events))

    def test_no_log_writes_no_event(self):
        with contextlib.redirect_stdout(io.StringIO()):
            check_build.main(["--plan", str(self.plan), "run", "--phase", "1", "--folder", str(self.repo)])
        self.assertEqual([], list(self.root.rglob("events.jsonl")))

# The check of phase 2 also counts its runs in runs.txt, a file git
# ignores: the count tells a tree that was built from one that was not.
COUNTING_SCRIPT = """from pathlib import Path
with open("runs.txt", "a") as runs:
    runs.write("run\\n")
"""

COUNTING_PHASE = """# Phase 2

**Команды проверки.**

```text
"{python}" check.py
"{python}" count.py
```
"""


class FilesWithoutBuildTest(unittest.TestCase):
    def setUp(self):
        check_build.use_settings(product.Product(Path("."), PAGE_NEEDS_NO_BUILD))
        self.addCleanup(check_build.use_settings, product.Product(Path("."), {}))

    def test_by_default_only_documents_need_no_build(self):
        check_build.use_settings(product.Product(Path("."), {}))
        self.assertTrue(check_build.needs_no_build(["docs/ui.md", "README.md"]))
        self.assertFalse(check_build.needs_no_build(["frontend/locales/en.json"]))

    def test_documents_and_page_files_need_no_build(self):
        self.assertTrue(check_build.needs_no_build(["docs/ui.md", "README.md", "frontend/locales/en.json"]))

    def test_any_other_file_needs_the_build(self):
        self.assertFalse(check_build.needs_no_build(["frontend/app.js", "tools/check.sh"]))
        self.assertFalse(check_build.needs_no_build(["src/frontend/page.cpp"]))
        self.assertFalse(check_build.needs_no_build(["CMakeLists.txt"]))


class CheckedTreesTest(GitRepository):
    """The file of checked trees: the developer checks its branch in its own
    folder, and the merge of that branch is checked in the folder of the
    target. Here both are the one repository, as the tests need no second
    working folder: the developer's check runs on the task branch, the merge
    check on the phase branch."""

    def build(self):
        super().build()
        description = COUNTING_PHASE.format(python=sys.executable)
        (self.plan / check_build.TASKS_DIR / "phase-2.md").write_text(description, encoding="utf-8")
        (self.repo / "count.py").write_text(COUNTING_SCRIPT, encoding="utf-8")
        (self.repo / ".gitignore").write_text("runs.txt\n", encoding="utf-8")
        self.commit("a check that counts its runs")

    def setUp(self):
        super().setUp()
        self.checked = self.root / "logs" / "checked-trees.txt"

    def run_checked(self, base="HEAD"):
        output = io.StringIO()
        arguments = ["--plan", str(self.plan), "run", "--phase", "2", "--folder", str(self.repo)]
        with contextlib.redirect_stdout(output):
            code = check_build.main([*arguments, "--checked", str(self.checked), "--base", base])
        return code, output.getvalue()

    def runs(self):
        path = self.repo / "runs.txt"
        return len(path.read_text().splitlines()) if path.is_file() else 0

    def remembered(self):
        return [line.split()[0] for line in self.checked.read_text(encoding="utf-8").splitlines()]

    def task_branch(self, task_id, files):
        """A task branch from the phase branch with one commit of the files,
        checked by its developer with the base phase; the repository is left on
        the phase branch."""
        git(self.repo, "switch", "-q", "-c", f"task/{task_id}")
        for name, text in files.items():
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_text(text, encoding="utf-8")
        self.commit(f"work of {task_id}")
        code, _ = self.run_checked(base="phase")
        git(self.repo, "switch", "-q", "phase")
        return code

    def test_a_tree_that_passes_is_remembered(self):
        self.assertEqual(self.run_checked(), (check_build.EXIT_PASSED, "passed\n"))
        self.assertEqual(self.remembered(), [git(self.repo, "write-tree")])
        self.assertEqual(self.runs(), 1)

    def test_the_merge_of_a_branch_its_developer_checked_is_not_built_again(self):
        self.run_checked()
        self.assertEqual(self.task_branch("2.1", {"code.cpp": "int a;\n"}), check_build.EXIT_PASSED)
        self.assertEqual(self.runs(), 2, "the developer built its branch: code changed since the phase")
        self.merge_without_commit("task/2.1")
        code, output = self.run_checked()
        self.assertEqual(code, check_build.EXIT_PASSED)
        self.assertIn("was checked already; nothing built", output)
        self.assertEqual(self.runs(), 2)

    def test_the_merge_after_the_target_moved_with_code_is_built(self):
        self.run_checked()
        self.task_branch("2.1", {"code.cpp": "int a;\n"})
        (self.repo / "other.cpp").write_text("int b;\n", encoding="utf-8")
        self.commit("another task merged first")
        self.run_checked()
        self.merge_without_commit("task/2.1")
        runs_before = self.runs()
        self.assertEqual(self.run_checked(), (check_build.EXIT_PASSED, "passed\n"))
        self.assertEqual(self.runs(), runs_before + 1)

    def test_only_documents_and_page_files_since_a_checked_tree_need_no_build(self):
        self.run_checked()
        page = {"docs/ui.md": "# Page\n", "frontend/locales/en.json": "{}\n"}
        self.assertEqual(self.task_branch("2.2", page), check_build.EXIT_PASSED)
        self.assertEqual(self.runs(), 1, "the developer built nothing: only the page changed")
        (self.repo / "other.cpp").write_text("int b;\n", encoding="utf-8")
        self.commit("another task merged first")
        self.run_checked()
        self.merge_without_commit("task/2.2")
        code, output = self.run_checked()
        self.assertEqual(code, check_build.EXIT_PASSED)
        self.assertIn("only files that need no build changed (2 files)", output)
        self.assertEqual(self.runs(), 2)
        self.assertIn(git(self.repo, "write-tree"), self.remembered())

    def test_page_files_after_a_base_that_was_never_checked_are_built(self):
        self.task_branch("2.2", {"frontend/app.js": "export {};\n"})
        self.assertEqual(self.runs(), 1)

    def test_code_renamed_into_a_document_is_built(self):
        # Under its new name the file is a document; under its old name it
        # was code, and the code is gone: the build must see that.
        (self.repo / "code.cpp").write_text("int a;\n", encoding="utf-8")
        self.commit("code")
        self.run_checked()
        git(self.repo, "mv", "code.cpp", "code.md")
        self.commit("the code becomes a document")
        self.assertEqual(self.run_checked(base="HEAD~1"), (check_build.EXIT_PASSED, "passed\n"))
        self.assertEqual(self.runs(), 2, "the old name is code, so the commands run")

    def test_a_tree_with_a_new_file_not_added_is_built_and_not_remembered(self):
        self.run_checked()
        (self.repo / "forgotten.cpp").write_text("int x;\n", encoding="utf-8")
        self.assertEqual(self.run_checked()[0], check_build.EXIT_PASSED)
        self.assertEqual(self.runs(), 2)
        self.assertEqual(len(self.remembered()), 1)

    def test_a_tree_that_fails_is_not_remembered(self):
        (self.repo / "value.txt").write_text("bad\n", encoding="utf-8")
        self.commit("broken")
        code, output = self.run_checked()
        self.assertEqual(code, check_build.EXIT_FAILED)
        self.assertIn("error: value is bad", output)
        self.assertFalse(self.checked.exists())

    def test_a_tree_checked_with_other_commands_or_a_broken_line_is_built_again(self):
        tree = git(self.repo, "write-tree")
        self.checked.parent.mkdir(parents=True)
        self.checked.write_text(f"{tree} 000000000000 other commands\n{tree}\n\n", encoding="utf-8")
        self.assertEqual(self.run_checked(), (check_build.EXIT_PASSED, "passed\n"))
        self.assertEqual(self.runs(), 1)


if __name__ == "__main__":
    unittest.main()
