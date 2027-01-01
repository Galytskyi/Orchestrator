"""Tests of wait_agent.py: the wait for the agents of a run ends as soon as
an agent ends, or its file is there, and only after the longest wait when
nothing ends.

Each test makes a fresh folder of the settings of the coding assistant in
the temporary folder of the system, gives it to the script as
CLAUDE_CONFIG_DIR and writes the journals of the agents there, the way the
coding assistant does. The waits are short (a fraction of a second), so the
tests run in the process, with the real clock. One test runs the script as
a separate process, the way the orchestrator calls it.

Run from the repository root, without the bytecode cache:

    PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tools/tests -p "test_wait_agent.py" -v
"""

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "wait_agent.py"


def load_script():
    """The script as a module, without the bytecode cache."""
    spec = importlib.util.spec_from_file_location("wait_agent", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(module)
    return module


wait_agent = load_script()

# The lines of a journal, in the shape the coding assistant writes them.
TOOL_CALL = {"type": "assistant", "message": {"stop_reason": "tool_use",
                                              "content": [{"type": "tool_use", "id": "t1", "name": "Bash"}]}}
TOOL_RESULT = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1"}]}}
FINAL_ANSWER = {"type": "assistant", "message": {"stop_reason": "end_turn",
                                                 "content": [{"type": "text", "text": "Done."}]}}


class WaitAgentTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="wait-agent-"))
        self.addCleanup(self.remove_folder)
        patcher = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.folder)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.subagents = self.folder / "projects" / "D--product" / "session-1" / "subagents"

    def remove_folder(self):
        import shutil
        shutil.rmtree(self.folder, ignore_errors=True)

    def write_journal(self, agent_id, entries, tail=""):
        """Write the journal of an agent; `tail` is text added after the
        last line, such as a line still being written."""
        self.subagents.mkdir(parents=True, exist_ok=True)
        text = "".join(json.dumps(entry) + "\n" for entry in entries) + tail
        (self.subagents / f"agent-{agent_id}.jsonl").write_text(text, encoding="utf-8")

    def run_wait(self, *arguments):
        """Run main() with the arguments; return the printed line, the exit
        code and the seconds the wait took."""
        output = io.StringIO()
        started = time.monotonic()
        with contextlib.redirect_stdout(output):
            code = wait_agent.main(list(arguments))
        return output.getvalue().strip(), code, time.monotonic() - started

    def test_an_agent_that_ended_wakes_at_once(self):
        self.write_journal("a1", [TOOL_CALL, TOOL_RESULT, FINAL_ANSWER])
        line, code, took = self.run_wait("a1", "--max", "5", "--step", "0.05")
        self.assertEqual("ended a1", line)
        self.assertEqual(0, code)
        self.assertLess(took, 1)

    def test_an_agent_at_work_waits_the_longest_wait(self):
        self.write_journal("a1", [TOOL_CALL, TOOL_RESULT])
        line, code, took = self.run_wait("a1", "--max", "0.3", "--step", "0.05")
        self.assertTrue(line.startswith("working a1"), line)
        self.assertEqual(0, code)
        self.assertGreaterEqual(took, 0.3)

    def test_the_end_of_an_agent_during_the_wait_wakes_it(self):
        self.write_journal("a1", [TOOL_CALL])
        timer = threading.Timer(0.2, self.write_journal, ("a1", [TOOL_CALL, TOOL_RESULT, FINAL_ANSWER]))
        timer.start()
        self.addCleanup(timer.cancel)
        line, _, took = self.run_wait("a1", "--max", "5", "--step", "0.05")
        self.assertEqual("ended a1", line)
        self.assertLess(took, 2)

    def test_a_file_that_appears_wakes_it(self):
        report = self.folder / "1.1-1-developer.md"
        timer = threading.Timer(0.2, report.write_text, ("report",))
        timer.start()
        self.addCleanup(timer.cancel)
        line, _, took = self.run_wait("a1", "--file", str(report), "--max", "5", "--step", "0.05")
        self.assertEqual(f"file {report}", line)
        self.assertLess(took, 2)

    def test_a_missing_journal_is_looked_for_again(self):
        line, code, _ = self.run_wait("a1", "--max", "0.2", "--step", "0.05")
        self.assertTrue(line.startswith("working a1"), line)
        self.assertEqual(0, code)
        timer = threading.Timer(0.2, self.write_journal, ("a2", [FINAL_ANSWER]))
        timer.start()
        self.addCleanup(timer.cancel)
        line, _, _ = self.run_wait("a2", "--max", "5", "--step", "0.05")
        self.assertEqual("ended a2", line)

    def test_a_half_written_last_line_is_skipped(self):
        self.write_journal("a1", [TOOL_CALL, TOOL_RESULT, FINAL_ANSWER], tail='{"type": "assis')
        self.assertTrue(wait_agent.journal_ended(self.subagents / "agent-a1.jsonl"))
        self.write_journal("a2", [TOOL_CALL], tail='{"type": "user", "mess')
        self.assertFalse(wait_agent.journal_ended(self.subagents / "agent-a2.jsonl"))

    def test_a_tool_result_after_an_answer_means_the_agent_works(self):
        self.write_journal("a1", [FINAL_ANSWER, TOOL_RESULT])
        self.assertFalse(wait_agent.journal_ended(self.subagents / "agent-a1.jsonl"))

    def test_lines_that_are_not_turns_do_not_hide_the_end(self):
        self.write_journal("a1", [TOOL_CALL, TOOL_RESULT, FINAL_ANSWER, {"type": "summary", "summary": "x"}])
        self.assertTrue(wait_agent.journal_ended(self.subagents / "agent-a1.jsonl"))

    def test_the_first_of_several_agents_that_ends_wakes_it(self):
        self.write_journal("dev", [TOOL_CALL])
        self.write_journal("cards", [TOOL_CALL, TOOL_RESULT, FINAL_ANSWER])
        line, _, _ = self.run_wait("dev", "cards", "--max", "5", "--step", "0.05")
        self.assertEqual("ended cards", line)

    def test_no_agent_and_no_file_is_a_usage_error(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stop:
            wait_agent.main([])
        self.assertEqual(2, stop.exception.code)

    def test_the_script_runs_as_a_process(self):
        self.write_journal("a1", [FINAL_ANSWER])
        environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        done = subprocess.run([sys.executable, str(SCRIPT), "a1", "--max", "2", "--step", "0.1"],
                              capture_output=True, text=True, env=environment, timeout=30)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual("ended a1", done.stdout.strip())


if __name__ == "__main__":
    unittest.main()
