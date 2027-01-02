"""Tests of the git guard: the part of the hook `run_guard.py pre-tool`
that checks the git commands of a shell command.

Each test gives the hook a shell command as the coding assistant sends it
and looks at the decision the hook prints: "deny", or nothing when the
command passes. The project folder of the hook is a new empty folder,
so no run goes on unless a test makes one. The hook runs in the process of
the test; one test runs it as a process, with the call as JSON on standard
input, the way the coding assistant does.
"""

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "run_guard.py"


def load_guard():
    sys.dont_write_bytecode = True
    specification = importlib.util.spec_from_file_location("run_guard", SCRIPT)
    guard = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(guard)
    return guard


GUARD = load_guard()


def hook_output(command, project=None):
    """What the hook prints on the shell command, as a dictionary, or None
    when it prints nothing. The hook runs with the given project folder, or
    a new empty one. A refusal of a file (code 2) fails the test."""
    call = {"tool_name": "Bash", "tool_input": {"command": command}}
    with tempfile.TemporaryDirectory() as empty:
        output = io.StringIO()
        with mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(project or empty)}), \
                contextlib.redirect_stdout(output):
            code = GUARD.pre_tool(call)
    if code != GUARD.EXIT_ALLOW:
        raise AssertionError(f"the hook refused {command!r} with code {code}")
    if not output.getvalue().strip():
        return None
    return json.loads(output.getvalue())["hookSpecificOutput"]


def decision(command, project=None):
    """The decision of the hook on the shell command, or None when it passes."""
    output = hook_output(command, project)
    return output["permissionDecision"] if output else None


def project_in_a_run(folder):
    """Make the folder a project where a run goes on: write its marker."""
    marker = Path(folder) / "out" / "run" / "active.json"
    marker.parent.mkdir(parents=True)
    marker.write_text("{}")
    return folder


class GitGuardTest(unittest.TestCase):

    def test_the_hook_as_a_process_reads_the_call_and_prints_its_decision(self):
        call = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -n -m 'x'"}})
        with tempfile.TemporaryDirectory() as empty:
            env = dict(os.environ, CLAUDE_PROJECT_DIR=empty, PYTHONDONTWRITEBYTECODE="1")
            result = subprocess.run([sys.executable, str(SCRIPT), "pre-tool"], input=call, capture_output=True,
                                    text=True, check=True, env=env)
        self.assertEqual("deny", json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"])

    def test_commit_without_the_hook_is_denied(self):
        self.assertEqual(decision("git commit -n -m 'x'"), "deny")
        self.assertEqual(decision("git commit --no-verify -m 'x'"), "deny")
        self.assertEqual(decision("git -C slot commit -n -m 'x'"), "deny")
        self.assertEqual(decision("cd slot && git commit -m 'x' -n"), "deny")

    def test_option_n_together_with_other_short_options_is_denied(self):
        for command in (
            "git commit -nm 'x'",
            "git commit -an",
            "git commit -anm 'x'",
            "git commit -nmx",
            "git -C slot commit -anm 'x'",
            'bash -c "git commit -an -m x"',
        ):
            self.assertEqual(decision(command), "deny", command)
        with tempfile.TemporaryDirectory() as project:
            project_in_a_run(project)
            self.assertEqual(decision("git commit -nm 'x'", project), "deny")
            self.assertEqual(decision("git commit -anm 'x'", project), "deny")

    def test_n_as_the_value_of_another_short_option_passes(self):
        # -mn is the message "n"; -uno is the untracked mode "no".
        self.assertIsNone(decision("git commit -mn"))
        self.assertIsNone(decision("git commit -am 'x'"))
        self.assertIsNone(decision("git commit -uno -m 'x'"))
        self.assertIsNone(decision("git commit -aF message.txt"))

    def test_option_n_of_another_command_passes(self):
        self.assertIsNone(decision("git commit -F message.txt && sed -n 1p notes.txt"))
        self.assertIsNone(decision("grep -n 'Task' tasks.md; git commit -m 'x'"))
        self.assertIsNone(decision("git log --oneline | grep -n 'Merge'"))
        self.assertIsNone(decision("git commit -m 'x'\nsed -n 2p log.txt"))

    def test_commit_without_the_hook_is_denied_during_a_run(self):
        with tempfile.TemporaryDirectory() as project:
            project_in_a_run(project)
            self.assertEqual(decision("git commit -n -m 'x'", project), "deny")
            self.assertEqual(decision("git commit --no-verify -m 'x'", project), "deny")

    def test_commit_without_the_hook_is_denied_in_quotes_and_in_any_folder(self):
        self.assertEqual(decision('bash -c "git commit -n -m x"'), "deny")
        self.assertEqual(decision("sh -c 'git commit --no-verify -m x'"), "deny")
        self.assertEqual(decision('git -C "E:/a folder" commit -n -m x'), "deny")
        self.assertEqual(decision("git commit\t-n -m x"), "deny")

    def test_a_setting_before_commit_is_denied(self):
        for command in (
            "git -c color.ui=never commit -m 'x'",
            "git -c core.hooksPath=/dev/null commit -m 'x'",
            "git -C slot -c user.name=a commit -m 'x'",
            "git --no-pager -c x=y commit -m 'x'",
            "git --config-env=core.hooksPath=HOOKS commit -m 'x'",
            "HOOKS=/dev/null git --config-env core.hooksPath=HOOKS commit -m 'x'",
            "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=user.name GIT_CONFIG_VALUE_0=a git commit -m 'x'",
            "export GIT_CONFIG_PARAMETERS=\"'user.name'='a'\"; git commit -m 'x'",
            'bash -c "git -c core.hooksPath=/dev/null commit -m x"',
        ):
            self.assertEqual(decision(command), "deny", command)

    def test_hooks_path_is_denied_with_any_command(self):
        for command in (
            "git -c core.hooksPath=/dev/null merge side",
            "git -c core.hooksPath=/dev/null push origin main",
            "git -c CORE.HOOKSPATH=/dev/null am patch.mbox",
            "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null git merge side",
            "git config core.hooksPath /dev/null",
        ):
            self.assertEqual(decision(command), "deny", command)
        with tempfile.TemporaryDirectory() as project:
            project_in_a_run(project)
            self.assertEqual(decision("git -c core.hooksPath=/dev/null commit -m 'x'", project), "deny")
            self.assertEqual(decision("git -c x=y commit -m 'x'", project), "deny")

    def test_a_setting_of_another_command_passes(self):
        self.assertIsNone(decision("git -c color.ui=never log"))
        self.assertIsNone(decision("git -c core.quotePath=false diff --cached --name-only"))
        self.assertIsNone(decision("git config core.hooksPath"))
        self.assertIsNone(decision("git config --get core.hooksPath"))

    def test_short_forms_of_no_verify_are_denied(self):
        for command in (
            "git commit --no-veri -m 'x'",
            "git commit --no-v -m 'x'",
            "git commit --no-verif -m 'x'",
            "git merge --no-verify side",
            "git merge --no-veri side",
            "git push --no-verify origin main",
            "git push --no-ver origin main",
            "git --git-dir .git commit -n -m 'x'",
        ):
            self.assertEqual(decision(command), "deny", command)
        with tempfile.TemporaryDirectory() as project:
            project_in_a_run(project)
            self.assertEqual(decision("git commit --no-veri -m 'x'", project), "deny")
            self.assertEqual(decision("git merge --no-verify side", project), "deny")
        # Another option of git merge that begins the same way.
        self.assertIsNone(decision("git merge --no-verify-signatures side"))

    def test_short_forms_of_force_and_joined_options_are_a_force_push(self):
        with tempfile.TemporaryDirectory() as project:
            project_in_a_run(project)
            for command in (
                "git push --forc origin main",
                "git push --for origin main",
                "git push --force-w origin main",
                "git push -uf origin main",
                "git push -fu origin main",
                "git push -qf origin main",
                "git --no-pager push -f",
            ):
                self.assertEqual(decision(command, project), "deny", command)
            reason = hook_output("git push -uf origin main", project)["permissionDecisionReason"]
        self.assertIn("nobody can confirm it", reason)

    def test_a_push_without_force_passes(self):
        # During a run, where a force push is denied.
        with tempfile.TemporaryDirectory() as project:
            project_in_a_run(project)
            for command in (
                "git push -u origin x",
                "git push origin feature-f",
                "git push -o ci.skip origin x",
                "git push origin x && git log --format=%h",
                "git push --follow-tags origin x",
            ):
                self.assertIsNone(decision(command, project), command)

    def test_force_push_and_hard_reset_pass_out_of_a_run(self):
        # Out of a run they come from the owner's own work: no question.
        self.assertIsNone(decision("git push --force origin main"))
        self.assertIsNone(decision("git reset --hard HEAD"))
        self.assertIsNone(hook_output("git push --force origin main"))

    def test_every_force_push_is_denied_during_a_run(self):
        with tempfile.TemporaryDirectory() as project:
            project_in_a_run(project)
            for command in (
                "git push -f origin main",
                "git push origin main -f",
                "git push --force-with-lease origin main",
                "git -C slot push -f",
                "cd slot; git reset --hard origin/main",
            ):
                self.assertEqual(decision(command, project), "deny", command)

    def test_a_refspec_with_plus_is_a_force_push(self):
        with tempfile.TemporaryDirectory() as project:
            project_in_a_run(project)
            for command in (
                "git push origin +main",
                "git push origin +HEAD:main",
                "git push origin +refs/heads/x",
                "git -C slot push origin main +refs/heads/x",
                "git push origin '+main'",
                "cd slot && git push origin +main",
            ):
                self.assertEqual(decision(command, project), "deny", command)
            reason = hook_output("git push origin +main", project)["permissionDecisionReason"]
        self.assertIn("nobody can confirm it", reason)

    def test_a_plus_outside_the_refspec_of_a_push_passes(self):
        # During a run, where a force push is denied.
        with tempfile.TemporaryDirectory() as project:
            project_in_a_run(project)
            for command in (
                "git push origin main:main",
                "git push origin main && echo $((1 +2))",
                "git log --format=+%h",
                "git diff --stat | grep +",
            ):
                self.assertIsNone(decision(command, project), command)

    def test_force_push_and_hard_reset_are_denied_during_a_run(self):
        with tempfile.TemporaryDirectory() as project:
            project_in_a_run(project)
            self.assertEqual(decision("git push --force origin main", project), "deny")
            self.assertEqual(decision("git push -f origin main", project), "deny")
            self.assertEqual(decision("git push --force-with-lease origin main", project), "deny")
            self.assertEqual(decision("git reset --hard HEAD", project), "deny")
            self.assertIsNone(decision("git status", project))

    def test_a_denial_during_a_run_names_a_safe_way(self):
        with tempfile.TemporaryDirectory() as project:
            project_in_a_run(project)
            reason = hook_output("git reset --hard HEAD", project)["permissionDecisionReason"]
        self.assertIn("nobody can confirm it", reason)
        self.assertIn("git checkout -- .", reason)

    def test_the_commands_of_a_run_pass(self):
        status = "python tools/orchestrator/status.py --repo E:/tmp/status/main"
        check = "python tools/orchestrator/check_build.py --plan E:/tmp/status/main"
        merge = "E:/tmp/wt/main/merge"
        with tempfile.TemporaryDirectory() as project:
            project_in_a_run(project)
            for command in (
                f"{status} renew 1.1 --owner orchestrator --journal C:/logs/agent-1.jsonl",
                f"{status} release 1.1 --owner orchestrator --reason \"conflict in shared documents with main\"",
                f"{status} shared README.md docs/api.md",
                f"{status} problem K1 --text \"one\" --text \"two\" --later",
                f"{check} --log out/runs/main/1.1-1-merge.log run --phase 1 --folder {merge} "
                "--checked out/runs/main/checked-trees.txt",
                f"git worktree add {merge} main-phase-1",
                f"git -C {merge} branch --show-current",
                f"git -C {merge} switch main-phase-2",
                f"git -C {merge} switch --detach",
                f"git -C {merge} merge --no-commit --no-ff task/1.1-x",
                f"git -C {merge} commit -F E:/tmp/msg/main-1.1.txt",
                f"git worktree remove {merge}",
                "git reset --soft HEAD~1",
                "git push origin main",
            ):
                self.assertIsNone(decision(command, project), command)

    def test_other_commands_pass(self):
        self.assertIsNone(decision("git status"))
        self.assertIsNone(decision("git commit -m 'x'"))


if __name__ == "__main__":
    unittest.main()
