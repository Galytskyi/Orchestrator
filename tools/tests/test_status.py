"""Tests of the status script: every command, every refused move, two
developers that claim one task at the same moment, the choice of tasks that
run at once, the return of a task whose lease ran out and the problems
file. The Jira mirror has its own tests, test_jira.py.

Each test builds its own server and clones of it for the developers, in a
fresh folder of the temporary folder of the system (`tempfile` takes it from
TEMP), and removes it at the end. By default the server and the history of
the clones live in memory (memory_git.py) and the script runs in the process
of the test; only the working files of a clone are on disk. The tests that
need git itself (two claims at once, a push refused in the middle, the dates
of the commits, a clone that is not clean) are marked with_real_git: they
get real git and run the script as a separate process, the way the
developers call it. The script writes its problems file into the folder of
the test.

Run from the repository root, without the bytecode cache:

    PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tools/tests -v
"""

import contextlib
import hashlib
import datetime
import importlib.util
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import traceback
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from memory_git import MemoryGit  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / "status.py"
STATUS_FILE = "docs/results/status.json"
BRANCH = "main"
FORMAT_VERSION = 2

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_TAKEN = 3
EXIT_NOT_ALLOWED = 4

# Cards in the shape of tasks.md. The planning documents write the letter K
# of a checkpoint in Cyrillic (\u041a); the script must read it as K. The
# word "Files" of a card is in Russian (\u0424\u0430\u0439\u043b\u044b).
TASKS_MD = textwrap.dedent(
    """\
    # Tasks

    **Shared documents.** `CHANGELOG.md`, each task in its own section.

    ### Task N.M. Template: not a card, its key has no number

    *Phase N \u00b7 Jira PRJ-\u2026: title \u00b7 depends on: \u2026*

    ### Checkpoint \u041a0

    *Phase 0 \u00b7 Jira PRJ-9: Checkpoint K0*

    ### Task O.1. Rules

    *Phase orchestrator \u00b7 Jira PRJ-56: Rules \u00b7 depends on: \u041a0 \u00b7 next: O.2*

    ### Task O.2. Status file: \u0444\u0430\u0439\u043b

    *Phase orchestrator \u00b7 Jira PRJ-58: Status file \u00b7 depends on: O.1 \u00b7 next: O.3, O.4*

    **\u0424\u0430\u0439\u043b\u044b.** New: `tools/orchestrator/status.py`,
    `tools/orchestrator/tests/test_status.py`. Changed: `tools/README.md`.

    **Next paragraph.** `not/a/file.md` is outside the list.

    ### Task O.3. Phase check

    *Phase orchestrator \u00b7 Jira PRJ-59: Phase check \u00b7 depends on: O.2 \u00b7 next: KO*

    ### Task O.4. Developer

    *Phase orchestrator \u00b7 PRJ-60: Developer \u00b7 depends on: O.2 \u00b7 next: KO*

    ### Checkpoint \u041aO

    *Phase orchestrator \u00b7 Jira PRJ-65: Checkpoint KO \u00b7 depends on: O.2\u2013O.4*

    ### Task 1.2. CMake

    *Phase 1 \u00b7 Jira PRJ-12: CMake \u00b7 depends on: \u041a0 \u00b7 next: K1*

    ### Checkpoint \u041a1

    *Phase 1 \u00b7 Jira PRJ-19: Checkpoint K1*
    """
)

# A phase that keeps its cards in its own description, phase-practice.md:
# two tasks with files of their own that run at once, and a third one that
# waits for both.
PRACTICE_MD = textwrap.dedent(
    """\
    # Practice phase

    ### Task P.1. Add

    *Practice phase \u00b7 Jira PRJ-19: Add \u00b7 depends on: none \u00b7 next: P.3*

    **Files.** `sample/src/add.cpp`, `sample/tests/add_test.cpp`.

    ### Task P.2. Subtract

    *Practice phase \u00b7 Jira PRJ-19: Subtract \u00b7 depends on: none \u00b7 next: P.3*

    **Files.** `sample/src/subtract.cpp`, `sample/tests/subtract_test.cpp`.

    ### Task P.3. Print

    *Practice phase \u00b7 Jira PRJ-19: Print \u00b7 depends on: P.1, P.2 \u00b7 next: none*

    **Files.** `sample/src/main.cpp`.
    """
)


def task(task_id, status="todo", deps=(), owner=None, lease_until=None, attempts=0, files=(), phase="orchestrator"):
    """One task of the status file, with every field."""
    return {
        "id": task_id,
        "key": "PRJ-" + task_id.replace(".", ""),
        "phase": phase,
        "deps": list(deps),
        "files": list(files),
        "status": status,
        "owner": owner,
        "workspace": None,
        "taken": None,
        "lease_until": lease_until,
        "attempts": attempts,
        "started": None,
        "finished": None,
        "tester_log": None,
        "reason": None,
    }


# The status file each test starts from: O.1 is done, O.2 can be taken,
# O.3 waits for O.2, O.9 is in the test although its dependency is not done.
START_TASKS = [
    task("O.1", "done"),
    task("O.2", deps=["O.1"]),
    task("O.3", deps=["O.2"]),
    task("O.9", "test", deps=["O.3"], owner="developer-1"),
]

PAST = "2000-01-01T00:00:00Z"
FUTURE = "2999-01-01T00:00:00Z"

# The reason of a task whose lease ran out with no movement; the limit is
# HUNG_MINUTES of the script.
HUNG_REASON = "hung: no movement for 20 min"
# A moment long ago, in seconds since 1970, for files that did not change.
LONG_AGO = 946684800


def file_tasks(data, part="tasks"):
    """The tasks of a part of a status file as a list: version 3 keeps them
    by the hash of their text, version 2 as a list."""
    tasks = data.get(part) or []
    return list(tasks.values()) if isinstance(tasks, dict) else tasks


def git(repo, *arguments):
    """Git for a test: in memory for a server or a clone of the memory git
    of the running test, real git for any other folder."""
    if MEMORY is not None and MEMORY.knows(repo):
        result = MEMORY.run(repo, arguments)
    else:
        result = subprocess.run(
            ["git", "-C", str(repo), *arguments], capture_output=True, text=True, encoding="utf-8"
        )
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(arguments)}: {result.stderr}")
    return result.stdout


# The memory git of the running test; None while a test uses real git.
MEMORY = None


def configure(repo):
    """A clone of a test: its own author, no signing, no hooks of the user."""
    git(repo, "config", "user.name", "Status Test")
    git(repo, "config", "user.email", "status-test@example.invalid")
    git(repo, "config", "commit.gpgsign", "false")
    git(repo, "config", "core.hooksPath", str(Path(repo) / ".git" / "hooks"))


def remove_tree(path):
    """Remove a test folder. Git makes its object files read-only, which
    Windows refuses to delete, so the flag is cleared first."""

    def clear_and_retry(function, failed_path, _error):
        os.chmod(failed_path, stat.S_IWRITE)
        function(failed_path)

    shutil.rmtree(path, onexc=clear_and_retry)


# The mode of a test that leaves TASKS_TEST_EACH_TASK unset.
UNSET_MODE = "unset"


def script_environment(problems_file=None, mode=None, switches=None):
    """The environment of the script: no clone named by the user, no
    bytecode cache, the problems file inside the folder of the test, never
    the one of the planning folder, and the test mode only when a test asks
    for one."""
    environment = dict(os.environ)
    environment.pop("TASKS_STATUS_REPO", None)
    environment.pop("TASKS_TEST_EACH_TASK", None)
    environment.pop("TASKS_USE_GITHUB", None)
    environment.pop("TASKS_USE_ADO", None)
    environment.pop("TASKS_USE_JIRA", None)
    environment.pop("TASKS_BUILD_LOCAL", None)
    environment.pop("TASKS_BUILD_GITHUB", None)
    environment.pop("TASKS_TEST_RESULTS_FROM", None)
    environment.pop("TASKS_RUN_BY_PHASES", None)
    environment.pop("TASKS_ATTEMPTS_PER_TASK", None)
    environment.update(switches or {})
    # Without a mode of the test the script gets "task", as most tests
    # expect; UNSET_MODE leaves the switch unset, for the default itself.
    if mode != UNSET_MODE:
        # The tests name the modes of the status file; the switch takes on/off.
        environment["TASKS_TEST_EACH_TASK"] = {"task": "on", "phase": "off"}.get(mode or "task", mode)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["TASKS_PROBLEMS_FILE"] = str(problems_file or Path(tempfile.gettempdir()) / "orch-test-problems.md")
    return environment


def load_status_module():
    """The status script as a module, to call one of its functions directly."""
    sys.dont_write_bytecode = True
    specification = importlib.util.spec_from_file_location("status", SCRIPT)
    status = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(status)
    return status


# The script that the tests in memory run, loaded once.
STATUS = load_status_module()


def with_real_git(test):
    """A test that needs git itself: a real server and real clones, and the
    script as a separate process, the way the developers call it."""
    test.real_git = True
    return test


class ServerTest(unittest.TestCase):
    """A server with the start file and two developers' clones of it.

    By default the server and the history of the clones are in memory
    (memory_git.py) and the script runs in the process of the test; a test
    marked with_real_git gets real git and a separate process."""

    # The mode for the script, "task" or "phase" (TASKS_TEST_EACH_TASK on or off); None asks for "task".
    mode = None
    # TASKS_USE_GITHUB, TASKS_USE_ADO and TASKS_USE_JIRA for the script; empty leaves them unset.
    switches = {}

    def setUp(self):
        global MEMORY
        self.real = getattr(getattr(self, self._testMethodName), "real_git", False)
        self.root = Path(tempfile.mkdtemp(prefix="orch-status-"))
        self.addCleanup(remove_tree, self.root)
        self.problems = self.root / "problems.md"
        self.server = self.root / "server.git"
        seed = self.root / "seed"
        seed.mkdir()
        self.write_status(seed, START_TASKS)
        (seed / "docs" / "tasks").mkdir(parents=True, exist_ok=True)
        (seed / "docs" / "tasks" / "tasks.md").write_text(TASKS_MD, encoding="utf-8")
        (seed / "docs" / "tasks" / "phase-practice.md").write_text(PRACTICE_MD, encoding="utf-8")
        if self.real:
            MEMORY = None
            git(self.root, "init", "--quiet", "--bare", f"--initial-branch={BRANCH}", str(self.server))
            git(seed, "init", "--quiet", f"--initial-branch={BRANCH}")
            configure(seed)
            git(seed, "add", ".")
            git(seed, "commit", "--quiet", "-m", "Start")
            git(seed, "remote", "add", "origin", str(self.server))
            git(seed, "push", "--quiet", "origin", BRANCH)
        else:
            MEMORY = MemoryGit()
            self.addCleanup(self.forget_memory)
            MEMORY.server(self.server)
            MEMORY.seed(self.server, BRANCH, seed)

        self.developer1 = self.clone("developer1")
        self.developer2 = self.clone("developer2")

    @staticmethod
    def forget_memory():
        global MEMORY
        MEMORY = None

    def clone(self, name):
        path = self.root / name
        if not self.real:
            return MEMORY.clone(self.server, path)
        git(self.root, "clone", "--quiet", str(self.server), str(path))
        configure(path)
        return path

    @staticmethod
    def write_status(repo, tasks, modes=None):
        path = Path(repo) / STATUS_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {"version": FORMAT_VERSION, "tasks": tasks}
        if modes:
            data["modes"] = modes
        text = json.dumps(data, indent=2) + "\n"
        path.write_text(text, encoding="utf-8")

    def environment(self):
        return script_environment(self.problems, self.mode, self.switches)

    def start(self, repo, *arguments):
        """Start the script on a real clone as a process; returns the process."""
        if not self.real:
            raise AssertionError("a process of the script needs real git: mark the test with_real_git")
        command = [sys.executable, str(SCRIPT)]
        if repo is not None:
            command += ["--repo", str(repo)]
        return subprocess.Popen(
            command + list(arguments),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=self.environment(),
        )

    def run_script(self, repo, *arguments):
        """Run the script on a clone; returns (exit code, output, errors)."""
        if self.real:
            process = self.start(repo, *arguments)
            output, errors = process.communicate(timeout=120)
            return process.returncode, output, errors
        return self.run_in_process(repo, *arguments)

    def run_in_process(self, repo, *arguments):
        """Run main of the script in this process, with its git in memory, its
        environment of the test, and its output caught; a failure that is no
        refusal of the script gives exit code 1 and its trace, as a process."""
        argv = (["--repo", str(repo)] if repo is not None else []) + list(arguments)
        output, errors = io.StringIO(), io.StringIO()

        def memory_git(folder, *git_arguments, check=True, environment=None):
            result = MEMORY.run(folder, git_arguments, environment)
            if check and result.returncode != 0:
                raise STATUS.StatusError(
                    STATUS.EXIT_FAILED, f"git {' '.join(git_arguments)}: {result.stderr.strip()}"
                )
            return result

        with mock.patch.dict(os.environ, self.environment(), clear=True), \
                mock.patch.object(STATUS, "git", memory_git), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            try:
                code = STATUS.main(argv)
            except SystemExit as stop:
                code = stop.code if isinstance(stop.code, int) else (0 if stop.code is None else 1)
            except Exception:  # noqa: BLE001 - a process would end with its trace and code 1
                traceback.print_exc()
                code = 1
        return code, output.getvalue(), errors.getvalue()

    def assert_code(self, expected, repo, *arguments):
        code, output, errors = self.run_script(repo, *arguments)
        self.assertEqual(expected, code, f"{arguments}: {output} {errors}")
        return output, errors

    def server_modes(self):
        text = git(self.server, "show", f"{BRANCH}:{STATUS_FILE}")
        return json.loads(text).get("modes", {})

    def server_tasks(self):
        """Tasks of the status file as the server has it, by identifier."""
        text = git(self.server, "show", f"{BRANCH}:{STATUS_FILE}")
        return {item["id"]: item for item in file_tasks(json.loads(text))}

    def server_commits(self):
        return int(git(self.server, "rev-list", "--count", BRANCH).strip())

    def put_on_server(self, tasks, modes=None):
        """Replace the status file on the server, as if earlier moves had
        brought the tasks there."""
        helper = self.clone("helper-%d" % self.server_commits())
        self.write_status(helper, tasks, modes)
        git(helper, "commit", "--quiet", "-am", "Prepare")
        git(helper, "push", "--quiet", "origin", BRANCH)

    def local_tasks(self, repo):
        """Tasks of the status file as it is in a clone, by identifier."""
        text = (repo / STATUS_FILE).read_text(encoding="utf-8")
        return {item["id"]: item for item in file_tasks(json.loads(text))}


# Cards of a plain list of tasks: one phase, no checkpoint.
ONE_PHASE_TASKS_MD = textwrap.dedent(
    """\
    # Tasks

    ### Task 1.1. Add

    *Phase 1 \u00b7 Jira PRJ-1: Add \u00b7 depends on: none \u00b7 next: 1.2*

    ### Task 1.2. Print

    *Phase 1 \u00b7 Jira PRJ-2: Print \u00b7 depends on: 1.1 \u00b7 next: none*
    """
)


class PhaseBranchTest(ServerTest):
    """TASKS_RUN_BY_PHASES and the command `branch`: the work of a task goes
    into the branch of its phase when the cards hold phases, straight into
    the run branch for a plain list of tasks, or as the switch says."""

    def branch_of(self, task_id, repo=None):
        output, _ = self.assert_code(EXIT_OK, repo or self.developer1, "branch", task_id)
        return output.strip()

    def use_one_phase(self):
        """Cards of one phase in the first clone, as in a plain list of tasks."""
        cards = self.developer1 / "docs" / "tasks"
        (cards / "tasks.md").write_text(ONE_PHASE_TASKS_MD, encoding="utf-8")
        (cards / "phase-practice.md").unlink()

    def test_cards_of_several_phases_give_each_phase_its_branch(self):
        self.assertEqual("main-phase-1", self.branch_of("1.2"))
        self.assertEqual("main-phase-1", self.branch_of("\u041a1"))
        self.assertEqual("main-phase-orchestrator", self.branch_of("O.2"))
        self.assertEqual("main-phase-practice", self.branch_of("P.1"))

    def test_cards_of_one_phase_give_it_its_branch(self):
        self.use_one_phase()
        self.assertEqual("main-phase-1", self.branch_of("1.2"))

    def test_the_switch_decides_over_the_cards(self):
        self.switches = {"TASKS_RUN_BY_PHASES": "Off"}
        self.assertEqual("main", self.branch_of("1.2"))
        self.use_one_phase()
        self.switches = {"TASKS_RUN_BY_PHASES": " on "}
        self.assertEqual("main-phase-1", self.branch_of("1.2"))

    def test_the_name_follows_the_branch_of_the_clone(self):
        git(self.developer1, "switch", "--quiet", "-c", "rehearsal")
        self.assertEqual("rehearsal-phase-1", self.branch_of("1.2"))

    def test_a_wrong_value_of_the_switch_stops_the_script_before_any_change(self):
        self.switches = {"TASKS_RUN_BY_PHASES": "yes"}
        before = self.server_commits()
        _, errors = self.assert_code(EXIT_USAGE, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.assertIn("TASKS_RUN_BY_PHASES=yes: allowed only on or off", errors)
        self.assertEqual(before, self.server_commits())

    def test_a_wrong_identifier_or_a_clone_on_no_branch_is_refused(self):
        self.assert_code(EXIT_USAGE, self.developer1, "branch", "1")
        git(self.developer1, "switch", "--quiet", "--detach")
        _, errors = self.assert_code(EXIT_FAILED, self.developer1, "branch", "1.2")
        self.assertIn("is on no branch", errors)


class InitTest(ServerTest):
    def test_init_adds_the_phase_from_the_cards(self):
        repo = self.developer1
        (repo / STATUS_FILE).unlink()
        output, _ = self.assert_code(EXIT_OK, repo, "init", "--phase", "orchestrator", "--done", "O.1")
        tasks = self.local_tasks(repo)

        self.assertEqual(["O.1", "O.2", "O.3", "O.4", "KO"], list(tasks), "a done task needs no dependencies")
        self.assertEqual("done", tasks["O.1"]["status"])
        self.assertEqual(["K0"], tasks["O.1"]["deps"])
        self.assertEqual("todo", tasks["O.2"]["status"])
        self.assertIsNone(tasks["O.2"]["key"], "the key in the card is not read")
        self.assertEqual("orchestrator", tasks["O.2"]["phase"])
        self.assertEqual(["O.2", "O.3", "O.4"], tasks["KO"]["deps"])
        self.assertNotIn("1.2", tasks)
        self.assertIn("5 tasks", output)

    def test_init_reads_the_files_of_a_card(self):
        repo = self.developer1
        (repo / STATUS_FILE).unlink()
        self.assert_code(EXIT_OK, repo, "init", "--phase", "orchestrator")
        tasks = self.local_tasks(repo)
        self.assertEqual(
            ["tools/orchestrator/status.py", "tools/orchestrator/tests/test_status.py", "tools/README.md"],
            tasks["O.2"]["files"],
        )
        self.assertEqual([], tasks["O.3"]["files"])

    def test_a_key_written_in_a_card_is_not_read(self):
        # Only the orchestrator opens issues; their keys live in the status file.
        status = load_status_module()
        path = self.root / "cards.md"
        path.write_text(
            "### Task 1.2. Subtract\n\n*Phase 1 \u00b7 Jira R1-2: Subtract \u00b7 depends on: none*\n\n"
            "### Task 1.6. Settings\n\n*Phase 1 \u00b7 PRJ-14: Settings \u00b7 depends on: 1.2*\n\n"
            "### Task 1.7. Server\n\n*Phase 1 \u00b7 PRJ-15 \u00b7 depends on: 1.6*\n",
            encoding="utf-8",
        )
        cards = status.read_cards_of_file(path)
        self.assertEqual(["1.2", "1.6", "1.7"], [card["id"] for card in cards])
        self.assertEqual([[], ["1.2"], ["1.6"]], [card["deps"] for card in status.link_cards(cards)])
        self.assertEqual([None, None, None], [card.get("key") for card in cards])
        self.assertEqual([None, None, None], [status.new_task(card)["key"] for card in cards])

    def test_checkpoint_without_dependencies_closes_its_phase(self):
        repo = self.developer1
        (repo / STATUS_FILE).unlink()
        self.assert_code(EXIT_OK, repo, "init", "--phase", "1")
        tasks = self.local_tasks(repo)
        self.assertEqual(["1.2"], tasks["K1"]["deps"])
        self.assertEqual("todo", tasks["K0"]["status"], "another phase alone never makes a task done")

    def test_second_init_keeps_the_statuses(self):
        repo = self.developer1
        self.assert_code(EXIT_OK, repo, "init", "--phase", "orchestrator")
        tasks = self.local_tasks(repo)
        self.assertEqual("done", tasks["O.1"]["status"])
        self.assertIn("O.4", tasks)
        before = (repo / STATUS_FILE).read_text(encoding="utf-8")
        self.assert_code(EXIT_OK, repo, "init", "--phase", "orchestrator")
        self.assertEqual(before, (repo / STATUS_FILE).read_text(encoding="utf-8"))

    def test_a_task_without_a_card_is_kept_as_stale(self):
        repo = self.developer1
        self.assert_code(EXIT_OK, repo, "init", "--phase", "orchestrator")
        data = json.loads((repo / STATUS_FILE).read_text(encoding="utf-8"))
        self.assertNotIn("O.9", self.local_tasks(repo))
        stale = {item["id"]: item for item in file_tasks(data, "stale")}
        self.assertEqual("test", stale["O.9"]["status"])
        self.assertIn("stale_since", stale["O.9"])

    def test_init_reads_the_cards_of_a_phase_description(self):
        repo = self.developer1
        self.assert_code(EXIT_OK, repo, "init", "--phase", "practice")
        tasks = self.local_tasks(repo)
        self.assertEqual("practice", tasks["P.1"]["phase"])
        self.assertEqual([], tasks["P.1"]["deps"])
        self.assertEqual(["P.1", "P.2"], tasks["P.3"]["deps"])
        self.assertEqual(["sample/src/main.cpp"], tasks["P.3"]["files"])

    def test_init_refuses_a_task_with_two_cards(self):
        repo = self.developer1
        cards = repo / "docs" / "tasks" / "phase-practice.md"
        cards.write_text(PRACTICE_MD + "\n" + PRACTICE_MD.split("\n", 2)[2], encoding="utf-8")
        _, errors = self.assert_code(EXIT_USAGE, repo, "init", "--phase", "practice")
        self.assertIn("more than one card", errors)

    def test_init_refuses_an_unknown_phase_and_a_foreign_done(self):
        self.assert_code(EXIT_USAGE, self.developer1, "init", "--phase", "7")
        self.assert_code(EXIT_USAGE, self.developer1, "init", "--phase", "orchestrator", "--done", "1.2")

    def test_a_file_of_another_format_version_is_refused(self):
        path = self.developer1 / STATUS_FILE
        path.write_text(json.dumps({"version": 1, "tasks": []}) + "\n", encoding="utf-8")
        _, errors = self.assert_code(EXIT_FAILED, self.developer1, "ready")
        self.assertIn("format version 1", errors)


# Cards where a task of phase 0 was moved after a task of phase 1: 0.5
# waits for 1.2, and 1.8 and K1 wait for 0.5. K0 closes phase 0 without
# 0.5. The words are in the shape of tasks.md, the K of a checkpoint in
# Cyrillic.
MOVED_TASK_MD = textwrap.dedent(
    """\
    # Tasks

    ### Task 0.1. Git

    *Phase 0 \u00b7 Jira PRJ-2: Git \u00b7 depends on: none \u00b7 next: 0.5*

    ### Task 0.5. Build skill

    *Phase 1 \u00b7 Jira PRJ-4: Build skill \u00b7 depends on: 1.2 (done in phase 1) \u00b7 next: 1.8*

    ### Checkpoint \u041a0

    *Phase 0 \u00b7 Jira PRJ-9: Checkpoint K0 \u00b7 depends on: 0.1 \u00b7 next: phase 1*

    ### Task 1.2. CMake

    *Phase 1 \u00b7 Jira PRJ-3: CMake \u00b7 depends on: \u041a0 \u00b7 next: 0.5, 1.8*

    ### Task 1.8. Run skill

    *Phase 1 \u00b7 Jira PRJ-10: Run skill \u00b7 depends on: 1.2, 0.5 \u00b7 next: \u041a1*

    ### Checkpoint \u041a1

    *Phase 1 \u00b7 Jira PRJ-11: Checkpoint K1 \u00b7 depends on: 1.2, 1.8, 0.5 \u00b7 next: phase 2*

    ### Task 2.2. Agent

    *Phase 2 \u00b7 Jira PRJ-27: Agent \u00b7 depends on: \u041a1 \u00b7 next: \u041a2*

    ### Checkpoint \u041a2

    *Phase 2 \u00b7 Jira PRJ-34: Checkpoint K2*
    """
)


class InitAcrossPhasesTest(ServerTest):
    """A task moved to a later phase: init never marks a task done because
    of its phase, in any order of the phases, and --all starts the phases
    that the file does not show as finished."""

    def use_cards(self, repo):
        (repo / "docs" / "tasks" / "tasks.md").write_text(MOVED_TASK_MD, encoding="utf-8")
        (repo / "docs" / "tasks" / "phase-practice.md").unlink()

    def statuses(self, repo):
        return {task_id: item["status"] for task_id, item in self.local_tasks(repo).items()}

    def test_a_dependency_of_another_phase_is_not_done_without_a_word(self):
        repo = self.developer1
        self.use_cards(repo)
        (repo / STATUS_FILE).unlink()
        self.assert_code(EXIT_OK, repo, "init", "--phase", "1")
        statuses = self.statuses(repo)
        self.assertEqual("todo", statuses["K0"])
        self.assertEqual("todo", statuses["0.1"], "the dependency of a task to do is added too")
        self.assertNotIn("2.2", statuses)

    def test_init_all_adds_the_unfinished_phases_through_the_server(self):
        helper = self.clone("cards")
        self.use_cards(helper)
        self.write_status(helper, [task("K0", "done", deps=["0.1"], phase="0")])
        git(helper, "add", "--all")
        git(helper, "commit", "--quiet", "-m", "Cards of a moved task")
        git(helper, "push", "--quiet", "origin", BRANCH)
        repo = self.clone("orchestrator")
        commits = self.server_commits()

        output, _ = self.assert_code(EXIT_OK, repo, "init", "--all", "--commit")
        self.assertIn("phase 1: 4 tasks", output, "0.5 is counted in phase 1, as its card says")
        self.assertIn("phase 2: 2 tasks", output)
        tasks = self.server_tasks()
        self.assertEqual(["K0", "0.5", "1.2", "1.8", "K1", "2.2", "K2"], list(tasks))
        self.assertEqual("done", tasks["K0"]["status"])
        for task_id in ("1.2", "0.5", "1.8", "K1", "2.2", "K2"):
            self.assertEqual("todo", tasks[task_id]["status"], task_id)
        self.assertEqual(commits + 1, self.server_commits())
        self.assertIn("Status - tasks of phases 1, 2 added", git(self.server, "log", "-1", "--format=%s", BRANCH))

        self.assert_code(EXIT_OK, repo, "init", "--all", "--commit")
        self.assertEqual(commits + 1, self.server_commits(), "a second init adds nothing and makes no commit")
        output, _ = self.assert_code(EXIT_OK, repo, "ready")
        self.assertEqual(["1.2"], output.split())

    def test_init_all_on_a_file_without_tasks_adds_every_phase(self):
        repo = self.developer1
        (repo / STATUS_FILE).unlink()
        self.assert_code(EXIT_OK, repo, "init", "--all")
        tasks = self.local_tasks(repo)
        self.assertEqual("todo", tasks["P.1"]["status"])
        self.assertEqual("todo", tasks["O.2"]["status"])


class ReadyTest(ServerTest):
    def test_ready_lists_todo_tasks_with_done_dependencies(self):
        output, _ = self.assert_code(EXIT_OK, self.developer1, "ready")
        self.assertEqual(["O.2"], output.split())

    def test_ready_with_a_phase_lists_only_that_phase(self):
        repo = self.developer1
        self.assert_code(EXIT_OK, repo, "init", "--phase", "practice")
        # The practice phase comes after the orchestrator phase in the cards:
        # its tasks wait until that phase is finished.
        output, _ = self.assert_code(EXIT_OK, repo, "ready", "--phase", "practice")
        self.assertEqual([], output.split())
        output, _ = self.assert_code(EXIT_OK, repo, "ready", "--phase", "orchestrator")
        self.assertEqual(["O.2"], output.split())


class PhasesTest(ServerTest):
    """`phases`: the phases of the cards in their order, each finished, open
    or waiting, from the status file of the clone."""

    def phases(self, repo):
        output, _ = self.assert_code(EXIT_OK, repo, "phases")
        return [tuple(line.split()) for line in output.splitlines()]

    def test_the_phases_come_in_the_order_of_the_cards(self):
        repo = self.developer1
        self.write_status(repo, [
            task("K0", "done", phase="0"),
            task("O.1", "done"), task("O.2", "done"), task("O.3", "done"), task("O.4", "done"),
            task("KO", "done", deps=["O.2", "O.3", "O.4"]),
            task("1.2", "todo", deps=["K0"], phase="1"),
            task("K1", "todo", deps=["1.2"], phase="1"),
        ])
        self.assertEqual(
            [("0", "finished"), ("orchestrator", "finished"), ("1", "open"), ("practice", "open")],
            self.phases(repo),
        )

    def test_a_phase_without_a_checkpoint_is_finished_when_every_task_is_done(self):
        repo = self.developer1
        practice = [task(task_id, "done", phase="practice") for task_id in ("P.1", "P.2")]
        self.write_status(repo, practice + [task("P.3", "test", deps=["P.1", "P.2"], phase="practice")])
        self.assertIn(("practice", "open"), self.phases(repo), "P.3 waits in the test")
        self.write_status(repo, practice + [task("P.3", "done", deps=["P.1", "P.2"], phase="practice")])
        self.assertIn(("practice", "finished"), self.phases(repo))

    def test_a_phase_whose_tasks_cannot_move_is_waiting(self):
        repo = self.developer1
        self.write_status(repo, [
            task("K0", "done", phase="0"),
            task("1.2", "blocked", deps=["K0"], phase="1"),
            task("K1", "todo", deps=["1.2"], phase="1"),
            task("O.1", "done"), task("O.2", "in_progress", deps=["O.1"], owner="orchestrator", lease_until=FUTURE),
        ])
        phases = dict(self.phases(repo))
        self.assertEqual("waiting", phases["1"], "K1 waits for the blocked 1.2")
        self.assertEqual("open", phases["orchestrator"], "O.2 is in progress")

    def test_an_empty_status_file_leaves_every_phase_open(self):
        repo = self.developer1
        self.write_status(repo, [])
        self.assertEqual({"open"}, {state for _, state in self.phases(repo)})
        self.assertEqual(["0", "orchestrator", "1", "practice"], [phase for phase, _ in self.phases(repo)])


class SharedTest(ServerTest):
    def test_shared_says_whether_the_files_of_a_conflict_are_shared_documents(self):
        output, _ = self.assert_code(EXIT_OK, self.developer1, "shared", "CHANGELOG.md")
        self.assertEqual("shared", output.strip())
        output, _ = self.assert_code(EXIT_OK, self.developer1, "shared", "CHANGELOG.md", "src/a.cpp", "docs/ui.md")
        self.assertEqual("not shared: src/a.cpp, docs/ui.md", output.strip())

    def test_without_the_paragraph_no_file_is_shared(self):
        path = self.developer1 / "docs" / "tasks" / "tasks.md"
        path.write_text(TASKS_MD.replace("**Shared documents.**", "Shared documents."), encoding="utf-8")
        output, _ = self.assert_code(EXIT_OK, self.developer1, "shared", "CHANGELOG.md")
        self.assertEqual("not shared: CHANGELOG.md", output.strip())


class NextTest(ServerTest):
    """Which ready tasks start now: at most two at once, none touching a
    file of another running task."""

    def test_two_tasks_with_files_of_their_own_start_together(self):
        self.put_on_server(
            [
                task("P.1", files=["sample/src/add.cpp"], phase="practice"),
                task("P.2", files=["sample/src/subtract.cpp"], phase="practice"),
                task("P.3", deps=["P.1", "P.2"], files=["sample/src/main.cpp"], phase="practice"),
            ]
        )
        output, _ = self.assert_code(EXIT_OK, self.developer1, "next", "--phase", "practice")
        self.assertEqual(["P.1", "P.2"], output.split())

    def test_tasks_that_share_a_file_start_one_after_the_other(self):
        self.put_on_server(
            [
                task("P.1", files=["sample/src/calc.h", "sample/src/add.cpp"], phase="practice"),
                task("P.2", files=["sample/src/calc.h"], phase="practice"),
            ]
        )
        output, _ = self.assert_code(EXIT_OK, self.developer1, "next")
        self.assertEqual(["P.1"], output.split())

    def test_a_folder_meets_the_files_in_it(self):
        self.put_on_server(
            [
                task("P.1", files=["docs/tasks/"], phase="practice"),
                task("P.2", files=["docs/tasks/tasks.md"], phase="practice"),
            ]
        )
        output, _ = self.assert_code(EXIT_OK, self.developer1, "next")
        self.assertEqual(["P.1"], output.split())

    def test_a_task_without_files_runs_alone(self):
        self.put_on_server(
            [
                task("P.1", phase="practice"),
                task("P.2", files=["sample/src/subtract.cpp"], phase="practice"),
            ]
        )
        output, _ = self.assert_code(EXIT_OK, self.developer1, "next")
        self.assertEqual(["P.1"], output.split())

    def test_running_tasks_count_towards_the_limit_and_hold_their_files(self):
        self.put_on_server(
            [
                task("P.1", "in_progress", owner="developer-1", lease_until=FUTURE, files=["a.cpp"], phase="practice"),
                task("P.2", files=["a.cpp"], phase="practice"),
                task("P.3", files=["b.cpp"], phase="practice"),
                task("P.4", files=["c.cpp"], phase="practice"),
            ]
        )
        output, _ = self.assert_code(EXIT_OK, self.developer1, "next")
        self.assertEqual(["P.3"], output.split())
        output, _ = self.assert_code(EXIT_OK, self.developer1, "next", "--max", "1")
        self.assertEqual([], output.split())

    def test_tasks_that_share_only_a_shared_document_start_together(self):
        self.put_on_server(
            [
                task("P.1", files=["frontend/app.js", "CHANGELOG.md"], phase="practice"),
                task("P.2", files=["src/http/routes.cpp", "CHANGELOG.md"], phase="practice"),
                task("P.3", files=["frontend/app.js"], phase="practice"),
            ]
        )
        output, _ = self.assert_code(EXIT_OK, self.developer1, "next", "--max", "3")
        self.assertEqual(["P.1", "P.2"], output.split())

    def test_a_task_in_the_test_still_holds_its_files(self):
        self.put_on_server(
            [
                task("P.1", "test", owner="developer-1", files=["a.cpp"], phase="practice"),
                task("P.2", files=["a.cpp"], phase="practice"),
                task("P.3", files=["b.cpp"], phase="practice"),
            ]
        )
        output, _ = self.assert_code(EXIT_OK, self.developer1, "next")
        self.assertEqual(["P.3"], output.split())

    def test_next_returns_a_task_whose_lease_ran_out(self):
        self.put_on_server(
            [task("P.1", "in_progress", owner="developer-1", lease_until=PAST, files=["a.cpp"], phase="practice")]
        )
        output, _ = self.assert_code(EXIT_OK, self.developer1, "next")
        self.assertEqual(["expired", "P.1:", "todo", "P.1"], output.split())
        returned = self.server_tasks()["P.1"]
        self.assertEqual(("todo", 1, HUNG_REASON), (returned["status"], returned["attempts"], returned["reason"]))

    def test_next_with_nothing_expired_makes_no_commit(self):
        self.put_on_server(START_TASKS[:3])
        commits = self.server_commits()
        output, _ = self.assert_code(EXIT_OK, self.developer1, "next")
        self.assertEqual(["O.2"], output.split())
        self.assertEqual(commits, self.server_commits())

    def test_next_refuses_a_limit_below_one(self):
        self.assert_code(EXIT_USAGE, self.developer1, "next", "--max", "0")


class ClaimTest(ServerTest):
    def test_claim_takes_a_ready_task_on_the_server(self):
        self.assert_code(
            EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1", "--workspace", "task/O.2-status"
        )
        claimed = self.server_tasks()["O.2"]
        self.assertEqual("in_progress", claimed["status"])
        self.assertEqual("developer-1", claimed["owner"])
        self.assertEqual("task/O.2-status", claimed["workspace"])
        self.assertRegex(claimed["lease_until"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertRegex(claimed["taken"], r"Z$")
        self.assertEqual(claimed["taken"], claimed["started"])
        subject = git(self.server, "log", "-1", "--format=%s", BRANCH).strip()
        self.assertEqual("PRJ-O2: Status - O.2 claimed by developer-1", subject)

    def test_a_second_attempt_keeps_the_start_of_the_first(self):
        first = task("O.2", deps=["O.1"], attempts=1)
        first["started"] = "2026-12-22T10:00:00Z"
        self.put_on_server([task("O.1", "done"), first])
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
        claimed = self.server_tasks()["O.2"]
        self.assertEqual("2026-12-22T10:00:00Z", claimed["started"])
        self.assertNotEqual(claimed["started"], claimed["taken"])

    def test_every_claim_is_a_take_of_its_own_also_with_no_failed_attempt(self):
        # A return after a conflict only in shared documents counts no
        # attempt; the next claim still gets a new take, so its developer
        # writes a report of its own.
        output, _ = self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "orchestrator")
        self.assertEqual("claimed O.2 for orchestrator, take 1", output.strip())
        self.assertIn("Take: 1.", git(self.server, "log", "-1", "--format=%b", BRANCH))
        self.assert_code(EXIT_OK, self.developer1, "release", "O.2", "--owner", "orchestrator",
                         "--reason", "conflict in shared documents: CHANGELOG.md")
        output, _ = self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "orchestrator")
        self.assertEqual("claimed O.2 for orchestrator, take 2", output.strip())
        claimed = self.server_tasks()["O.2"]
        self.assertEqual((0, 2), (claimed["attempts"], claimed["takes"]))

    def test_a_file_without_takes_counts_them_from_the_failed_attempts(self):
        # START_TASKS hold no field "takes", as a file written before it.
        self.put_on_server([task("O.1", "done"), task("O.2", deps=["O.1"], attempts=1)])
        output, _ = self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "orchestrator")
        self.assertEqual("claimed O.2 for orchestrator, take 2", output.strip())
        self.assertEqual(2, self.server_tasks()["O.2"]["takes"])

    @with_real_git
    def test_two_claims_at_once_give_the_task_to_one(self):
        first = self.start(self.developer1, "claim", "O.2", "--owner", "developer-1")
        second = self.start(self.developer2, "claim", "O.2", "--owner", "developer-2")
        first.communicate(timeout=120)
        second.communicate(timeout=120)
        self.assertEqual([EXIT_OK, EXIT_TAKEN], sorted([first.returncode, second.returncode]))
        winner = "developer-1" if first.returncode == EXIT_OK else "developer-2"
        self.assertEqual(winner, self.server_tasks()["O.2"]["owner"])

    @with_real_git
    def test_lost_push_drops_the_own_commit_and_reports_taken(self):
        # Developer 2 reads the file and finds O.2 free; just before its push,
        # its pre-push hook lets developer 1 claim O.2 and push first. The push
        # of developer 2 is then refused, and the script must drop its commit,
        # read the file again and answer "taken".
        hook = self.developer2 / ".git" / "hooks" / "pre-push"
        hook.write_text(
            "#!/bin/sh\n"
            f'PYTHONDONTWRITEBYTECODE=1 "{Path(sys.executable).as_posix()}" "{SCRIPT.as_posix()}" '
            f'--repo "{self.developer1.as_posix()}" claim O.2 --owner developer-1 >/dev/null 2>&1\n'
            "exit 0\n",
            encoding="utf-8",
            newline="\n",
        )
        hook.chmod(0o755)
        _, errors = self.assert_code(EXIT_TAKEN, self.developer2, "claim", "O.2", "--owner", "developer-2")
        self.assertIn("taken", errors)
        self.assertEqual("developer-1", self.server_tasks()["O.2"]["owner"])
        self.assertEqual(git(self.developer2, "rev-parse", "HEAD"), git(self.developer2, "rev-parse", "origin/main"))
        self.assertEqual("", git(self.developer2, "status", "--porcelain"))


class TimeOfCommitsTest(ServerTest):
    """The commits of the status script carry their date in UTC, as the
    times in the status file do, whatever the time zone of the machine is
    at the moment: it may change in the middle of a run."""

    @with_real_git
    def test_the_commits_are_dated_in_utc_in_any_time_zone(self):
        self.switches = {"TZ": "EET-2"}
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.switches = {"TZ": "UTC0"}
        git(self.developer1, "fetch", "--quiet", "origin")
        claim_date = git(self.developer1, "log", "-1", "--format=%ai", f"origin/{BRANCH}").strip()
        claim_moment = git(self.developer1, "log", "-1", "--format=%aI", f"origin/{BRANCH}").strip()
        taken = self.server_tasks()["O.2"]["taken"]
        self.assert_code(EXIT_OK, self.developer1, "test", "O.2", "--owner", "developer-1")
        git(self.developer1, "fetch", "--quiet", "origin")
        test_date = git(self.developer1, "log", "-1", "--format=%ai", f"origin/{BRANCH}").strip()
        self.assertTrue(claim_date.endswith("+0000"), claim_date)
        self.assertTrue(test_date.endswith("+0000"), test_date)
        seconds = abs((datetime.datetime.fromisoformat(claim_moment)
                       - datetime.datetime.fromisoformat(taken.replace("Z", "+00:00"))).total_seconds())
        self.assertLessEqual(seconds, 1, (claim_moment, taken))


class LeaseTest(ServerTest):
    def test_renew_without_signs_to_look_at_extends_the_lease_of_the_owner(self):
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1", "--lease-seconds", "60")
        before = self.server_tasks()["O.2"]["lease_until"]
        output, _ = self.assert_code(EXIT_OK, self.developer1, "renew", "O.2", "--owner", "developer-1")
        self.assertTrue(output.startswith("renewed O.2 until "), output)
        self.assertGreater(self.server_tasks()["O.2"]["lease_until"], before)

    def test_release_returns_the_task_without_counting(self):
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1", "--workspace", "w")
        self.assert_code(EXIT_OK, self.developer1, "release", "O.2", "--owner", "developer-1")
        released = self.server_tasks()["O.2"]
        self.assertEqual(
            ("todo", None, None, None, 0),
            (released["status"], released["owner"], released["workspace"], released["lease_until"], released["attempts"]),
        )

    def test_release_without_a_failure_keeps_its_reason(self):
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "orchestrator", "--workspace", "w")
        reason = "conflict in shared documents: CHANGELOG.md"
        self.assert_code(EXIT_OK, self.developer1, "release", "O.2", "--owner", "orchestrator", "--reason", reason)
        released = self.server_tasks()["O.2"]
        self.assertEqual(("todo", 0, reason), (released["status"], released["attempts"], released["reason"]))
        self.assertIn(reason, git(self.server, "log", "-1", "--format=%B", BRANCH))

    def test_second_failed_release_blocks_the_task_and_writes_the_problem(self):
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.assert_code(
            EXIT_OK, self.developer1, "release", "O.2", "--owner", "developer-1", "--failed", "--reason", "build failed"
        )
        first = self.server_tasks()["O.2"]
        self.assertEqual(("todo", 1, "build failed"), (first["status"], first["attempts"], first["reason"]))
        self.assertFalse(self.problems.exists())

        self.assert_code(EXIT_OK, self.developer2, "claim", "O.2", "--owner", "developer-2")
        output, _ = self.assert_code(
            EXIT_OK, self.developer2, "release", "O.2", "--owner", "developer-2", "--failed", "--reason", "tests failed"
        )
        self.assertIn("released O.2: blocked", output)
        second = self.server_tasks()["O.2"]
        self.assertEqual(("blocked", 2), (second["status"], second["attempts"]))
        self.assertIn("tests failed", second["reason"])
        self.assert_code(EXIT_NOT_ALLOWED, self.developer1, "claim", "O.2", "--owner", "developer-1")

        problems = self.problems.read_text(encoding="utf-8")
        self.assertIn("# Problems of the run", problems)
        self.assertIn("O.2 (PRJ-O2) - tests failed; failed attempts: 2", problems)

    def test_expire_releases_only_tasks_whose_lease_ran_out(self):
        self.put_on_server(
            START_TASKS[:3]
            + [
                task("O.5", "in_progress", owner="developer-1", lease_until=PAST),
                task("O.6", "in_progress", owner="developer-2", lease_until=FUTURE),
            ]
        )
        output, _ = self.assert_code(EXIT_OK, self.developer1, "expire")
        self.assertIn("expired O.5", output)
        tasks = self.server_tasks()
        self.assertEqual(("todo", 1, HUNG_REASON), (tasks["O.5"]["status"], tasks["O.5"]["attempts"], tasks["O.5"]["reason"]))
        self.assertEqual("in_progress", tasks["O.6"]["status"])

    def test_any_changing_command_returns_a_task_whose_lease_ran_out(self):
        self.put_on_server(START_TASKS[:3] + [task("O.5", "in_progress", owner="developer-1", lease_until=PAST)])
        self.assert_code(EXIT_OK, self.developer2, "claim", "O.2", "--owner", "developer-2")
        tasks = self.server_tasks()
        self.assertEqual(("todo", 1), (tasks["O.5"]["status"], tasks["O.5"]["attempts"]))
        self.assertEqual("in_progress", tasks["O.2"]["status"])
        body = git(self.server, "log", "-1", "--format=%b", BRANCH)
        self.assertIn("Task O.5 lease expired", body)

    def test_a_lease_that_runs_out_on_the_last_attempt_blocks_and_writes_the_problem(self):
        self.put_on_server(
            START_TASKS[:3] + [task("O.5", "in_progress", owner="developer-1", lease_until=PAST, attempts=1)]
        )
        self.assert_code(EXIT_OK, self.developer1, "expire")
        self.assertEqual("blocked", self.server_tasks()["O.5"]["status"])
        self.assertIn(f"O.5 (PRJ-O5) - {HUNG_REASON}; failed attempts: 2", self.problems.read_text(encoding="utf-8"))

    def test_a_break_is_not_a_failure_resume_gives_tasks_back_before_any_expiry(self):
        self.put_on_server(
            START_TASKS[:3]
            + [
                task("O.5", "in_progress", owner="developer-1", lease_until=PAST, attempts=1),
                task("O.6", "in_progress", owner="developer-2", lease_until=FUTURE),
            ]
        )
        output, _ = self.assert_code(EXIT_OK, self.developer1, "resume")
        self.assertIn("O.5, O.6", output)
        tasks = self.server_tasks()
        self.assertEqual(("todo", 1, None), (tasks["O.5"]["status"], tasks["O.5"]["attempts"], tasks["O.5"]["owner"]))
        self.assertEqual(("todo", 0), (tasks["O.6"]["status"], tasks["O.6"]["attempts"]))
        self.assertNotIn("lease expired", git(self.server, "log", "-1", "--format=%b", BRANCH))
        commits = self.server_commits()
        self.assert_code(EXIT_OK, self.developer1, "resume")
        self.assertEqual(commits, self.server_commits(), "nothing in progress: no commit")

    def test_expire_with_nothing_expired_makes_no_commit(self):
        commits = self.server_commits()
        self.assert_code(EXIT_OK, self.developer1, "expire")
        self.assertEqual(commits, self.server_commits())


class RefusalTest(ServerTest):
    """Every move by a stranger, or from a status that does not allow it, is
    refused with its exit code and changes nothing on the server."""

    def test_a_move_by_another_owner_or_from_the_wrong_status_changes_nothing(self):
        log = self.root / "tester.log"
        log.write_text("Verdict: done\n", encoding="utf-8")
        claim_o2 = (self.developer1, "claim", "O.2", "--owner", "developer-1")
        owner_2 = ("--owner", "developer-2")
        # (case, the moves before, the code, the clone, the refused command)
        cases = [
            ("claim with a dependency not done", [], EXIT_NOT_ALLOWED, self.developer1, ("claim", "O.3", "--owner", "developer-1")),
            ("claim of a taken task", [claim_o2], EXIT_TAKEN, self.developer2, ("claim", "O.2", *owner_2)),
            ("claim again by the owner", [claim_o2], EXIT_NOT_ALLOWED, self.developer1, claim_o2[1:]),
            ("claim of a done task", [], EXIT_NOT_ALLOWED, self.developer1, ("claim", "O.1", "--owner", "developer-1")),
            ("claim of an unknown task", [], EXIT_USAGE, self.developer1, ("claim", "O.7", "--owner", "developer-1")),
            ("renew by another owner", [claim_o2], EXIT_TAKEN, self.developer2, ("renew", "O.2", *owner_2)),
            ("renew of a task not in progress", [], EXIT_NOT_ALLOWED, self.developer1, ("renew", "O.2", "--owner", "developer-1")),
            ("release by another owner", [claim_o2], EXIT_TAKEN, self.developer2, ("release", "O.2", *owner_2)),
            ("failed release without a reason", [claim_o2], EXIT_USAGE, self.developer1,
             ("release", "O.2", "--owner", "developer-1", "--failed")),
            ("hand in from todo", [], EXIT_NOT_ALLOWED, self.developer1, ("test", "O.2", "--owner", "developer-1")),
            ("hand in by another owner", [claim_o2], EXIT_TAKEN, self.developer2, ("test", "O.2", *owner_2)),
            ("done from todo", [], EXIT_NOT_ALLOWED, self.developer1, ("done", "O.2", "--tester-log", str(log))),
            ("done in progress", [claim_o2], EXIT_NOT_ALLOWED, self.developer1, ("done", "O.2", "--tester-log", str(log))),
            ("done with a dependency not done", [], EXIT_NOT_ALLOWED, self.developer1,
             ("done", "O.9", "--tester-log", str(log))),
            ("reject outside the test", [], EXIT_NOT_ALLOWED, self.developer1, ("reject", "O.2", "--reason", "not handed in")),
            ("reject without a reason", [], EXIT_USAGE, self.developer1, ("reject", "O.9")),
        ]
        start = self.server_tasks()
        for name, moves, code, repo, command in cases:
            with self.subTest(case=name):
                if self.server_tasks() != start:
                    self.put_on_server(START_TASKS)
                for move in moves:
                    self.assert_code(EXIT_OK, *move)
                commits, tasks = self.server_commits(), self.server_tasks()
                _, errors = self.assert_code(code, repo, *command)
                if code == EXIT_TAKEN:
                    self.assertIn("taken", errors)
                self.assertEqual(commits, self.server_commits())
                self.assertEqual(tasks, self.server_tasks())


def journal_line(kind, blocks, moment):
    """One line of the journal of an agent, as the coding assistant writes it."""
    return json.dumps({"type": kind, "timestamp": moment, "message": {"role": kind, "content": blocks}})


def write_journal(path, steps, moment):
    """A journal of an agent with the given steps, each (command, answer,
    failed), all answered at `moment` ("2026-12-24T01:45:02.796Z")."""
    lines = []
    for number, (command, answer, failed) in enumerate(steps):
        call_id = f"call-{number}"
        lines.append(journal_line("assistant", [{"type": "tool_use", "id": call_id, "name": "Bash",
                                                 "input": {"command": command}}], moment))
        lines.append(journal_line("user", [{"type": "tool_result", "tool_use_id": call_id, "content": answer,
                                            "is_error": failed}], moment))
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def now_in_journal():
    """The moment of now, written the way a journal writes it."""
    import datetime

    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.123Z")


class MovementTest(ServerTest):
    """A task fails by its movement, not by the clock: its working folder
    and the journal of its agent renew its lease; no movement for the limit
    is "hung", the same error again and again is "stuck"."""

    def make_slot(self, changed_now):
        """A working folder with one file; its files changed now, or long ago."""
        slot = self.root / "slot"
        (slot / "src").mkdir(parents=True, exist_ok=True)
        (slot / "src" / "a.cpp").write_text("int a;\n", encoding="utf-8")
        if not changed_now:
            for path in (slot / "src" / "a.cpp", slot / "src", slot):
                os.utime(path, (LONG_AGO, LONG_AGO))
        return slot

    def task_in_slot(self, slot, lease_until, attempts=0):
        """O.5 in progress in the working folder `slot`."""
        item = task("O.5", "in_progress", owner="orchestrator", lease_until=lease_until, attempts=attempts)
        item["workspace"] = str(slot)
        self.put_on_server(START_TASKS[:3] + [item])

    def test_a_change_in_the_working_folder_renews_the_lease(self):
        slot = self.make_slot(changed_now=True)
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "orchestrator",
                         "--workspace", str(slot), "--lease-seconds", "60")
        before = self.server_tasks()["O.2"]["lease_until"]
        output, _ = self.assert_code(EXIT_OK, self.developer1, "renew", "O.2", "--owner", "orchestrator")
        self.assertTrue(output.startswith("renewed O.2 until "), output)
        self.assertGreater(self.server_tasks()["O.2"]["lease_until"], before)

    def test_nothing_new_keeps_the_lease_and_makes_no_commit(self):
        slot = self.make_slot(changed_now=False)
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "orchestrator", "--workspace", str(slot))
        lease, commits = self.server_tasks()["O.2"]["lease_until"], self.server_commits()
        output, _ = self.assert_code(EXIT_OK, self.developer1, "renew", "O.2", "--owner", "orchestrator")
        self.assertEqual(f"waiting O.2: no new movement; the lease runs out at {lease}", output.strip())
        self.assertEqual(commits, self.server_commits())

    def test_a_task_that_moved_keeps_working_after_its_lease_ran_out(self):
        self.task_in_slot(self.make_slot(changed_now=True), PAST)
        self.assert_code(EXIT_OK, self.developer2, "claim", "O.2", "--owner", "orchestrator")
        tasks = self.server_tasks()
        self.assertEqual(("in_progress", 0), (tasks["O.5"]["status"], tasks["O.5"]["attempts"]))
        self.assertEqual("in_progress", tasks["O.2"]["status"])

    def test_a_task_with_no_movement_is_hung_and_renew_says_so(self):
        self.task_in_slot(self.make_slot(changed_now=False), PAST)
        output, _ = self.assert_code(EXIT_OK, self.developer1, "renew", "O.5", "--owner", "orchestrator")
        self.assertIn("expired O.5: todo", output)
        self.assertIn("hung O.5: todo, failed attempts: 1", output)
        returned = self.server_tasks()["O.5"]
        self.assertEqual(("todo", 1, HUNG_REASON), (returned["status"], returned["attempts"], returned["reason"]))

    def test_a_new_step_in_the_journal_is_movement(self):
        self.task_in_slot(self.make_slot(changed_now=False), PAST)
        journal = self.root / "agent.jsonl"
        write_journal(journal, [("cat a.cpp", "int a;", False)], now_in_journal())
        output, _ = self.assert_code(EXIT_OK, self.developer1, "renew", "O.5", "--owner", "orchestrator",
                                     "--journal", str(journal))
        self.assertTrue(output.startswith("renewed O.5 until "), output)
        self.assertEqual("in_progress", self.server_tasks()["O.5"]["status"])

    def test_the_same_wait_again_and_again_is_no_movement(self):
        status = load_status_module()
        first, later = status.parse_time("2026-12-24T01:00:00Z"), status.parse_time("2026-12-24T01:30:00Z")
        wait = ("test -f out/b.exit", "", False)
        self.assertEqual(first, status.last_new_step([(first, *wait), (later, *wait)]))
        self.assertEqual(later, status.last_new_step([(first, *wait), (later, "cat out/b.log", "", False)]))

    def test_the_same_error_again_and_again_is_stuck_and_blocks_the_task(self):
        self.task_in_slot(self.make_slot(changed_now=True), FUTURE)
        journal = self.root / "agent.jsonl"
        steps = []
        for _ in range(5):
            steps += [("edit a.cpp", "ok", False), ("cmake --build", "error C2065: 'b': undeclared", True)]
        write_journal(journal, steps, now_in_journal())
        output, _ = self.assert_code(EXIT_OK, self.developer1, "renew", "O.5", "--owner", "orchestrator",
                                     "--journal", str(journal))
        self.assertTrue(output.startswith("stuck O.5: blocked"), output)
        blocked = self.server_tasks()["O.5"]
        self.assertEqual(("blocked", 0), (blocked["status"], blocked["attempts"]))
        self.assertIn("the same error 5 times", blocked["reason"])
        self.assertIn("error C2065", self.problems.read_text(encoding="utf-8"))

    def test_errors_that_differ_or_are_old_are_not_stuck(self):
        status = load_status_module()
        moment = status.utc_now()
        same = [(moment, "build", "error X", True)] * 4
        self.assertIsNone(status.repeated_error(same), "four times is under the limit")
        self.assertEqual(("error X", 5), status.repeated_error(same + [(moment, "build", "error X", True)]))
        differing = [(moment, "build", f"error {number}", True) for number in range(10)]
        self.assertIsNone(status.repeated_error(differing))
        fixed = same + [(moment, "build", "error X", True)] + [(moment, "edit", "ok", False)] * 10
        self.assertIsNone(status.repeated_error(fixed), "the errors left the window of the last steps")

    def test_claim_with_logs_names_the_report_of_the_take(self):
        logs = self.root / "logs"
        output, _ = self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "orchestrator",
                                     "--logs", str(logs))
        report = (logs / "O.2-1-developer.md").as_posix()
        self.assertEqual(f"claimed O.2 for orchestrator, take 1, report {report}", output.strip())
        self.assertEqual(report, self.server_tasks()["O.2"]["report"])

    def task_back(self, report_written, agent="developer"):
        """O.5 in progress with no movement in its slot and its lease run
        out; the report of its developer was written at `report_written`
        (seconds since 1970), or now when it is None. `agent` names the
        report: in a run of an older version the developer was a worker."""
        report = self.root / "logs" / f"O.5-1-{agent}.md"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text("Result: finished\n", encoding="utf-8")
        if report_written is not None:
            os.utime(report, (report_written, report_written))
        item = task("O.5", "in_progress", owner="orchestrator", lease_until=PAST)
        item.update(workspace=str(self.make_slot(changed_now=False)), taken="2026-01-01T00:00:00Z",
                    report=report.as_posix(), takes=1)
        self.put_on_server(START_TASKS[:3] + [item])

    def test_a_task_whose_developer_is_back_is_not_hung_while_it_is_merged(self):
        # The developer wrote its report and ended; the orchestrator learns of
        # it late, merges and checks, and only then hands the task in. Its
        # lease ran out meanwhile, and nothing moved in the slot.
        self.task_back(report_written=None)
        commits = self.server_commits()
        output, _ = self.assert_code(EXIT_OK, self.developer1, "renew", "O.5", "--owner", "orchestrator")
        self.assertTrue(output.startswith("back O.5: the report of its developer is there"), output)
        self.assertEqual(commits, self.server_commits())
        self.assert_code(EXIT_OK, self.developer2, "expire")
        self.assert_code(EXIT_OK, self.developer1, "test", "O.5", "--owner", "orchestrator")
        handed_in = self.server_tasks()["O.5"]
        self.assertEqual(("test", 0), (handed_in["status"], handed_in["attempts"]))

    def test_a_report_older_than_the_claim_does_not_hold_the_task(self):
        self.task_back(report_written=LONG_AGO)
        output, _ = self.assert_code(EXIT_OK, self.developer1, "renew", "O.5", "--owner", "orchestrator")
        self.assertIn("hung O.5: todo, failed attempts: 1", output)
        self.assertIsNone(self.server_tasks()["O.5"]["report"])

    def test_a_broken_or_missing_journal_has_no_steps(self):
        status = load_status_module()
        journal = self.root / "agent.jsonl"
        write_journal(journal, [("ls", "a.cpp", False)], "2026-12-24T01:00:00.000Z")
        journal.write_text(journal.read_text(encoding="utf-8") + '{"type": "assist', encoding="utf-8")
        self.assertEqual(1, len(status.journal_steps(journal)))
        self.assertEqual([], status.journal_steps(self.root / "missing.jsonl"))


class TestAndDoneTest(ServerTest):
    def write_log(self, text):
        path = self.root / "tester.log"
        path.write_text(text, encoding="utf-8")
        return str(path)

    def claim_and_hand_in(self):
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.assert_code(EXIT_OK, self.developer1, "test", "O.2", "--owner", "developer-1")

    def test_test_hands_the_task_in_for_the_tester(self):
        self.claim_and_hand_in()
        handed_in = self.server_tasks()["O.2"]
        self.assertEqual(
            ("test", "developer-1", None), (handed_in["status"], handed_in["owner"], handed_in["lease_until"])
        )

    def test_done_with_the_tester_verdict_accepts_the_task(self):
        self.claim_and_hand_in()
        log = self.write_log("check | passed\nVerdict: done\n")
        self.assert_code(EXIT_OK, self.developer2, "done", "O.2", "--tester-log", log)
        accepted = self.server_tasks()["O.2"]
        self.assertEqual(("done", log), (accepted["status"], accepted["tester_log"]))
        self.assertRegex(accepted["finished"], r"Z$")
        output, _ = self.assert_code(EXIT_OK, self.developer2, "ready")
        self.assertEqual(["O.3"], output.split())

    def test_done_with_the_line_of_its_card_in_the_log_of_a_phase_accepts_the_task(self):
        self.claim_and_hand_in()
        log = self.write_log("Verdict O.3: not done\nVerdict O.2: done\nVerdict: not done\n")
        self.assert_code(EXIT_OK, self.developer2, "done", "O.2", "--tester-log", log)
        self.assertEqual("done", self.server_tasks()["O.2"]["status"])

    def test_done_with_the_line_of_another_card_only_is_not_allowed(self):
        self.claim_and_hand_in()
        log = self.write_log("Verdict O.2: not done\nVerdict O.3: done\nVerdict O.22: done\n")
        _, errors = self.assert_code(EXIT_NOT_ALLOWED, self.developer2, "done", "O.2", "--tester-log", log)
        self.assertIn('"Verdict O.2: done"', errors)
        self.assertEqual("test", self.server_tasks()["O.2"]["status"])

    def test_done_with_a_line_without_an_id_in_the_log_of_a_phase_is_not_allowed(self):
        # "Verdict: done" in the log of a phase would accept every card.
        self.claim_and_hand_in()
        log = self.write_log("Verdict O.2: not done\nVerdict O.3: done\nVerdict: done\n")
        self.assert_code(EXIT_NOT_ALLOWED, self.developer2, "done", "O.2", "--tester-log", log)
        log = self.write_log("Verdict O.3: not done\nVerdict: done\n")
        self.assert_code(EXIT_NOT_ALLOWED, self.developer2, "done", "O.2", "--tester-log", log)
        self.assertEqual("test", self.server_tasks()["O.2"]["status"])

    def test_done_with_the_verdict_not_on_the_last_line_is_not_allowed(self):
        self.claim_and_hand_in()
        log = self.write_log("Verdict: done\nBuild: failed\n")
        _, errors = self.assert_code(EXIT_NOT_ALLOWED, self.developer2, "done", "O.2", "--tester-log", log)
        self.assertIn('no last line "Verdict: done"', errors)
        self.assertEqual("test", self.server_tasks()["O.2"]["status"])

    def test_done_without_a_tester_log_is_not_allowed(self):
        self.claim_and_hand_in()
        self.assert_code(
            EXIT_NOT_ALLOWED, self.developer1, "done", "O.2", "--tester-log", str(self.root / "missing.log")
        )
        self.assertEqual("test", self.server_tasks()["O.2"]["status"])

    def test_done_with_a_log_without_the_verdict_is_not_allowed(self):
        self.claim_and_hand_in()
        log = self.write_log("check | failed\nVerdict: not done\n")
        self.assert_code(EXIT_NOT_ALLOWED, self.developer1, "done", "O.2", "--tester-log", log)

    def test_block_stops_a_task_and_writes_the_problem(self):
        self.assert_code(EXIT_OK, self.developer1, "block", "O.3", "--reason", "needs a decision")
        blocked = self.server_tasks()["O.3"]
        self.assertEqual(("blocked", "needs a decision"), (blocked["status"], blocked["reason"]))
        self.assertIn("O.3 (PRJ-O3) - needs a decision", self.problems.read_text(encoding="utf-8"))
        self.assert_code(EXIT_NOT_ALLOWED, self.developer1, "block", "O.1", "--reason", "too late")
        self.assert_code(EXIT_USAGE, self.developer1, "block", "O.3")


class ReadTesterLogTest(unittest.TestCase):
    """The reader of a tester log that the command `done` and the hook of
    the tester share."""

    def setUp(self):
        self.status = load_status_module()

    def read(self, text, ids=(), kind=None):
        return self.status.read_tester_log(text, ids, kind)

    def test_the_log_of_one_task_that_is_done(self):
        found = self.read("| build | passed |\n\nBuild: passed\nReason: all items hold\nVerdict: done\n", ["1.2"])
        self.assertEqual("task", found["kind"])
        self.assertEqual("passed", found["build"])
        self.assertEqual({"1.2": {"verdict": "done", "reason": "all items hold"}}, found["verdicts"])
        self.assertEqual([], found["missing"])

    def test_the_log_of_one_task_that_is_not_done(self):
        found = self.read("Build: failed\nReason: the tests fail\nVerdict: not done\n\n", ["1.2"])
        self.assertEqual({"1.2": {"verdict": "not done", "reason": "the tests fail"}}, found["verdicts"])
        self.assertEqual([], found["missing"])

    def test_a_verdict_that_is_not_the_last_line_is_no_verdict(self):
        found = self.read("Build: passed\nReason: all items hold\nVerdict: done\nSome words after it\n", ["1.2"])
        self.assertEqual({}, found["verdicts"])
        self.assertEqual(['no last line "Verdict: done" or "Verdict: not done"'], found["missing"])

    def test_a_missing_reason_and_build_are_named(self):
        found = self.read("Verdict: done\n", ["1.2"])
        self.assertEqual("done", found["verdicts"]["1.2"]["verdict"])
        self.assertEqual(
            ['no line "Build: passed" or "Build: failed"', 'no line "Reason: ..." just before the verdict'],
            found["missing"],
        )

    def test_the_log_of_a_phase_with_two_cards(self):
        text = (
            "Build: passed\nNot verified 1.1: image build - Linux host\n"
            "Reason 1.1: all items hold\nVerdict 1.1: done\n"
            "Reason 1.2: the page has no list\nVerdict 1.2: not done\nPhase verdict: not done\n"
        )
        found = self.read(text, ["1.1", "1.2"], "phase")
        self.assertEqual("phase", found["kind"])
        self.assertEqual(
            {"1.1": {"verdict": "done", "reason": "all items hold"},
             "1.2": {"verdict": "not done", "reason": "the page has no list"}},
            found["verdicts"],
        )
        self.assertEqual("not done", found["phase_verdict"])
        self.assertEqual([{"id": "1.1", "text": "image build - Linux host"}], found["not_verified"])
        self.assertEqual([], found["missing"])
        self.assertEqual("phase", self.read(text)["kind"])

    def test_a_card_without_its_lines_is_named(self):
        text = "Build: passed\nReason 1.1: all items hold\nVerdict 1.1: done\nPhase verdict: done\n"
        found = self.read(text, ["1.1", "1.2"], "phase")
        self.assertEqual(["1.1"], list(found["verdicts"]))
        self.assertEqual(['no line "Verdict 1.2: done" or "Verdict 1.2: not done"'], found["missing"])

    def test_a_verdict_without_an_id_in_the_log_of_a_phase_accepts_no_card(self):
        text = "Build: passed\nReason 1.1: ok\nVerdict 1.1: done\nVerdict: done\nPhase verdict: done\n"
        found = self.read(text, ["1.1"], "phase")
        self.assertEqual({}, found["verdicts"])
        self.assertIn("without an id", found["missing"][0])
        self.assertEqual({}, self.read(text, ["1.1"])["verdicts"])

    def test_a_phase_verdict_done_with_a_card_not_done_is_named(self):
        text = "Build: passed\nReason 1.1: no list\nVerdict 1.1: not done\nPhase verdict: done\n"
        found = self.read(text, ["1.1"], "phase")
        self.assertEqual(['"Phase verdict: done", but not every card is done'], found["missing"])

    def test_the_lines_not_verified_of_both_kinds(self):
        text = (
            "- Not verified: the page - browser\nNot verified K1: GCC build - Linux host\n"
            "Build: passed\nReason: all items hold\nVerdict: done\n"
        )
        found = self.read(text, ["K1"])
        self.assertEqual(
            [{"id": None, "text": "the page - browser"}, {"id": "K1", "text": "GCC build - Linux host"}],
            found["not_verified"],
        )

    def test_windows_line_ends_and_a_byte_order_mark(self):
        found = self.read("\ufeffBuild: passed\r\nReason: all items hold  \r\nVerdict: done\r\n\r\n", ["1.2"])
        self.assertEqual({"1.2": {"verdict": "done", "reason": "all items hold"}}, found["verdicts"])
        self.assertEqual([], found["missing"])


def practice_task(task_id, status="todo", deps=(), files=(), owner=None):
    return task(task_id, status, deps=deps, files=files, owner=owner, phase="practice")


class TaskModeTest(ServerTest):
    """The default mode: the tester checks each task as soon as it is
    handed in."""

    def test_a_task_waits_until_its_dependency_is_done(self):
        self.put_on_server(
            [
                practice_task("P.1", "test", files=["a.cpp"], owner="developer-1"),
                practice_task("P.2", deps=["P.1"], files=["b.cpp"]),
                practice_task("P.3", files=["a.cpp"]),
                practice_task("P.4", files=["c.cpp"]),
            ]
        )
        output, _ = self.assert_code(EXIT_OK, self.developer1, "next")
        self.assertEqual(["P.4"], output.split(), "P.2 waits for P.1, P.3 meets the files of P.1")

    def test_a_checkpoint_with_no_fixes_is_closed_by_the_log_of_the_tester_of_the_last_task(self):
        first = self.root / "P.1-1-tester.md"
        first.write_text("Build: passed\nReason: ok\nVerdict: done\n", encoding="utf-8")
        last = self.root / "P.2-1-tester.md"
        last.write_text("Build: passed\nReason: ok\nVerdict: done\n", encoding="utf-8")
        self.put_on_server(
            [
                dict(practice_task("P.1", "done"), tester_log=str(first), finished="2026-12-27T10:00:00+00:00"),
                dict(practice_task("P.2", "done"), tester_log=str(last), finished="2026-12-27T11:00:00+00:00"),
                task("KP", "test", deps=["P.1", "P.2"], phase="practice", owner="developer-1"),
            ],
            modes={"practice": "task"},
        )
        self.assert_code(EXIT_OK, self.developer1, "done", "KP", "--tester-log", str(last))
        self.assertEqual("done", self.server_tasks()["KP"]["status"])

    def test_a_value_of_the_switch_that_is_not_known_is_a_wrong_call(self):
        self.mode = "night"
        _, errors = self.assert_code(EXIT_USAGE, self.developer1, "next")
        self.assertIn("TASKS_TEST_EACH_TASK=night: allowed only on or off", errors)


class PhaseModeTest(ServerTest):
    """The mode "phase": the tester checks the tasks of a phase before its
    checkpoint, and a task may start on top of work that waits in the test."""

    mode = "phase"

    def test_a_task_may_start_on_a_dependency_in_the_test(self):
        self.put_on_server(
            [
                practice_task("P.1", "test", files=["a.cpp"], owner="developer-1"),
                practice_task("P.2", deps=["P.1"], files=["b.cpp"]),
                practice_task("P.3", files=["a.cpp"]),
            ]
        )
        output, _ = self.assert_code(EXIT_OK, self.developer1, "next")
        self.assertEqual(["P.2", "P.3"], output.split(), "the work of P.1 is merged and holds no files")

    def test_a_checkpoint_waits_until_every_task_is_done(self):
        self.put_on_server(
            [
                practice_task("P.1", "test", owner="developer-1"),
                practice_task("P.2", "done"),
                task("KP", deps=["P.1", "P.2"], phase="practice"),
            ]
        )
        output, _ = self.assert_code(EXIT_OK, self.developer1, "next")
        self.assertEqual([], output.split())
        output, _ = self.assert_code(EXIT_OK, self.developer1, "to-test", "--phase", "practice")
        self.assertEqual(["P.1"], output.split())

    def test_a_checkpoint_with_no_fixes_is_closed_by_the_log_of_the_check_of_its_phase(self):
        log = self.root / "check-phase-practice-1-tester.md"
        log.write_text("Build: passed\nReason P.1: ok\nVerdict P.1: done\nReason P.2: ok\nVerdict P.2: done\n"
                       "Phase verdict: done\n", encoding="utf-8")
        failed = self.root / "check-phase-practice-2-tester.md"
        failed.write_text(log.read_text(encoding="utf-8").replace("Build: passed", "Build: failed"), encoding="utf-8")
        self.put_on_server(
            [
                dict(practice_task("P.1", "done"), tester_log=str(log)),
                dict(practice_task("P.2", "done"), tester_log=str(log)),
                task("KP", "test", deps=["P.1", "P.2"], phase="practice", owner="developer-1"),
            ],
            modes={"practice": "phase"},
        )
        self.assert_code(EXIT_NOT_ALLOWED, self.developer1, "done", "KP", "--tester-log", str(failed))
        self.assert_code(EXIT_OK, self.developer1, "done", "KP", "--tester-log", str(log))
        self.assertEqual("done", self.server_tasks()["KP"]["status"])

    def test_in_the_mode_task_the_log_of_a_phase_does_not_close_a_checkpoint(self):
        log = self.root / "check-phase-practice-1-tester.md"
        log.write_text("Build: passed\nReason P.1: ok\nVerdict P.1: done\nPhase verdict: done\n", encoding="utf-8")
        self.put_on_server(
            [dict(practice_task("P.1", "done"), tester_log=str(log)),
             task("KP", "test", deps=["P.1"], phase="practice", owner="developer-1")],
            modes={"practice": "task"},
        )
        self.mode = "task"
        self.assert_code(EXIT_NOT_ALLOWED, self.developer1, "done", "KP", "--tester-log", str(log))

    def test_done_needs_the_dependencies_done(self):
        log = self.root / "tester.log"
        log.write_text("Verdict: done\n", encoding="utf-8")
        self.put_on_server(
            [
                practice_task("P.1", "test", owner="developer-1"),
                practice_task("P.2", "test", deps=["P.1"], owner="developer-2"),
            ]
        )
        self.assert_code(EXIT_NOT_ALLOWED, self.developer1, "done", "P.2", "--tester-log", str(log))
        self.assert_code(EXIT_OK, self.developer1, "done", "P.1", "--tester-log", str(log))
        self.assert_code(EXIT_OK, self.developer1, "done", "P.2", "--tester-log", str(log))

    def test_the_first_claim_writes_the_mode_and_another_mode_is_refused(self):
        self.put_on_server([practice_task("P.1"), practice_task("P.2")])
        self.assert_code(EXIT_OK, self.developer1, "claim", "P.1", "--owner", "developer-1")
        self.assertEqual({"practice": "phase"}, self.server_modes())
        self.mode = None
        _, errors = self.assert_code(EXIT_USAGE, self.developer2, "claim", "P.2", "--owner", "developer-2")
        self.assertIn("does not change in the middle of a phase", errors)
        self.assertEqual("todo", self.server_tasks()["P.2"]["status"])

    def test_a_finished_phase_lets_the_next_one_run_in_another_mode(self):
        self.put_on_server(
            [practice_task("P.1", "done"), task("1.1", phase="1")], modes={"practice": "phase"}
        )
        self.mode = "task"
        output, _ = self.assert_code(EXIT_OK, self.developer1, "next")
        self.assertEqual(["1.1"], output.split())

    def test_reset_forgets_the_mode_of_the_phase(self):
        self.put_on_server([practice_task("P.1", "in_progress", owner="developer-1")], modes={"practice": "phase"})
        self.mode = "task"
        self.assert_code(EXIT_OK, self.developer1, "reset", "--phase", "practice")
        self.assertEqual({}, self.server_modes())


class RejectTest(ServerTest):
    def test_reject_returns_the_task_and_the_second_one_blocks_it(self):
        self.put_on_server([practice_task("P.1", "test", owner="developer-1")])
        output, _ = self.assert_code(EXIT_OK, self.developer1, "reject", "P.1", "--reason", "trap")
        self.assertIn("rejected P.1: todo", output)
        returned = self.server_tasks()["P.1"]
        self.assertEqual(("todo", 1, "trap", None), (returned["status"], returned["attempts"], returned["reason"], returned["owner"]))

        self.assert_code(EXIT_OK, self.developer1, "claim", "P.1", "--owner", "developer-2")
        self.assert_code(EXIT_OK, self.developer1, "test", "P.1", "--owner", "developer-2")
        output, _ = self.assert_code(EXIT_OK, self.developer1, "reject", "P.1", "--reason", "trap again")
        self.assertIn("rejected P.1: blocked", output)
        self.assertIn("P.1 (PRJ-P1) - trap again; failed attempts: 2", self.problems.read_text(encoding="utf-8"))

    def test_with_three_attempts_per_task_the_third_reject_blocks_it(self):
        self.switches = {"TASKS_ATTEMPTS_PER_TASK": "3"}
        self.put_on_server([practice_task("P.1", "test", owner="developer-1")])
        for take in (1, 2, 3):
            if take > 1:
                self.assert_code(EXIT_OK, self.developer1, "claim", "P.1", "--owner", "developer-2")
                self.assert_code(EXIT_OK, self.developer1, "test", "P.1", "--owner", "developer-2")
            output, _ = self.assert_code(EXIT_OK, self.developer1, "reject", "P.1", "--reason", f"trap {take}")
            self.assertIn("rejected P.1: " + ("blocked" if take == 3 else "todo"), output)
        self.assertIn("trap 3; failed attempts: 3", self.problems.read_text(encoding="utf-8"))

    def test_a_wrong_number_of_attempts_stops_the_script_before_any_change(self):
        for value in ("0", "ten", "12"):
            with self.subTest(value=value):
                self.switches = {"TASKS_ATTEMPTS_PER_TASK": value}
                commits = self.server_commits()
                _, errors = self.assert_code(EXIT_USAGE, self.developer1, "claim", "O.2", "--owner", "developer-1")
                self.assertIn(f"TASKS_ATTEMPTS_PER_TASK={value}: allowed only a whole number from 1 to 9", errors)
                self.assertEqual(commits, self.server_commits())


class TimesTest(ServerTest):
    def test_times_lists_each_task_and_the_whole_run(self):
        first = task("P.1", "done", phase="practice")
        first.update(started="2026-12-22T10:00:00Z", finished="2026-12-22T10:30:00Z")
        second = task("P.2", "done", phase="practice")
        second.update(started="2026-12-22T10:10:00Z", finished="2026-12-22T11:00:00Z")
        waiting = task("P.3", phase="practice")
        self.put_on_server([first, second, waiting, task("O.1", "done")])
        git(self.developer1, "pull", "--quiet")
        output, _ = self.assert_code(EXIT_OK, self.developer1, "times", "--phase", "practice")
        lines = [line.split("\t") for line in output.splitlines()]
        self.assertEqual(["P.1", "done", "2026-12-22T10:00:00Z", "2026-12-22T10:30:00Z", "30"], lines[0])
        self.assertEqual(["P.3", "todo", "-", "-", "-"], lines[2])
        self.assertEqual(["run", "2026-12-22T10:00:00Z", "2026-12-22T11:00:00Z", "60"], lines[3])


class SafetyTest(ServerTest):
    @with_real_git
    def test_a_server_that_is_not_a_local_folder_is_refused(self):
        for url in ("https://example.invalid/plan.git", "https://github.com/example/plan.git", "file:///tmp/plan.git"):
            with self.subTest(url=url):
                git(self.developer1, "remote", "set-url", "origin", url)
                commits = self.server_commits()
                _, errors = self.assert_code(EXIT_FAILED, self.developer1, "claim", "O.2", "--owner", "developer-1")
                self.assertIn("only a git repository in a local folder", errors)
                self.assertEqual(commits, self.server_commits())

    def test_a_changing_command_needs_its_clone_named(self):
        self.assert_code(EXIT_USAGE, None, "claim", "O.2", "--owner", "developer-1")
        self.assert_code(EXIT_USAGE, None, "next")

    @with_real_git
    def test_a_clone_with_changed_files_is_refused(self):
        (self.developer1 / "notes.txt").write_text("work of a person\n", encoding="utf-8")
        self.assert_code(EXIT_FAILED, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.assertTrue((self.developer1 / "notes.txt").is_file())

    @with_real_git
    def test_a_clone_with_own_commits_is_refused(self):
        (self.developer1 / "notes.txt").write_text("work of a person\n", encoding="utf-8")
        git(self.developer1, "add", "notes.txt")
        git(self.developer1, "commit", "--quiet", "-m", "Notes")
        self.assert_code(EXIT_FAILED, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.assertEqual("Notes", git(self.developer1, "log", "-1", "--format=%s").strip())

    def test_files_meet_by_path_and_by_folder(self):
        status = load_status_module()
        self.assertTrue(status.names_meet("src/a.cpp", "src/a.cpp"))
        self.assertTrue(status.names_meet("src/", "src/a.cpp"))
        self.assertTrue(status.names_meet("src/server.h/.cpp", "src/server.h"))
        self.assertFalse(status.names_meet("src/a.cpp", "src/ab.cpp"))
        self.assertTrue(status.tasks_meet({"files": []}, {"files": ["x"]}))

    def test_shared_documents_do_not_keep_two_tasks_apart(self):
        status = load_status_module()
        shared = ["CHANGELOG.md", "docs/ui.md"]
        page = {"files": ["frontend/app.js", "docs/ui.md", "CHANGELOG.md"]}
        service = {"files": ["src/http/", "docs/ui.md", "CHANGELOG.md"]}
        self.assertTrue(status.tasks_meet(page, service), "without the list every shared file counts")
        self.assertFalse(status.tasks_meet(page, service, shared))
        self.assertTrue(status.tasks_meet(page, {"files": ["frontend/app.js"]}, shared), "code still counts")
        self.assertFalse(status.tasks_meet(page, {"files": ["docs/"]}, shared), "only a shared document in the folder")
        build = {"files": ["docs/build-and-run.md", "docs/ui.md"]}
        self.assertTrue(status.tasks_meet(build, {"files": ["docs/"]}, shared), "a folder holds other documents")
        self.assertTrue(status.tasks_meet({"files": []}, page, shared), "a task without files runs alone")

    def test_tasks_md_names_the_shared_documents(self):
        status = load_status_module()
        path = self.root / "tasks.md"
        path.write_text(
            "# Tasks\n\n**Shared documents.** `CHANGELOG.md` and\n`docs/ui.md`, each task in its section.\n\n"
            "### Task 1.2. Subtract\n\n**Files.** `src/a.cpp`\n",
            encoding="utf-8",
        )
        self.assertEqual(["CHANGELOG.md", "docs/ui.md"], status.shared_documents(path))
        self.assertEqual([], status.shared_documents(self.root / "missing.md"))


class ResetTest(ServerTest):
    def test_reset_puts_the_practice_phase_back_to_the_start(self):
        done = task("P.1", "done", phase="practice")
        done.update(started="2026-12-22T00:00:00Z", finished="2026-12-22T00:10:00Z", tester_log="out/runs/x/tester.log")
        failed = task("P.2", "test", owner="developer-2", attempts=1, phase="practice")
        failed.update(reason="trap", workspace="task/P.2", taken="2026-12-22T00:05:00Z")
        self.put_on_server(START_TASKS + [done, failed])
        self.assert_code(EXIT_OK, self.developer2, "reset", "--phase", "practice")
        tasks = self.server_tasks()
        for task_id in ("P.1", "P.2"):
            for field in ("owner", "workspace", "taken", "started", "finished", "tester_log", "reason"):
                self.assertIsNone(tasks[task_id][field], f"{task_id} {field}")
            self.assertEqual(("todo", 0), (tasks[task_id]["status"], tasks[task_id]["attempts"]))
        self.assertEqual(1, tasks["P.2"]["takes"], "the count of takes goes on after a reset")
        self.assertEqual("done", tasks["O.1"]["status"])
        self.assertEqual("test", tasks["O.9"]["status"])

    def test_reset_of_another_phase_needs_force(self):
        before = self.server_commits()
        _, errors = self.assert_code(EXIT_USAGE, self.developer1, "reset", "--phase", "orchestrator")
        self.assertIn("--force", errors)
        self.assertEqual(before, self.server_commits())
        self.assert_code(EXIT_OK, self.developer1, "reset", "--phase", "orchestrator", "--force")
        tasks = self.server_tasks()
        self.assertEqual("todo", tasks["O.1"]["status"])
        self.assertIsNone(tasks["O.9"]["owner"])


# The problems file of the run, with its reports.
PROBLEMS_FILE = f"docs/results/{BRANCH}/problems.md"


class ProblemsFileTest(ServerTest):
    """The problems file by default: in the clone, committed and pushed with
    the status change, with what waits for a person above the minor findings."""

    def environment(self):
        environment = script_environment(None, self.mode, self.switches)
        environment.pop("TASKS_PROBLEMS_FILE")
        return environment

    def server_problems(self):
        return git(self.server, "show", f"{BRANCH}:{PROBLEMS_FILE}")

    def put_problems_on_server(self, text):
        helper = self.clone("helper-problems")
        path = helper / PROBLEMS_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        git(helper, "add", PROBLEMS_FILE)
        git(helper, "commit", "--quiet", "-m", "Problems")
        git(helper, "push", "--quiet", "origin", BRANCH)

    @with_real_git
    def test_a_blocked_task_goes_into_the_same_commit_as_its_status(self):
        commits = self.server_commits()
        self.assert_code(EXIT_OK, self.developer1, "block", "O.3", "--reason", "needs a decision")
        self.assertEqual(commits + 1, self.server_commits())
        changed = git(self.server, "show", "--name-only", "--format=", BRANCH).split()
        self.assertEqual(sorted([STATUS_FILE, PROBLEMS_FILE]), sorted(changed))
        self.assertIn("O.3 (PRJ-O3) - needs a decision", self.server_problems())
        self.assertEqual("", git(self.developer1, "status", "--porcelain").strip())

    def test_a_blocked_task_goes_above_the_minor_findings(self):
        self.put_problems_on_server(
            "# Problems of the run\n\nTasks that stopped and wait for a person.\n\n"
            "- an earlier problem\n\n## Later (minor findings)\n\n- a minor finding\n"
        )
        self.assert_code(EXIT_OK, self.developer1, "block", "O.3", "--reason", "needs a decision")
        text = self.server_problems()
        self.assertLess(text.index("an earlier problem"), text.index("O.3 (PRJ-O3)"))
        self.assertLess(text.index("O.3 (PRJ-O3)"), text.index("## Later"))
        self.assertLess(text.index("## Later"), text.index("a minor finding"))

    def test_problem_adds_a_line_at_the_top_or_under_later(self):
        tasks = self.server_tasks()
        self.assert_code(EXIT_OK, self.developer1, "problem", "O.2", "--text", "slow: 25 min of 10")
        self.assert_code(EXIT_OK, self.developer2, "problem", "O.2", "--text", "comment style", "--later")
        text = self.server_problems()
        self.assertLess(text.index("O.2 (PRJ-O2) - slow: 25 min of 10"), text.index("## Later (minor findings)"))
        self.assertLess(text.index("## Later (minor findings)"), text.index("O.2 (PRJ-O2) - comment style"))
        self.assertEqual(tasks, self.server_tasks())
        self.assertEqual("PRJ-O2: Status - O.2 minor finding", git(self.server, "log", "-1", "--format=%s", BRANCH).strip())
        self.assert_code(EXIT_USAGE, self.developer1, "problem", "O.42", "--text", "no such task")

    def test_several_lines_of_a_problem_go_in_one_commit(self):
        commits = git(self.server, "rev-list", "--count", BRANCH).strip()
        self.assert_code(
            EXIT_OK, self.developer1, "problem", "O.2", "--text", "first finding", "--text", "second finding", "--later"
        )
        text = self.server_problems()
        self.assertLess(text.index("## Later (minor findings)"), text.index("O.2 (PRJ-O2) - first finding"))
        self.assertLess(text.index("O.2 (PRJ-O2) - first finding"), text.index("O.2 (PRJ-O2) - second finding"))
        self.assertEqual(int(commits) + 1, int(git(self.server, "rev-list", "--count", BRANCH).strip()))
        self.assertEqual("PRJ-O2: Status - O.2 2 minor findings", git(self.server, "log", "-1", "--format=%s", BRANCH).strip())

    def test_lines_without_a_file_make_its_header(self):
        status = load_status_module()
        path = self.root / "fresh" / "problems.md"
        status.add_problem_lines(path, ["- minor"], later=True)
        status.add_problem_lines(path, ["- top"])
        text = path.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Problems of the run"))
        self.assertLess(text.index("- top"), text.index("## Later"))
        self.assertLess(text.index("## Later"), text.index("- minor"))


class ProblemsPlaceTest(unittest.TestCase):
    """Where the problems file of a run is: with the reports of the run."""

    def setUp(self):
        self.status = load_status_module()
        self.repo = Path(tempfile.mkdtemp(prefix="orch-problems-"))
        self.addCleanup(remove_tree, self.repo)
        git(self.repo, "init", "--quiet", "--initial-branch=calculator")
        configure(self.repo)
        (self.repo / "docs" / "tasks").mkdir(parents=True)
        (self.repo / "docs" / "tasks" / "tasks.md").write_text("# Tasks\n", encoding="utf-8")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "--quiet", "-m", "Start")

    def test_the_file_is_with_the_reports_of_the_run_of_the_branch(self):
        self.assertEqual(self.repo / "docs" / "results" / "calculator" / "problems.md",
                         self.status.problems_in(self.repo))

    def test_the_folder_of_the_reports_of_the_plan_itself_counts(self):
        (self.repo / "orchestrator.json").write_text('{"results": "reports"}\n', encoding="utf-8")
        self.assertEqual(self.repo / "reports" / "calculator" / "problems.md", self.status.problems_in(self.repo))

    def test_on_no_branch_the_file_is_not_looked_for_elsewhere(self):
        git(self.repo, "checkout", "--quiet", "--detach")
        with self.assertRaises(self.status.StatusError) as raised:
            self.status.problems_in(self.repo)
        self.assertIn("is on no branch", str(raised.exception))


# ---------------------------------------------------------------------------
# Tasks known by the hash of their text.

# Tasks in a free form, with no headings of cards: a marker of a backlog
# with a space, a marker that is a Jira key, and a card of the planning
# documents without a Jira key. Lines, from 1: PBI 234 is 3-6, PRJ-67 is
# 8-11, 1.4 is 13-17.
FREE_TASKS_MD = textwrap.dedent(
    """\
    # Plan

    PBI 234: Mechanical checks

    What to do: add the checks.
    Done when: the checks run.

    PRJ-67: UTF-8 text at Windows boundaries

    What to do: keep the letters.
    Done when: no letter breaks.

    ### Task 1.4. Without a key

    *Phase 1 \u00b7 Sum \u00b7 depends on: PBI 234, PRJ-67 \u00b7 next: none*

    Done when: it works.
    """
)
FREE_INDEX = {"tasks": [
    {"file": "tasks.md", "marker": "PBI 234", "start": 3, "end": 6},
    {"file": "tasks.md", "marker": "PRJ-67", "start": 8, "end": 11},
    {"file": "tasks.md", "marker": "1.4", "start": 13, "end": 17},
]}


class TaskHashTest(unittest.TestCase):
    """The hash of the text of a task is the same whatever the line ends."""

    def setUp(self):
        self.status = load_status_module()
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def hashes(self, raw):
        path = self.folder / "tasks.md"
        path.write_bytes(raw)
        return [entry["hash"] for entry in self.status.check_index(path, FREE_INDEX)["tasks"]]

    def test_lf_crlf_and_a_byte_order_mark_give_one_hash(self):
        text = FREE_TASKS_MD.encode("utf-8")
        with_lf = self.hashes(text)
        self.assertEqual(with_lf, self.hashes(text.replace(b"\n", b"\r\n")))
        self.assertEqual(with_lf, self.hashes(b"\xef\xbb\xbf" + text.replace(b"\n", b"\r\n")))
        self.assertEqual(with_lf, self.hashes(text.replace(b"\n", b"  \n")))
        self.assertEqual(3, len(set(with_lf)))

    def test_a_change_of_one_task_changes_only_its_hash(self):
        before = self.hashes(FREE_TASKS_MD.encode("utf-8"))
        after = self.hashes(FREE_TASKS_MD.replace("no letter breaks", "no letter ever breaks").encode("utf-8"))
        self.assertEqual(before[0], after[0])
        self.assertNotEqual(before[1], after[1])
        self.assertEqual(before[2], after[2])

    def test_the_hash_is_sha_256_of_the_text_in_one_form(self):
        text = "\n".join(FREE_TASKS_MD.splitlines()[2:7]).strip()
        expected = hashlib.sha256(text.encode("utf-8")).hexdigest()
        self.assertEqual(expected, self.hashes(FREE_TASKS_MD.encode("utf-8"))[0])

    def test_a_marker_with_other_characters_gets_a_safe_name_of_its_own(self):
        self.assertEqual("1.2", self.status.slug("1.2"))
        self.assertEqual("PRJ-66", self.status.slug("PRJ-66"))
        name = self.status.slug("PBI 234")
        self.assertRegex(name, r"^PBI-234-[0-9a-f]{6}$")
        self.assertNotEqual(name, self.status.slug("PBI-234"))
        self.assertEqual(name, self.status.slug("PBI 234"))

    def test_dependencies_are_found_by_the_markers_of_the_cards(self):
        known = ["PBI 234", "PBI 23", "PRJ-67", "1", "1.2"]
        self.assertEqual(["PBI 234", "PRJ-67"], self.status.parse_task_ids("PBI 234, PRJ-67 (done in phase 1)", known))
        self.assertEqual(["1.2"], self.status.parse_task_ids("1.2", known))
        self.assertEqual(["1.2", "1.3"], self.status.parse_task_ids("1.2-1.3", known))


class IndexTest(ServerTest):
    """The index of the tasks and the tasks of the status file by hash."""

    def setUp(self):
        super().setUp()
        helper = self.clone("free")
        (helper / "docs" / "tasks" / "tasks.md").write_text(FREE_TASKS_MD, encoding="utf-8")
        (helper / "docs" / "tasks" / "phase-practice.md").unlink()
        (helper / STATUS_FILE).unlink()
        git(helper, "commit", "--quiet", "-am", "Free tasks")
        git(helper, "push", "--quiet", "origin", BRANCH)
        git(self.developer1, "pull", "--quiet")
        self.index_file = self.root / "index.json"

    def index(self, entries=FREE_INDEX, code=EXIT_OK):
        self.index_file.write_text(json.dumps(entries), encoding="utf-8")
        return self.assert_code(code, self.developer1, "index", "--from", str(self.index_file), "--commit")

    def server_file(self):
        return json.loads(git(self.server, "show", f"{BRANCH}:{STATUS_FILE}"))

    def edit_tasks(self, old, new):
        path = self.developer1 / "docs" / "tasks" / "tasks.md"
        git(self.developer1, "pull", "--quiet")
        path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
        git(self.developer1, "commit", "--quiet", "-am", "Edit a task")
        git(self.developer1, "push", "--quiet", "origin", BRANCH)

    def accept(self, task_id):
        self.assert_code(EXIT_OK, self.developer1, "claim", task_id, "--owner", "developer-1")
        self.assert_code(EXIT_OK, self.developer1, "test", task_id, "--owner", "developer-1")
        log = self.root / f"{task_id}-tester.md"
        log.write_text("Build: passed\nReason: all items hold\nVerdict: done\n", encoding="utf-8")
        self.assert_code(EXIT_OK, self.developer1, "done", task_id, "--tester-log", str(log))

    def test_tasks_without_a_key_and_with_any_marker_are_found_and_kept_by_hash(self):
        output, _ = self.index()
        self.assertIn("3 tasks: PBI 234, PRJ-67, 1.4", output)
        self.assert_code(EXIT_OK, self.developer1, "init", "--phase", "1", "--commit")
        data = self.server_file()
        self.assertEqual(3, data["version"])
        reviews = [key for key, item in data["tasks"].items() if item["id"] == "K1"]
        self.assertEqual([entry["hash"] for entry in data["index"]["tasks"]],
                         [key for key in data["tasks"] if key not in reviews], "and the review card of phase 1")
        self.assertEqual(1, len(reviews))
        tasks = {item["id"]: item for item in file_tasks(data)}
        self.assertEqual((None, None, None), tuple(tasks[marker]["key"] for marker in ("PBI 234", "PRJ-67", "1.4")))
        self.assertEqual(["PBI 234", "PRJ-67"], tasks["1.4"]["deps"])
        output, _ = self.assert_code(EXIT_OK, self.developer1, "ready")
        self.assertIn(self.load_slug("PBI 234"), output.split())

    def load_slug(self, marker):
        return load_status_module().slug(marker)

    def test_a_task_without_a_key_is_named_without_a_key(self):
        self.index()
        self.assert_code(EXIT_OK, self.developer1, "init", "--phase", "1", "--commit")
        self.assert_code(EXIT_OK, self.developer1, "claim", self.load_slug("PBI 234"), "--owner", "developer-1")
        self.assertEqual("Status - PBI 234 claimed by developer-1", git(self.server, "log", "-1", "--format=%s", BRANCH).strip())
        self.assert_code(EXIT_OK, self.developer1, "claim", "PRJ-67", "--owner", "developer-1")
        self.assertEqual("Status - PRJ-67 claimed by developer-1",
                         git(self.server, "log", "-1", "--format=%s", BRANCH).strip())
        self.assert_code(EXIT_OK, self.developer1, "block", "PBI 234", "--reason", "needs a person")
        problems = self.problems.read_text(encoding="utf-8")
        self.assertRegex(problems, r"- \S+Z - PBI 234 - needs a person")

    def test_a_restart_without_changes_keeps_every_status(self):
        self.index()
        self.assert_code(EXIT_OK, self.developer1, "init", "--all", "--commit")
        self.accept("PRJ-67")
        output, _ = self.assert_code(EXIT_OK, self.developer1, "index", "--check")
        self.assertEqual("fresh", output.strip())
        commits = self.server_commits()
        self.index()
        self.assert_code(EXIT_OK, self.developer1, "init", "--all", "--commit")
        self.assertEqual(commits, self.server_commits())
        self.assertEqual("done", self.server_tasks()["PRJ-67"]["status"])

    def test_a_changed_task_is_new_and_its_old_entry_is_stale(self):
        self.index()
        self.assert_code(EXIT_OK, self.developer1, "init", "--phase", "1", "--commit")
        self.accept("PRJ-67")
        self.accept(self.load_slug("PBI 234"))
        old_hash = next(key for key, item in self.server_file()["tasks"].items() if item["id"] == "PRJ-67")
        self.edit_tasks("no letter breaks", "no letter ever breaks")
        output, _ = self.assert_code(EXIT_OK, self.developer1, "index", "--check")
        self.assertEqual("changed", output.strip())
        code, _, errors = self.run_script(self.developer1, "init", "--all", "--commit")
        self.assertEqual(EXIT_USAGE, code)
        self.assertIn("changed since they were read", errors)
        output, _ = self.index()
        self.assertIn("stale, their text changed or is gone: PRJ-67", output)
        self.assert_code(EXIT_OK, self.developer1, "init", "--all", "--commit")
        data = self.server_file()
        self.assertEqual(["PRJ-67"], [item["id"] for item in file_tasks(data, "stale")])
        self.assertEqual("done", data["stale"][old_hash]["status"])
        tasks = self.server_tasks()
        self.assertEqual(("done", "todo", "todo"), tuple(tasks[marker]["status"] for marker in ("PBI 234", "PRJ-67", "1.4")))
        self.edit_tasks("no letter ever breaks", "no letter breaks")
        output, _ = self.index()
        self.assertIn("back with their status: PRJ-67", output)
        self.assertEqual("done", self.server_tasks()["PRJ-67"]["status"])

    def test_an_end_past_the_last_line_and_a_fenced_answer_are_read(self):
        index = {"tasks": [dict(entry) for entry in FREE_INDEX["tasks"]]}
        index["tasks"][-1]["end"] = 18
        self.index_file.write_text("```json\n" + json.dumps(index) + "\n```\n", encoding="utf-8")
        self.assert_code(EXIT_OK, self.developer1, "index", "--from", str(self.index_file), "--commit")
        self.assertEqual(17, self.server_file()["index"]["tasks"][-1]["end"])

    def test_a_wrong_index_names_every_problem_and_changes_nothing(self):
        commits = self.server_commits()
        wrong = {"tasks": [
            {"file": "tasks.md", "marker": "PBI 234", "start": 3, "end": 9},
            {"file": "tasks.md", "marker": "PRJ-67", "start": 8, "end": 11},
            {"file": "tasks.md", "marker": "1.5", "start": 13, "end": 17},
            {"file": "tasks.md", "marker": "1.4", "start": 13, "end": 99},
            {"file": "other.md", "marker": "2.1", "start": 1, "end": 2},
        ]}
        _, errors = self.index(wrong, EXIT_USAGE)
        self.assertIn("tasks PBI 234 and PRJ-67 overlap", errors)
        self.assertIn("1.5", errors)
        self.assertIn("the marker is not written", errors)
        self.assertIn("are not lines of tasks.md", errors)
        self.assertIn("other.md is not a file of the tasks", errors)
        twice = {"tasks": [dict(FREE_INDEX["tasks"][0]), dict(FREE_INDEX["tasks"][1], marker="PBI 234")]}
        _, errors = self.index(twice, EXIT_USAGE)
        self.assertIn("the marker is not written", errors)
        self.assertEqual(commits, self.server_commits())

    def test_two_tasks_with_one_marker_are_refused(self):
        self.edit_tasks("PRJ-67: UTF-8", "PBI 234: UTF-8")
        twice = {"tasks": [dict(FREE_INDEX["tasks"][0]), dict(FREE_INDEX["tasks"][1], marker="PBI 234")]}
        _, errors = self.index(twice, EXIT_USAGE)
        self.assertIn("tasks PBI 234, PBI 234 have one marker", errors)

    def test_card_prints_where_the_text_of_a_task_is(self):
        self.index()
        output, _ = self.assert_code(EXIT_OK, self.developer1, "card", self.load_slug("PBI 234"))
        first, _, text = output.partition("\n")
        self.assertTrue(first.endswith("docs/tasks/tasks.md 3-6"), first)
        self.assertTrue(text.startswith("PBI 234: Mechanical checks"))


# ---------------------------------------------------------------------------
# Phases known by their hash.

# A phase with a checkpoint, with a description of its own, and a task
# without a phase. Lines, from 1: 1.1 is 3-7, K1 is 9-13, "Notes" is 15-17.
PHASE_TASKS_MD = textwrap.dedent(
    """\
    # Plan

    ### Task 1.1. Add

    *Phase 1 \u00b7 Add \u00b7 depends on: none*

    Done when: the sum is right.

    ### Checkpoint K1

    *Phase 1 \u00b7 Checkpoint*

    Done when: the whole phase holds.

    Notes: write the notes down.

    Done when: the notes are there.
    """
)
PHASE_1_MD = "# Phase 1. Sums\n\nEnd: every sum holds.\n"
PHASE_INDEX = {"tasks": [
    {"file": "tasks.md", "marker": "1.1", "start": 3, "end": 7},
    {"file": "tasks.md", "marker": "K1", "start": 9, "end": 13},
    {"file": "tasks.md", "marker": "Notes", "start": 15, "end": 17},
]}


class PhaseHashTest(unittest.TestCase):
    """The hash of a phase: its description and the hashes of its tasks."""

    def setUp(self):
        self.status = load_status_module()
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        (self.folder / "tasks.md").write_text(PHASE_TASKS_MD, encoding="utf-8")
        (self.folder / "phase-1.md").write_text(PHASE_1_MD, encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def cards(self):
        tasks_file = self.folder / "tasks.md"
        return self.status.read_cards(tasks_file, self.status.check_index(tasks_file, PHASE_INDEX))

    def test_the_hash_of_a_phase_follows_its_description_and_its_tasks(self):
        hash_of = self.status.phase_hash
        first = hash_of(self.folder, "1", ["b", "a"])
        self.assertEqual(first, hash_of(self.folder, "1", ["a", "b"]))
        self.assertNotEqual(first, hash_of(self.folder, "1", ["a", "c"]))
        self.assertNotEqual(first, hash_of(self.folder, "1", ["a"]))
        (self.folder / "phase-1.md").write_bytes(PHASE_1_MD.replace("\n", "\r\n").encode("utf-8"))
        self.assertEqual(first, hash_of(self.folder, "1", ["a", "b"]))
        (self.folder / "phase-1.md").write_text(PHASE_1_MD.replace("every sum", "every sum and product"), encoding="utf-8")
        self.assertNotEqual(first, hash_of(self.folder, "1", ["a", "b"]))

    def test_a_task_without_a_phase_stays_without_one_and_a_phase_marker_has_any_form(self):
        phases = {card["id"]: card["phase"] for card in self.cards()}
        self.assertEqual({"1.1": "1", "K1": "1", "Notes": self.status.NO_PHASE, "K-end": self.status.NO_PHASE}, phases)
        card = self.status.card_of_lines("A.7", ["A.7 Login", "", "*Phase MVP auth \u00b7 Login*"], "tasks.md", 1, 3)
        self.assertEqual("MVP auth", card["phase"])

    def test_a_phase_without_a_checkpoint_card_gets_a_review_card_and_the_next_phase_waits_for_it(self):
        text = PHASE_TASKS_MD.split("### Checkpoint K1")[0] + "### Task 2.1. Next\n\n*Phase 2 \u00b7 Next*\n"
        (self.folder / "tasks.md").write_text(text, encoding="utf-8")
        cards = self.status.read_cards(self.folder / "tasks.md")
        reviews = {card["id"]: card for card in cards if self.status.is_review(card)}
        self.assertEqual(["K1", "K2"], list(reviews))
        self.assertEqual(["1.1"], reviews["K1"]["deps"])
        self.assertIn("review of phase 1", "\n".join(self.status.review_lines(reviews["K1"])))
        data = {"tasks": [], "stale": []}
        self.status.sync_tasks(data, cards)
        data["tasks"] = [self.status.new_task(card) for card in cards]
        self.assertEqual(["1", "2"], data["phase_order"])
        ready = [task["id"] for task in self.status.ready_tasks(data)]
        self.assertEqual(["1.1"], ready, "2.1 waits for phase 1 and its review")
        data["tasks"][0]["status"] = "done"
        self.assertEqual(["K1"], [task["id"] for task in self.status.ready_tasks(data)])
        data["tasks"][1]["status"] = "done"
        self.assertEqual(["2.1"], [task["id"] for task in self.status.ready_tasks(data)])
        hashes = self.status.phase_hashes_of_cards(self.folder, cards)
        without = self.status.phase_hashes_of_cards(self.folder, [card for card in cards if not self.status.is_review(card)])
        self.assertEqual(without, hashes, "a review card is not in the hash of its phase")

    def test_without_the_switch_the_test_mode_is_phase_when_the_plan_has_a_phase(self):
        two = {"tasks": [{"phase": "1"}, {"phase": "2"}]}
        one = {"tasks": [{"phase": "1"}, {"phase": "1"}]}
        none = {"tasks": [{"phase": "none"}, {"phase": "none"}]}
        saved = {name: os.environ.get(name) for name in ("TASKS_RUN_BY_PHASES", "TASKS_TEST_EACH_TASK")}
        try:
            for name in saved:
                os.environ.pop(name, None)
            self.assertEqual("phase", self.status.requested_mode(two), "more than one phase: branches, mode phase")
            self.assertEqual("phase", self.status.requested_mode(one), "one phase: branches, mode phase")
            self.assertEqual("task", self.status.requested_mode(none), "no phase: no branches, mode task")
            os.environ["TASKS_RUN_BY_PHASES"] = "on"
            self.assertEqual("phase", self.status.requested_mode(none), "branches on: mode phase")
            os.environ["TASKS_TEST_EACH_TASK"] = "on"
            self.assertEqual("task", self.status.requested_mode(two), "a person may ask for task")
            os.environ["TASKS_RUN_BY_PHASES"] = "off"
            os.environ.pop("TASKS_TEST_EACH_TASK")
            self.assertEqual("task", self.status.requested_mode(two), "branches off: mode task")
        finally:
            for name, value in saved.items():
                os.environ.pop(name, None)
                if value is not None:
                    os.environ[name] = value

    def test_with_the_phase_branches_off_the_phases_get_one_review_at_the_end_and_the_tester_checks_each_task(self):
        text = PHASE_TASKS_MD.split("### Checkpoint K1")[0] + "### Task 2.1. Next\n\n*Phase 2 \u00b7 Next*\n"
        (self.folder / "tasks.md").write_text(text, encoding="utf-8")
        saved = {name: os.environ.get(name) for name in ("TASKS_RUN_BY_PHASES", "TASKS_TEST_EACH_TASK")}
        os.environ.update(TASKS_RUN_BY_PHASES="off", TASKS_TEST_EACH_TASK="off")
        try:
            cards = self.status.read_cards(self.folder / "tasks.md")
            reviews = [card for card in cards if self.status.is_review(card)]
            self.assertEqual(["K-end"], [card["id"] for card in reviews], "no review after each phase")
            self.assertEqual(["1.1", "2.1"], reviews[0]["deps"])
            self.assertEqual(self.status.NO_PHASE, reviews[0]["phase"])
            self.assertIn("all the tasks", "\n".join(self.status.review_lines(reviews[0])))
            self.assertEqual("task", self.status.requested_mode(), "off allows only the mode task")
            data = {"tasks": [], "stale": []}
            self.status.sync_tasks(data, cards)
            data["tasks"] = [self.status.new_task(card) for card in cards]
            self.assertEqual(["1.1"], [task["id"] for task in self.status.ready_tasks(data)])
            data["tasks"][0]["status"] = "done"
            self.assertEqual(["2.1"], [task["id"] for task in self.status.ready_tasks(data)], "no review between")
            data["tasks"][1]["status"] = "done"
            self.assertEqual(["K-end"], [task["id"] for task in self.status.ready_tasks(data)])
            (self.folder / "tasks.md").write_text(PHASE_TASKS_MD, encoding="utf-8")
            cards = self.status.read_cards(self.folder / "tasks.md", self.status.check_index(self.folder / "tasks.md",
                                                                                              PHASE_INDEX))
            by_id = {card["id"]: card for card in cards}
            self.assertFalse(self.status.is_review(by_id["K1"]), "a checkpoint card of a person stays")
            self.assertEqual(["Notes"], by_id["K-end"]["deps"], "the end review covers what no checkpoint covers")
        finally:
            for name, value in saved.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    def test_a_review_card_of_a_phase_finished_before_is_added_as_done(self):
        text = PHASE_TASKS_MD.split("### Checkpoint K1")[0]
        (self.folder / "tasks.md").write_text(text, encoding="utf-8")
        cards = self.status.read_cards(self.folder / "tasks.md")
        data = {"tasks": [self.status.new_task(cards[0], "done")], "stale": []}
        self.assertTrue(self.status.phase_finished_in_file(data, cards, "1"))
        added = self.status.tasks_to_add(data, cards, ["1"], set())
        self.assertEqual([("K1", "done")], [(card["id"], status) for card, status, _ in added])

    def test_files_and_dependencies_are_read_in_any_form_anywhere_in_the_task(self):
        files, deps = "\u0424\u0430\u0439\u043b\u044b", "\u0417\u0430\u0432\u0438\u0441\u0438\u0442 \u043e\u0442"
        forms = [
            [f"**{files}:** `a.py`, `b.py`", "", f"**{deps}:** 1.1"],
            [f"**{files}**: `a.py`", "`b.py`", "", f"{deps}: 1.1"],
            ["Some text first.", "", f"**{files}:**", "", "- `a.py`", "- `b.py`", "", f"- **{deps}.** 1.1"],
            [f"#### {files}", "", "- `a.py`", "", "- `b.py`", "", f"#### {deps}", "", "1.1"],
        ]
        for lines in forms:
            card = self.status.card_of_lines("1.2", ["### Task 1.2. Sum", "", *lines], "tasks.md", 1, 9)
            self.assertEqual(["a.py", "b.py"], card["files"], lines)
            self.assertEqual("1.1", "".join(self.status.parse_task_ids(card["deps_text"], ["1.1"])), lines)
        old = self.status.card_of_lines("1.2", ["### Task 1.2. Sum", "", "*Phase 1 \u00b7 Sum \u00b7 Depends: 1.1*"],
                                        "tasks.md", 1, 3)
        self.assertEqual(" 1.1", old["deps_text"], "the line in italics stays for the old cards")
        self.assertEqual([], self.status.card_of_lines("1.2", ["### 1.2", "", f"{files} of the project: `x`"],
                                                       "tasks.md", 1, 3)["files"], "a word in a sentence is no label")

    def test_a_changed_phase_opens_again_and_its_checkpoint_goes_back_to_todo(self):
        cards = self.cards()
        data = {"tasks": [self.status.new_task(card, "done") for card in cards], "stale": []}
        self.status.record_finished_phases(data, self.folder, cards)
        self.assertTrue(data["phases"]["1"]["checked"])
        self.assertEqual([], self.status.reopen_changed_phases(data, self.folder, cards))
        (self.folder / "phase-1.md").write_text(PHASE_1_MD + "\nAlso: the products.\n", encoding="utf-8")
        self.assertEqual([("1", True)], self.status.reopen_changed_phases(data, self.folder, cards))
        tasks = {task["id"]: task for task in data["tasks"]}
        self.assertEqual(("done", "todo", "done"), tuple(tasks[one]["status"] for one in ("1.1", "K1", "Notes")))
        self.assertEqual(self.status.PHASE_CHANGED_REASON, tasks["K1"]["reason"])
        self.assertFalse(data["phases"]["1"]["checked"])
        self.status.record_finished_phases(data, self.folder, cards)
        self.assertFalse(data["phases"]["1"]["checked"])

    def test_a_phase_without_a_checkpoint_is_noted_again_with_its_new_hash(self):
        cards = [card for card in self.cards() if card["id"] != "K1"]
        data = {"tasks": [self.status.new_task(card, "done") for card in cards], "stale": []}
        self.status.record_finished_phases(data, self.folder, cards)
        old = data["phases"]["1"]["hash"]
        (self.folder / "phase-1.md").write_text(PHASE_1_MD + "\nAlso: the products.\n", encoding="utf-8")
        self.assertEqual([("1", False)], self.status.reopen_changed_phases(data, self.folder, cards))
        self.status.record_finished_phases(data, self.folder, cards)
        self.assertTrue(data["phases"]["1"]["checked"])
        self.assertNotEqual(old, data["phases"]["1"]["hash"])


class PhaseReopenTest(ServerTest):
    """A phase changed after it was checked is checked again; the tasks
    that did not change keep their status."""

    def setUp(self):
        super().setUp()
        helper = self.clone("phased")
        folder = helper / "docs" / "tasks"
        (folder / "tasks.md").write_text(PHASE_TASKS_MD, encoding="utf-8")
        (folder / "phase-1.md").write_text(PHASE_1_MD, encoding="utf-8")
        (folder / "phase-practice.md").unlink()
        (helper / STATUS_FILE).unlink()
        git(helper, "add", "-A")
        git(helper, "commit", "--quiet", "-m", "Phased tasks")
        git(helper, "push", "--quiet", "origin", BRANCH)
        git(self.developer1, "pull", "--quiet")
        self.index_file = self.root / "index.json"
        self.index_file.write_text(json.dumps(PHASE_INDEX), encoding="utf-8")

    def index(self):
        return self.assert_code(EXIT_OK, self.developer1, "index", "--from", str(self.index_file), "--commit")[0]

    def accept(self, task_id):
        self.assert_code(EXIT_OK, self.developer1, "claim", task_id, "--owner", "developer-1")
        self.assert_code(EXIT_OK, self.developer1, "test", task_id, "--owner", "developer-1")
        log = self.root / f"{task_id}-tester.md"
        log.write_text("Build: passed\nReason: all items hold\nVerdict: done\n", encoding="utf-8")
        self.assert_code(EXIT_OK, self.developer1, "done", task_id, "--tester-log", str(log))

    def server_file(self):
        return json.loads(git(self.server, "show", f"{BRANCH}:{STATUS_FILE}"))

    def test_a_phase_changed_after_its_check_is_checked_again(self):
        self.index()
        self.assert_code(EXIT_OK, self.developer1, "init", "--phase", "1", "none", "--commit")
        self.assertEqual("none", self.server_tasks()["Notes"]["phase"])
        self.accept("1.1")
        self.accept("K1")
        phases = self.server_file()["phases"]
        self.assertTrue(phases["1"]["checked"])
        output, _ = self.assert_code(EXIT_OK, self.developer1, "phases")
        self.assertIn("1 finished", output)
        commits = self.server_commits()
        self.index()
        self.assert_code(EXIT_OK, self.developer1, "init", "--all", "--commit")
        self.assertEqual(commits, self.server_commits())
        git(self.developer1, "pull", "--quiet")
        path = self.developer1 / "docs" / "tasks" / "phase-1.md"
        path.write_text(PHASE_1_MD + "\nAlso: every product holds.\n", encoding="utf-8")
        git(self.developer1, "commit", "--quiet", "-am", "Change the phase")
        git(self.developer1, "push", "--quiet", "origin", BRANCH)
        output = self.index()
        self.assertIn("phase 1 changed after it was checked: its checkpoint is checked again", output)
        tasks = self.server_tasks()
        self.assertEqual(("done", "todo"), (tasks["1.1"]["status"], tasks["K1"]["status"]))
        self.assertFalse(self.server_file()["phases"]["1"]["checked"])
        output, _ = self.assert_code(EXIT_OK, self.developer1, "phases")
        self.assertIn("1 open", output)
        self.accept("K1")
        self.assertTrue(self.server_file()["phases"]["1"]["checked"])


if __name__ == "__main__":
    unittest.main()
