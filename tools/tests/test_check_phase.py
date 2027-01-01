"""Tests of the phase check: a finished phase passes; a task without a tester
log, a blocked task and a task in progress keep the phase open. The last two
tests use a server: one closes a checkpoint through the status script,
which runs the same check; the other reads the copy of the server.

The phase check only reads the status file, so its tests need no git: each
writes a status file into a fresh folder of the temporary folder of the
system (`tempfile` takes it from TEMP). The tests with a server build it
and clones, like the tests of the status script; the one that reads the
copy of the server runs the phase check as a separate process on real git,
the way agents and hooks call it.

Run from the repository root, without the bytecode cache:

    PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tools/orchestrator/tests -p "test_check_phase.py" -v
"""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_status import EXIT_NOT_ALLOWED, EXIT_OK, FORMAT_VERSION, ServerTest, script_environment, task, with_real_git

CHECK_SCRIPT = Path(__file__).resolve().parents[1] / "check_phase.py"
STATUS_FILE = Path("docs") / "results" / "status.json"

EXIT_FINISHED = 0
EXIT_NOT_FINISHED = 1


def done(task_id, tester_log, deps=()):
    """A task accepted by the tester, with its log."""
    accepted = task(task_id, "done", deps=deps)
    accepted["tester_log"] = str(tester_log)
    return accepted


class CheckPhaseTest(unittest.TestCase):
    """A planning folder with only the status file, and a tester log."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="orch-check-phase-"))
        self.addCleanup(shutil.rmtree, self.root)
        self.log = self.root / "tester.log"
        self.log.write_text("check | passed\nVerdict: done\n", encoding="utf-8")

    def write_status(self, tasks):
        path = self.root / STATUS_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"version": FORMAT_VERSION, "tasks": tasks}, indent=2) + "\n", encoding="utf-8")

    def check(self, phase="orchestrator"):
        """Run the check; returns (exit code, output)."""
        result = subprocess.run(
            [sys.executable, str(CHECK_SCRIPT), "--repo", str(self.root), phase],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=script_environment(),
            timeout=60,
        )
        return result.returncode, result.stdout + result.stderr

    def test_finished_phase_passes(self):
        # A task of another phase that is not started does not count.
        other_phase = task("1.1")
        other_phase["phase"] = "1"
        self.write_status([done("O.1", self.log), done("O.2", self.log, deps=["O.1"]), other_phase])
        code, output = self.check()
        self.assertEqual(EXIT_FINISHED, code, output)

    def test_task_without_a_tester_log_fails(self):
        self.write_status([done("O.1", self.log), task("O.2", "done"), done("O.3", self.root / "missing.log")])
        code, output = self.check()
        self.assertEqual(EXIT_NOT_FINISHED, code, output)
        self.assertIn("O.2 - done - no tester log", output)
        self.assertIn("O.3 - done - no tester log at", output)
        self.assertNotIn("O.1", output)

    def test_blocked_task_fails(self):
        blocked = task("O.2", "blocked")
        blocked["reason"] = "needs a decision"
        self.write_status([done("O.1", self.log), blocked])
        code, output = self.check()
        self.assertEqual(EXIT_NOT_FINISHED, code, output)
        self.assertIn("O.2 - blocked - blocked: needs a decision", output)

    def test_task_in_progress_fails(self):
        self.write_status([done("O.1", self.log), task("O.2", "in_progress", owner="developer-1"), task("O.3", "test")])
        code, output = self.check()
        self.assertEqual(EXIT_NOT_FINISHED, code, output)
        self.assertIn("O.2 - in_progress - in progress by developer-1", output)
        self.assertIn("O.3 - test - waits for the tester", output)


class CheckpointTest(ServerTest):
    def test_checkpoint_is_done_only_when_its_phase_is_finished(self):
        log = self.root / "tester.log"
        log.write_text("Verdict: done\n", encoding="utf-8")
        checkpoint = task("KO", "test", deps=["O.1"])
        self.put_on_server([done("O.1", log), task("O.2", "in_progress", owner="developer-1"), checkpoint])
        _, errors = self.assert_code(EXIT_NOT_ALLOWED, self.developer1, "done", "KO", "--tester-log", str(log))
        self.assertIn("O.2 - in_progress", errors)

        self.put_on_server([done("O.1", log), done("O.2", log), checkpoint])
        self.assert_code(EXIT_OK, self.developer1, "done", "KO", "--tester-log", str(log))
        self.assertEqual("done", self.server_tasks()["KO"]["status"])

    @with_real_git
    def test_server_copy_counts_with_the_server_option(self):
        log = self.root / "tester.log"
        log.write_text("Verdict: done\n", encoding="utf-8")
        self.put_on_server([done("O.1", log), done("O.2", log)])
        command = [sys.executable, str(CHECK_SCRIPT), "--repo", str(self.developer1), "orchestrator"]
        stale = subprocess.run(command, capture_output=True, env=script_environment(), timeout=60)
        fresh = subprocess.run(command + ["--server"], capture_output=True, env=script_environment(), timeout=60)
        self.assertEqual((EXIT_NOT_FINISHED, EXIT_FINISHED), (stale.returncode, fresh.returncode), fresh.stderr)


if __name__ == "__main__":
    unittest.main()
