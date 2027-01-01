"""Hooks of a run of tasks by agents: they hold the rules of the run, so that
the orchestrator does not have to remember them.

A run is going on while the marker file `out/run/active.json` exists in the
project folder. The orchestrator skill `run-tasks` writes it at the start of
a run and removes it at the end; it names the clone of the status server:

    {"run": "<branch>", "status_repo": "<clone>", "started": "<time>"}

One script, five hooks, chosen by the first argument:

    pre-tool       PreToolUse of Write, Edit, MultiEdit, NotebookEdit, Bash.
                   The status file `status.json` is never edited by hand:
                   statuses change only through the status script. During a
                   run, `tasks.md` and `phase-*.md` are not edited either:
                   a phase is not declared finished in a document; nor is
                   `problems.md`, which the status script writes; a command
                   that only reads it passes. During a
                   run the files of the run itself are not changed in any
                   working folder: the orchestrator skill, the agents, the
                   hooks, the settings of the assistant and the scripts of
                   the orchestrator. A developer that changed them could
                   weaken the rules it works under; a finding about them
                   goes to the problems file and is fixed after the run.
                   For a shell command it also guards git, in and out of a
                   run: `git commit --no-verify` (or `-n`, also together
                   with other short options, as in `-nm` or `-an`),
                   `git merge` and `git push` with `--no-verify` (also
                   shortened, as `--no-veri`), a setting given to git for
                   one commit (`git -c ... commit`, `--config-env`,
                   `GIT_CONFIG_*`) and `core.hooksPath` with any git command
                   are denied, as they skip the pre-commit hook that stops a
                   commit with a secret; `git push --force` (also shortened,
                   as `--forc`, or `-f`, also in `-uf`, or a refspec with
                   `+`, as in `origin +main`) and
                   `git reset --hard` are asked, and denied during a run,
                   when nobody is there to answer. One hook does both
                   checks, so that a shell command waits for one program
                   before it runs, not two.
    stop           Stop. During a run, in the session of the orchestrator,
                   the session may not end while a task can be taken: one
                   ready to start, or one in progress whose lease has run
                   out (nothing showed that its developer moves; the status
                   script looks at the signs of movement again and gives
                   the task out when there are none). A task in progress with a live lease, or handed
                   in and waiting for the tester of the task, is work of an
                   agent in the background: the session may end its turn and
                   is woken by the agent when it finishes. In a phase of mode
                   "phase", tasks handed in wait for the check of the whole
                   phase, which the orchestrator starts itself: when every
                   task of the phase is handed in or done and no tester of
                   the phase runs, the session may not end. When nothing can
                   be taken it may end. After three refusals in a row with no change of
                   the status file it gives way, so that a broken run cannot
                   loop for ever.
                   A session of one phase (the environment variable
                   TASKS_SESSION_PHASE names the phase; the script that
                   starts a session for each phase sets it) is held only by
                   the tasks of its phase, and more firmly: also while a task
                   of the phase is in progress or waits in the test, since a
                   session without a window ends with its last turn and
                   stops the agents that still work, and also while the
                   phase is finished but its branch, `<run>-phase-<P>`, is
                   not merged into the run branch. The tasks of the next
                   phase never hold it: a new session takes them.
    after-compact  SessionStart after a compaction of the context. During a
                   run it gives the orchestrator its rules back, and names
                   the phase of a session of one phase.
    agent-launched PostToolUse of the tool Agent. During a run it writes
                   the start of the agent to the events of the run (see
                   below): its id, its type, and the task of its job.
    subagent-stop  SubagentStop of every agent. During a run it writes the
                   end of the agent to the events of the run, with the
                   path of its journal. For the agent `tester` it then
                   checks the log, in and out of a run.
                   The job of the tester starts with fixed lines:
                   `Task: <id>` (one task or a checkpoint) or
                   `Tasks: <id>, <id>` (the check of a phase), and
                   `Log: <path>`. The hook reads them from the first
                   message of the journal of the agent; without a line
                   `Log:` it takes the path of a log `...-tester.md` from
                   the last answer of the agent, and without either it does
                   nothing. It reads the log with `read_tester_log` of the
                   status script, the same reader that `status.py done`
                   uses, and writes what it found next to the log, as
                   `<log without .md>.verdict.json`. While the log is
                   missing or lacks a line (the verdict, the reason, the
                   build, a card), the tester may not stop: the reason
                   names what is missing. After two refusals for the same
                   agent it gives way, with "complete": false in the file,
                   so that a broken tester does not hold the run for ever.
                   The counter is in the file, not `stop_hook_active`:
                   that flag is true for every stop after the first refusal.

The events of a run are the file `out/runs/<run>/events.jsonl` of the
project folder, one line of JSON for each event, only added to: the start
of an agent ("agent-launched") and its end ("agent-stopped"), each with
the time, the session of the orchestrator and its journal. The script of
the build check adds the time of each of its checks ("check"). The script
of the run report reads them together with the journals of the agents. The
task of an agent is in the first lines of its job, the same for every
agent of a run: `Task: <id>`, `Tasks: <id>, <id>` (the check of a phase)
and `Phase: <phase>`.

Each hook reads the call of the coding assistant as JSON on standard input.
A refused tool call exits with code 2 and the reason on standard error; a
git command that is denied or asked prints the decision as the JSON of a
PreToolUse hook and exits with code 0; a refused stop prints
{"decision": "block", "reason": ...}. Outside a run every hook does nothing,
except the guard of `status.json` and of git, and the check of the log of
the tester; no event is written.

Run with Python and only its standard library.
"""

import datetime
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

MARKER = Path("out") / "run" / "active.json"
RUN_LOGS = Path("out") / "runs"
EVENTS_NAME = "events.jsonl"
STOP_COUNTER = Path("out") / "run" / "stop-guard.json"
STATUS_FILE = Path("docs") / "results" / "status.json"
# The status file before the documents of the plan moved out of docs/work:
# the clone of a run started before the move still has it there.
OLD_STATUS_FILE = Path("docs") / "work" / "tasks" / "status.json"
SKILL_NAME = "run-tasks"
STOP_REFUSALS_BEFORE_GIVING_WAY = 3
# The phase of a session of one phase; empty in a session that carries out
# the whole run.
SESSION_PHASE_VARIABLE = "TASKS_SESSION_PHASE"
# The branch of a phase is the run branch, this word and the phase.
PHASE_BRANCH_JOIN = "-phase-"

EXIT_ALLOW = 0
EXIT_REFUSE = 2

EDIT_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}

# Names of the files that a hand must not change. The status file always;
# the task documents only during a run.
STATUS_NAME = "status.json"
# A phase document is phase-<name>.md with one word as the name
# (phase-1.md, phase-orchestrator.md); a log such as phase-1-1-tester.md
# is not one of them.
TASK_DOCUMENT = re.compile(r"(^|[\\/\s'\"])(tasks\.md|phase-\w+\.md)\b")
# The problems file is written by the status script. Unlike the other task
# documents, it is read often during a run, also in long commands that do
# other things, so a shell command is refused only when it writes to it.
PROBLEMS_FILE = re.compile(r"(^|[\\/\s'\"])problems\.md\b")

# The files of the run itself, in the folder of the product or in any
# working folder of a task: they are not changed while a run is going on.
# They are the settings of the product for the orchestrator
# (`orchestrator.json` and its notes for the agents, `.claude/orchestrator/`),
# the hooks and the settings of the assistant, and the copies of the
# orchestrator that a product kept before the orchestrator became a plugin.
# Of the agents only the five of the run, and the folder as a whole, are its
# files; a task may add an agent of its own. The developer was called worker
# in older versions: a working folder made from one still has worker.md, a
# file of the run too. The folder of the plugin itself is guarded apart, by
# its path (`names_plugin_file`).
RUN_FILES = re.compile(
    r"(^|[\\/\s'\"])(\.claude[\\/](skills[\\/]run-tasks"
    r"|agents[\\/](developer|worker|tester|reviewer|card-checker|task-finder)\.md|hooks|orchestrator)([\\/]|\b)"
    r"|\.claude[\\/]agents[\\/]?(?=$|[\s'\";|&])"
    r"|\.claude[\\/]settings(\.local)?\.json\b|orchestrator\.json\b|tools[\\/]orchestrator([\\/]|\b))"
)

# The folder of the orchestrator, the plugin this hook comes with: its
# skill, its agents, its hooks and its scripts are files of the run too.
PLUGIN_FOLDER = Path(__file__).resolve().parents[1]

# How a shell command writes to a file it names. A redirection or `tee`
# writes to its target; the other commands below change any file they name.
# The check is coarse on purpose: a command that only reads (cat, grep, a
# Python line that loads the JSON) passes, and so does a commit whose
# message names a file.
REDIRECT_TARGET = re.compile(r"(?:(?<![0-9&])>>?|\btee\s+(?:-a\s+)?)\s*([^\s;|&<>]+)")
CHANGING_COMMAND = re.compile(
    r"\bsed\s+(?:-\w+\s+)*-i|\bmv\b|\bcp\b|\brm\b|\btruncate\b|\bgit\s+(?:-C\s+\S+\s+)?(?:checkout|restore|rm|mv)\b"
    r"|json\.dump|\.write\(|\.write_text\(|open\([^)]*['\"][wa]"
)
# The finer check of the problems file. A command line falls into simple
# commands at `;`, `&&`, `||`, `|` and line ends; a simple command that
# changes every file it names (sed -i, mv, rm, truncate, git checkout ...)
# changes the problems file when it names it. `cp` changes only its last
# argument, or the files it copies when that argument is a folder. Python
# code is not split, as its `;` stays inside quotes: it writes to the file
# when it names it and writes anything but standard output.
SIMPLE_COMMAND_BREAK = re.compile(r"&&|\|\||[;|\n]")
SHELL_WORD = re.compile(r"\"[^\"]*\"|'[^']*'|\S+")
CHANGES_NAMED_FILES = re.compile(
    r"\bsed\s+(?:-\w+\s+)*-i|\bmv\b|\brm\b|\btruncate\b|\bgit\s+(?:-C\s+\S+\s+)?(?:checkout|restore|rm|mv)\b"
)
COPIES = re.compile(r"\bcp\b")
PYTHON_WRITES = re.compile(r"json\.dump\(|(?<!stdout)(?<!stderr)\.write\(|\.write_text\(|open\([^)]*['\"][wa]")

# A command that runs the status script may name the files it changes.
RUNS_STATUS_SCRIPT = re.compile(r"\bpython[\w.]*\s+(?:-\S+\s+)*\S*status\.py\b")


def plugin_forms(folder):
    """The ways a command or a tool may write the folder of the plugin, in
    lower case with forward slashes: `d:/a/b/` and, in Git Bash, `/d/a/b/`."""
    posix = Path(folder).as_posix().lower().rstrip("/")
    forms = {posix + "/"}
    if len(posix) > 2 and posix[1] == ":":
        forms.add(f"/{posix[0]}{posix[2:]}/")
    return forms


PLUGIN_FORMS = plugin_forms(PLUGIN_FOLDER)


def names_plugin_file(text):
    """True when the text names a file in the folder of the plugin."""
    normalized = text.replace("\\", "/").lower()
    return any(form in normalized for form in PLUGIN_FORMS)


def project_folder():
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())


def note_files(folder=None):
    """The notes of the product for the agents, as `notes` of its
    orchestrator.json names them, each as a path from the folder of the
    product and as a full path, in lower case with forward slashes. A
    file that cannot be read names none: the hook never stops on a guess."""
    folder = Path(folder) if folder else project_folder()
    try:
        notes = json.loads((folder / "orchestrator.json").read_text(encoding="utf-8")).get("notes") or {}
    except (OSError, ValueError, AttributeError):
        return []
    if not isinstance(notes, dict):
        return []
    forms = []
    for path in notes.values():
        if not isinstance(path, str) or not path.strip():
            continue
        relative = Path(path.strip()).as_posix().lower().lstrip("./")
        forms.append(relative)
        forms.extend(form.rstrip("/") for form in plugin_forms((folder / path.strip()).resolve()))
    return [form for form in forms if form]


def names_note_file(text, notes=None):
    """True when the text names one of the notes of the product for the
    agents, in the folder of the product or in a working folder of a task."""
    normalized = text.replace("\\", "/").lower()
    for form in note_files() if notes is None else notes:
        if re.search(r"(^|[/\s'\"=])" + re.escape(form) + r"(?![\w.-])", normalized):
            return True
    return False


def read_marker(folder):
    """The marker of a run as a dictionary, or None outside a run."""
    path = folder / MARKER
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # A marker that cannot be read still means a run is going on.
        return {}


# ---------------------------------------------------------------------------
# pre-tool


def edited_path(call):
    tool_input = call.get("tool_input") or {}
    return str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")


RUN_FILES_REASON = (
    "the files of the run (the orchestrator: its skill run-tasks, the agents developer, tester, reviewer, "
    "card-checker and task-finder, its hooks and scripts; orchestrator.json, the notes for the agents it names and "
    ".claude/orchestrator of the product, .claude/hooks, "
    ".claude/settings.json and .claude/settings.local.json with the switches TASKS_*) are not changed during a run, in any working folder. "
    'Note the finding with: status.py problem <id> --text "..." and go on; it is fixed after the run.'
)


def refusal_for_edit(path, in_run):
    name = Path(path.replace("\\", "/")).name
    if name == STATUS_NAME:
        return "status.json is changed only by status.py of the orchestrator, never by hand."
    if in_run and (TASK_DOCUMENT.search(name) or PROBLEMS_FILE.search(name)):
        return (
            f"{name} is not edited during a run: statuses and problems live in the status clone and "
            "change only through status.py of the orchestrator; a phase is closed by the phase check."
        )
    if in_run and (RUN_FILES.search(path) or names_plugin_file(path) or names_note_file(path)):
        return RUN_FILES_REASON
    return None


TASK_DOCUMENTS_REASON = (
    "tasks.md, phase-*.md and problems.md are not changed during a run; "
    "statuses and problems change only through status.py."
)


def guarded(text, in_run, with_problems_file=True):
    """The reason why a file named in this text is not changed by hand, or None.

    `with_problems_file` is False when the text is a whole command line: the
    problems file then has a finer check of its own, `writes_problems_file`."""
    if STATUS_NAME in text:
        return "status.json is changed only by status.py of the orchestrator, never by a shell command."
    if in_run and TASK_DOCUMENT.search(text):
        return TASK_DOCUMENTS_REASON
    if in_run and with_problems_file and PROBLEMS_FILE.search(text):
        return TASK_DOCUMENTS_REASON
    if in_run and (RUN_FILES.search(text) or names_plugin_file(text) or names_note_file(text)):
        return RUN_FILES_REASON
    return None


def looks_like_folder(path):
    """True when a path names a folder rather than a file: it ends with a
    slash or a dot, or its last part has no extension."""
    if path.endswith(("/", "\\", ".")):
        return True
    return "." not in re.split(r"[\\/]", path)[-1]


def changed_files(simple_command):
    """The files that one simple shell command changes, as written in it."""
    words = [word.strip("'\"") for word in SHELL_WORD.findall(simple_command)]
    if CHANGES_NAMED_FILES.search(simple_command):
        return words
    if COPIES.search(simple_command):
        arguments = words[words.index("cp") + 1:] if "cp" in words else []
        arguments = [word for word in arguments if not word.startswith("-")]
        if not arguments:
            return []
        target = arguments[-1]
        return arguments if looks_like_folder(target) else [target]
    return []


def writes_problems_file(command):
    """True when a shell command writes to the problems file, False when it
    only reads it or does not name it. Redirections are checked apart."""
    if not PROBLEMS_FILE.search(command):
        return False
    if PYTHON_WRITES.search(command):
        return True
    return any(
        PROBLEMS_FILE.search(path)
        for simple_command in SIMPLE_COMMAND_BREAK.split(command)
        for path in changed_files(simple_command)
    )


def refusal_for_command(command, in_run):
    for target in REDIRECT_TARGET.findall(command):
        reason = guarded(target, in_run)
        if reason:
            return reason
    if RUNS_STATUS_SCRIPT.search(command):
        return None
    if PYTHON_WRITES.search(command):
        reason = guarded(command, in_run, with_problems_file=False)
        if reason:
            return reason
    elif CHANGING_COMMAND.search(command):
        # Only the files that a simple command changes count: a line that
        # removes an old log and then runs a script of the run, such as
        # "rm -f out/x.exit; python <orchestrator>/tools/check_build.py ...",
        # does not change the script.
        for simple_command in SIMPLE_COMMAND_BREAK.split(command):
            for path in changed_files(simple_command):
                reason = guarded(path, in_run, with_problems_file=False)
                if reason:
                    return reason
    if in_run and writes_problems_file(command):
        return TASK_DOCUMENTS_REASON
    return None


# The git commands that lose work or skip a check. A commit, a merge and a
# push are checked in each simple command apart (the line falls into them at
# `;`, `&&`, `||`, `|` and line ends), so that an option of another command,
# such as grep -n, sed -n or git log --format, does not count as an option
# of git commit or git push. A reset is looked for in the whole line.
#
# One word of a command: in double quotes, in single quotes, or bare.
GIT_VALUE = r"""("[^"]*"|'[^']*'|\S+)"""
# The options of git itself, between `git` and its command: -C <folder>,
# -c <name>=<value>, --config-env <name>=<variable>, --git-dir <folder> and
# the like, or an option with no value, such as --no-pager or -P.
GIT_OPTION = (
    r"""\s+(-[Cc]\s+""" + GIT_VALUE
    + r"""|--(git-dir|work-tree|namespace|config-env)(=|\s+)""" + GIT_VALUE
    + r"""|--[\w-]+(=""" + GIT_VALUE + r""")?|-[pP])"""
)
WORD_END = r"""(\s|["']|$)"""


def git_command(names):
    """A pattern of `git`, its own options and one of the git commands named
    by the pattern `names`. The group "options" holds the options of git."""
    return r"""(^|[\s"'])git(?P<options>(""" + GIT_OPTION + r""")*)\s+(""" + names + r""")\b"""


GIT_COMMIT = re.compile(git_command("commit"))
# git takes any long option shortened while it stays unambiguous, so
# --no-veri is --no-verify. Every word from --no-v up to --no-verify skips
# the hook; git refuses the shorter ones as ambiguous, which does no harm.
# --no-verify-signatures of git merge is another option and passes.
NO_VERIFY = r"""--no-v(erify|erif|eri|er|e)?"""
# Short options of git commit may be written together in one word: -an is
# -a -n, -nm "x" is -n -m "x". The word skips the hook when it holds `n`
# before any option that takes a value (-m, -F, -C, -c, -t, -S, -u): after
# such an option the rest of the word is its value, so -mn is the message
# "n" and -uno is -u no. The letters before `n` are the options of git
# commit that take no value.
COMMIT_SHORT_OPTIONS_WITH_N = r"""-[apseioqvz]*n[apsneioqvz]*([mFCctSu]\S*)?"""
COMMIT_WITHOUT_HOOK = re.compile(
    git_command("commit") + r""".*\s(""" + NO_VERIFY + "|" + COMMIT_SHORT_OPTIONS_WITH_N + r""")""" + WORD_END
)
# git merge and git push run hooks too, and --no-verify skips them; their
# -n is another option (no statistics, a dry run).
MERGE_OR_PUSH_WITHOUT_HOOK = re.compile(git_command("merge|push") + r""".*\s""" + NO_VERIFY + WORD_END)
# A setting given to git for one command can point the hooks to another
# folder (-c core.hooksPath=...), and the hooks then do not run. Any setting
# before git commit is denied, as there is no need for one: -c, --config-env,
# or the variables GIT_CONFIG_COUNT, GIT_CONFIG_KEY_0 ... GIT_CONFIG_PARAMETERS
# set anywhere on the line. The options of git are in the group "options".
CONFIG_OPTION = re.compile(r"""\s(-c|--config-env)(\s|=)""")
CONFIG_VARIABLE = re.compile(r"""\bGIT_CONFIG\w*=""")
# core.hooksPath on a line that runs git: in -c of any command, in a
# variable, in git config that sets it. git config keys do not depend on the
# case. Only a command that reads the setting passes.
HOOKS_PATH = re.compile(r"""core\.hookspath""", re.I)
RUNS_GIT = re.compile(r"""(^|[\s"'])git\s""")
READS_HOOKS_PATH = re.compile(
    r"""^\s*git(""" + GIT_OPTION + r""")*\s+config(\s+--(get|get-all|show-origin|show-scope))*\s+core\.hookspath\s*$""",
    re.I,
)
# A push with force, in each simple command apart: --force and every word
# git takes for it or for --force-with-lease (--for, --forc, --force-w ...),
# or -f, also together with other short options of git push that take no
# value: -uf, -fu, -qf.
FORCE_PUSH = re.compile(git_command("push") + r""".*(--for[\w-]*|\s-[vqund46]*f[vqund46]*""" + WORD_END + ")")
# A refspec that starts with `+` forces the update of its branch, as --force
# does: git push origin +main, +HEAD:main, +refs/heads/x.
FORCE_REFSPEC = re.compile(git_command("push") + r"""\s.*[\s"']\+[^\s"'+]""")
HARD_RESET = re.compile(r"git\s.*reset.*--hard", re.S)


def skips_a_hook(command):
    """True when the command line runs git so that a git hook does not run:
    git commit with --no-verify or -n; git merge or git push with
    --no-verify; git commit with a setting given for this command; any git
    command with core.hooksPath. Short forms of --no-verify count."""
    simple_commands = SIMPLE_COMMAND_BREAK.split(command)
    for part in simple_commands:
        if COMMIT_WITHOUT_HOOK.search(part) or MERGE_OR_PUSH_WITHOUT_HOOK.search(part):
            return True
    commits = [GIT_COMMIT.search(part) for part in simple_commands]
    commits = [match for match in commits if match]
    if any(CONFIG_OPTION.search(match.group("options")) for match in commits):
        return True
    if commits and CONFIG_VARIABLE.search(command):
        return True
    if HOOKS_PATH.search(command) and RUNS_GIT.search(command):
        return not all(READS_HOOKS_PATH.search(part) for part in simple_commands if HOOKS_PATH.search(part))
    return False


COMMIT_WITHOUT_HOOK_REASON = (
    "git without its hooks (--no-verify or -n, a setting given for one command, core.hooksPath) is not "
    "allowed: the pre-commit hook stops a commit with a secret."
)
FORCE_PUSH_REASON = "git push with force rewrites the remote history. Confirm only if the owner asked for it."
HARD_RESET_REASON = "git reset --hard throws away uncommitted changes. Confirm only if the owner asked for it."
IN_RUN_REASON = (
    " A run of the task orchestrator goes on and nobody can confirm it: "
    "undo changes with git checkout -- . and git clean -fd instead."
)


def git_decision(command, in_run):
    """The decision on a git command that loses work or skips a check:
    ("deny", reason) or ("ask", reason); None when the command passes.

    A commit without the pre-commit hook is always denied. A force push and
    a hard reset are asked: the owner confirms them in a dialog. During a
    run nobody is there to answer, and a question would stop the run, so
    they are denied instead, with a safe way to do the same."""
    if skips_a_hook(command):
        return "deny", COMMIT_WITHOUT_HOOK_REASON
    asked = "deny" if in_run else "ask"
    in_run_reason = IN_RUN_REASON if in_run else ""
    simple_commands = SIMPLE_COMMAND_BREAK.split(command)
    if any(FORCE_PUSH.search(part) or FORCE_REFSPEC.search(part) for part in simple_commands):
        return asked, FORCE_PUSH_REASON + in_run_reason
    if HARD_RESET.search(command):
        return asked, HARD_RESET_REASON + in_run_reason
    return None


def print_git_decision(decision, reason):
    """Print a decision on a git command as the JSON that the coding
    assistant expects from a PreToolUse hook."""
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": decision,
        "permissionDecisionReason": reason,
    }}))


def pre_tool(call):
    """Refuse a change of a guarded file (code 2), then, for a shell
    command, decide on git. A refusal of a file comes first: it is the
    stricter of the two."""
    in_run = read_marker(project_folder()) is not None
    tool = call.get("tool_name", "")
    command = str((call.get("tool_input") or {}).get("command", ""))
    if tool in EDIT_TOOLS:
        reason = refusal_for_edit(edited_path(call), in_run)
    elif tool == "Bash":
        reason = refusal_for_command(command, in_run)
    else:
        reason = None
    if reason:
        print(reason, file=sys.stderr)
        return EXIT_REFUSE
    decision = git_decision(command, in_run) if tool == "Bash" else None
    if decision:
        print_git_decision(*decision)
    return EXIT_ALLOW


# ---------------------------------------------------------------------------
# stop


TEST_MODES = ("task", "phase")
DEFAULT_TEST_MODE = "task"


def load_tasks(status_repo):
    """The tasks of the status file in the clone as a list of dictionaries,
    the test mode of each phase that has started, the order of the phases
    (None in a file that does not keep it) and a hash of the file."""
    path = Path(status_repo) / STATUS_FILE
    if not path.is_file() and (Path(status_repo) / OLD_STATUS_FILE).is_file():
        path = Path(status_repo) / OLD_STATUS_FILE
    data = json.loads(path.read_text(encoding="utf-8"))
    tasks = data.get("tasks", data)
    if isinstance(tasks, dict):
        tasks = [dict(task, id=task.get("id", key)) for key, task in tasks.items()]
    modes = data.get("modes") if isinstance(data.get("modes"), dict) else {}
    order = [str(phase) for phase in data["phase_order"]] if isinstance(data.get("phase_order"), list) else None
    return tasks, modes, order, hashlib.sha256(path.read_bytes()).hexdigest()


def requested_mode(tasks=()):
    """The test mode that the switch TASKS_TEST_EACH_TASK asks for: "on" the
    mode "task" (the tester checks every task at its end), "off" the mode
    "phase" (all the tasks of a phase before its checkpoint). Without the
    switch: "phase" when the tasks run by phases (TASKS_RUN_BY_PHASES "on",
    or, without it, at least one phase among the tasks), "task" otherwise;
    always "task" when TASKS_RUN_BY_PHASES is "off": the rule of status.py."""
    branches = os.environ.get("TASKS_RUN_BY_PHASES", "").strip().lower()
    if branches == "off":
        return DEFAULT_TEST_MODE
    switch = os.environ.get("TASKS_TEST_EACH_TASK", "").strip().lower()
    if not switch:
        on = branches == "on" if branches else any(str(task.get("phase")) != "none" for task in tasks)
        return "phase" if on else DEFAULT_TEST_MODE
    return "phase" if switch == "off" else DEFAULT_TEST_MODE


def is_checkpoint(task_id):
    """A checkpoint card, or the review that status.py adds to a phase
    without one (`K-<phase>`, `K-end`)."""
    return bool(re.fullmatch(r"K(?:\d+|[OP])|K-\S+", str(task_id)))


# The phase of the tasks without a phase in the status file.
NO_PHASE = "none"


def earlier_phase_open(tasks, order, task):
    """True when a phase before the phase of the task is not finished, and
    none of its open tasks waits for this phase or a later one: the rule of
    status.py next."""
    phases = [phase for phase in (order or dict.fromkeys(str(one.get("phase")) for one in tasks))
              if phase != NO_PHASE]
    phase = str(task.get("phase"))
    if phase == NO_PHASE or phase not in phases:
        return False
    position = phases.index(phase)
    later = set(phases[position:])
    by_id = {one["id"]: one for one in tasks}

    def waits_for_later(start):
        seen, waiting = set(), list(start.get("deps") or [])
        while waiting:
            dep = waiting.pop()
            other = by_id.get(dep)
            if dep in seen or other is None or other.get("status") == "done":
                continue
            seen.add(dep)
            if str(other.get("phase")) in later:
                return True
            waiting.extend(other.get("deps") or [])
        return False

    for earlier in phases[:position]:
        of_phase = [one for one in tasks if str(one.get("phase")) == earlier]
        if not of_phase or phase_finished(tasks, earlier):
            continue
        if any(one.get("status") != "done" and waits_for_later(one) for one in of_phase):
            continue
        return True
    return False


def lease_ran_out(task, now):
    """True when a task in progress has a lease that has run out: nothing
    showed since that its developer moves, and the status script gives the
    task out again unless it finds a new sign of movement."""
    lease = task.get("lease_until")
    if task.get("status") != "in_progress" or not lease:
        return False
    try:
        until = datetime.datetime.strptime(lease, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return False
    return until <= now


def work_left(tasks, modes=None, now=None, order=None):
    """The tasks that can be taken now, and the tasks being worked on by
    agents in the background.

    A task can be taken when it waits (status `todo`) and its dependencies
    are finished, or when it is in progress but its lease has run out. A
    dependency is finished when it is done; in a phase of mode "phase" a task
    handed in also lets the next task of the same phase start, but a
    checkpoint still waits until its tasks are done, and a task of the next
    phase until the phase before it is finished: its checkpoint, the review
    of the phase, is done. This is the rule of status.py next. A task in progress with a live
    lease, or handed in (status `test`), is counted here as being worked on;
    in mode "phase" the tasks handed in may instead wait for the check of the
    whole phase, which nobody runs yet: `phases_handed_in` finds them."""
    modes = modes or {}
    now = now or datetime.datetime.now(datetime.timezone.utc)
    by_id = {task["id"]: task for task in tasks}

    def finished(dep, waiting):
        task = by_id.get(dep)
        if task is None:
            return False
        if task.get("status") == "done":
            return True
        same_phase = task.get("phase") == by_id[waiting].get("phase")
        mode = modes.get(task.get("phase")) or requested_mode(tasks)
        return mode == "phase" and task.get("status") == "test" and same_phase and not is_checkpoint(waiting)

    ready = [
        task["id"]
        for task in tasks
        if (task.get("status") == "todo" and all(finished(dep, task["id"]) for dep in task.get("deps") or [])
            and not earlier_phase_open(tasks, order, task))
        or lease_ran_out(task, now)
    ]
    busy = [
        task["id"]
        for task in tasks
        if task.get("status") in ("in_progress", "test") and task["id"] not in ready
    ]
    return ready, busy


def phases_handed_in(tasks, modes=None):
    """The phases of mode "phase" whose work waits for the check of the
    whole phase: every task of it but its checkpoint is handed in (`test`)
    or done, and at least one is handed in. Nobody works on these tasks
    now: the orchestrator itself starts the tester of the phase. A phase
    opened again because it changed after its check is the same: once its
    changed tasks are handed in, it waits for this check."""
    modes = modes or {}
    phases = []
    for phase in dict.fromkeys(str(task.get("phase")) for task in tasks):
        of_phase = [task for task in tasks if str(task.get("phase")) == phase and not is_checkpoint(task["id"])]
        mode = modes.get(phase) or requested_mode(tasks)
        if mode != "phase" or not of_phase:
            continue
        statuses = [task.get("status") for task in of_phase]
        if "test" in statuses and all(status in ("test", "done") for status in statuses):
            phases.append(phase)
    return phases


def phase_checks_running(folder, run, session, tasks, phases):
    """The phases among `phases` whose check is with a tester now: the
    events of the run (out/runs/<run>/events.jsonl) hold the launch of a
    tester for a check of a phase (its job has the line `Tasks:`) in this
    session, for this phase or for tasks of it, and no stop of that agent.
    A tester of another session is not counted: an agent in the background
    ends with the session that started it."""
    if not run or not phases:
        return set()
    path = folder / RUN_LOGS / run / EVENTS_NAME
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return set()
    names_of = {}
    for task in tasks:
        names_of.setdefault(str(task.get("phase")), set()).update(
            {str(task["id"]), re.sub(r"[^A-Za-z0-9._-]+", "-", str(task["id"]))})
    running = {}
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        agent = event.get("agent")
        if event.get("event") == "agent-launched" and is_tester(event.get("type")) and event.get("phase_check"):
            if session and event.get("session") and event.get("session") != session:
                continue
            running[agent] = event
        elif event.get("event") == "agent-stopped":
            running.pop(agent, None)
    found = set()
    for event in running.values():
        for phase in phases:
            ids = {str(one) for one in event.get("tasks") or []}
            if str(event.get("phase")) == phase or ids & names_of.get(phase, set()) \
                    or any(one.startswith(name + "-") for one in ids for name in names_of.get(phase, set())):
                found.add(phase)
    return found


def session_is_orchestrator(call):
    """True when this session used the orchestrator skill. Another session
    opened in the folder during a run is not held back."""
    transcript = call.get("transcript_path")
    if not transcript or not Path(transcript).is_file():
        return False
    return SKILL_NAME in Path(transcript).read_text(encoding="utf-8", errors="replace")


def count_refusal(folder, status_hash):
    """How many times in a row the stop was refused with this same status file."""
    path = folder / STOP_COUNTER
    try:
        last = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        last = {}
    count = last.get("count", 0) + 1 if last.get("hash") == status_hash else 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"hash": status_hash, "count": count}), encoding="utf-8")
    return count


def session_phase():
    """The phase of a session of one phase, or None in a session that
    carries out the whole run."""
    return os.environ.get(SESSION_PHASE_VARIABLE, "").strip() or None


def phase_finished(tasks, phase):
    """True when the status file shows the phase over: its checkpoint is
    done, or, with no checkpoint in the file, every task of it is done."""
    of_phase = [task for task in tasks if str(task.get("phase")) == phase]
    checkpoints = [task for task in of_phase if is_checkpoint(task["id"])]
    deciding = checkpoints or of_phase
    return bool(deciding) and all(task.get("status") == "done" for task in deciding)


def unmerged_phase_branch(folder, run, phase):
    """The branch of the phase when it exists in the project folder and is
    not merged into the run branch yet, else None. Without phase branches
    there is no such branch, and nothing to close. A git command that fails
    for another reason holds nothing: the hook never stops a session on a
    guess."""
    if not run:
        return None
    branch = f"{run}{PHASE_BRANCH_JOIN}{phase}"

    def git(*arguments):
        return subprocess.run(["git", "-C", str(folder), *arguments], capture_output=True, text=True, check=False)

    if git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").returncode != 0:
        return None
    merged = git("merge-base", "--is-ancestor", branch, run).returncode
    return branch if merged == 1 else None


def stop(call):
    folder = project_folder()
    marker = read_marker(folder)
    if marker is None or not session_is_orchestrator(call):
        return EXIT_ALLOW
    status_repo = marker.get("status_repo")
    try:
        tasks, modes, order, status_hash = load_tasks(status_repo)
    except (OSError, ValueError, TypeError, KeyError):
        print(json.dumps({"decision": "block", "reason": f"The run is marked in {MARKER}, but the status file "
                          f"of {status_repo!r} cannot be read. Fix the clone of the status server and go on."}))
        return EXIT_ALLOW
    ready, busy = work_left(tasks, modes, order=order)
    phase = session_phase()
    handed_in = phases_handed_in(tasks, modes)
    if phase:
        handed_in = [one for one in handed_in if one == phase]
    running = phase_checks_running(folder, marker.get("run"), call.get("session_id"), tasks, handed_in)
    checks = [one for one in handed_in if one not in running]
    # The tasks of a phase that waits for its check are with nobody: they
    # are not work in the background.
    waiting = {task["id"] for task in tasks if str(task.get("phase")) in checks}
    busy = [task_id for task_id in busy if task_id not in waiting]
    if phase:
        reason = reason_to_hold_a_phase(folder, marker.get("run"), phase, tasks, ready, busy, checks)
    elif ready or checks:
        reason = reason_to_hold_the_run(ready, busy, checks)
    else:
        # Nothing can be taken: either the run is over, or every task left
        # is with an agent in the background, which wakes the session.
        reason = None
    if not reason:
        return EXIT_ALLOW
    if count_refusal(folder, status_hash) > STOP_REFUSALS_BEFORE_GIVING_WAY:
        print(f"run_guard: the stop was refused {STOP_REFUSALS_BEFORE_GIVING_WAY} times with no change "
              "of the status file; letting the session end.", file=sys.stderr)
        return EXIT_ALLOW
    print(json.dumps({"decision": "block", "reason": reason}))
    return EXIT_ALLOW


def check_parts(checks):
    """The parts of a reason for the phases that wait for their check."""
    return [f"all the tasks of phase {phase} are handed in: start the check of phase {phase} by the skill "
            "run-tasks (section 3, mode phase, step 3)" for phase in checks]


def reason_to_hold_the_run(ready, busy, checks=()):
    """The reason of a refused stop in a session that carries out the whole
    run: a task can be taken, or a phase waits for its check."""
    parts = ["can be taken: " + ", ".join(ready)] if ready else []
    parts.extend(check_parts(checks))
    if busy:
        parts.append("with agents in the background: " + ", ".join(busy) + " (leave them, do not start them again)")
    then = "take the next task through status.py next" if ready else "check the phase"
    return ("The run is not finished; " + "; ".join(parts) + f". Go on with the skill run-tasks: {then}. "
            "Do not ask the owner.")


def reason_to_hold_a_phase(folder, run, phase, tasks, ready, busy, checks=()):
    """The reason of a refused stop in a session of one phase, or None when
    the session may end: no task of the phase can be taken, none is in
    progress or in the test, and the phase is closed or cannot be closed."""
    of_phase = {task["id"] for task in tasks if str(task.get("phase")) == phase}
    ready = [task_id for task_id in ready if task_id in of_phase]
    busy = [task_id for task_id in busy if task_id in of_phase]
    unmerged = None
    if not ready and not busy and phase_finished(tasks, phase):
        unmerged = unmerged_phase_branch(folder, run, phase)
    parts = []
    if ready:
        parts.append("can be taken: " + ", ".join(ready))
    parts.extend(check_parts(checks))
    if busy:
        parts.append("in progress or in the test: " + ", ".join(busy) + " (do not end your turn while their "
                     "agents work: a session without a window ends with its turn and stops them; wait with "
                     "tools/wait_agent.py and renew, and check the tasks handed in)")
    if unmerged:
        parts.append(f"the phase is finished, but {unmerged} is not merged into {run}: close the phase {phase}")
    if not parts:
        return None
    return (f"Phase {phase} of this session is not finished; " + "; ".join(parts) + ". Go on with the skill "
            f"run-tasks for phase {phase} only: status.py next --phase {phase}. The tasks of other phases "
            "are for other sessions. Do not ask the owner.")


# ---------------------------------------------------------------------------
# after-compact


def after_compact(call):
    marker = read_marker(project_folder())
    if marker is None:
        return EXIT_ALLOW
    phase = session_phase()
    of_phase = (f" This session is for phase {phase} only ({SESSION_PHASE_VARIABLE}={phase}): take only its "
                f"tasks, status.py next --phase {phase}, and end the session when the phase is closed.") if phase else ""
    print(
        f"A run of tasks is going on (branch {marker.get('run', '?')}, status clone {marker.get('status_repo', '?')}). "
        f"If you are its orchestrator: read {(PLUGIN_FOLDER / 'skills' / 'run-tasks' / 'SKILL.md').as_posix()} "
        "again, then go on from the status file through status.py of the orchestrator. Never edit status.json, tasks.md or phase-*.md; never redo a done task."
        + of_phase
    )
    return EXIT_ALLOW


# ---------------------------------------------------------------------------
# agent-launched, and the events of a run


# The fixed lines at the start of the job of every agent of a run, each on
# a line of its own: `Task: 1.2`, `Tasks: 1.2, 1.3` and `Phase: 1`.
JOB_TASKS_LINE = re.compile(r"^\s*(?P<name>Tasks?):\s*(?P<ids>\S.*?)\s*$", re.M)
JOB_PHASE_LINE = re.compile(r"^\s*Phase:\s*(?P<phase>\S+?)\s*$", re.M)
# A tool answer given as text rather than as an object names the agent so.
AGENT_ID_IN_TEXT = re.compile(r"agentId:\s*(?P<id>\w+)")
# The status of the answer of the tool Agent when the agent goes on in the
# background: the answer comes at once, so its time is the start.
BACKGROUND_STATUS = "async_launched"
DEFAULT_AGENT_TYPE = "general-purpose"


def time_text(moment):
    """A moment as UTC in ISO 8601 with a "Z", to the second."""
    return moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def job_of(text):
    """The task of a job from its fixed lines, as a dictionary: "tasks", the
    ids as written (one for `Task:`, several for `Tasks:`), "phase_check",
    true for `Tasks:`, and "phase", the line `Phase:` or None. The ids are
    only split here; the script of the report reads them."""
    tasks_line = JOB_TASKS_LINE.search(text or "")
    phase_line = JOB_PHASE_LINE.search(text or "")
    ids = [part for part in re.split(r"[,;\s]+", tasks_line.group("ids")) if part] if tasks_line else []
    return {
        "tasks": ids,
        "phase_check": bool(tasks_line) and tasks_line.group("name") == "Tasks",
        "phase": phase_line.group("phase") if phase_line else None,
    }


def new_event(call, name, moment=None):
    """The fields that every event of an agent holds: the time, the name of
    the event, the session of the orchestrator and the path of its journal."""
    return {
        "time": time_text(moment or datetime.datetime.now(datetime.timezone.utc)),
        "event": name,
        "session": call.get("session_id"),
        "session_log": call.get("transcript_path"),
    }


def write_event(folder, marker, event):
    """Add one line to the events of the run named by the marker. A failure
    only warns: an event never holds an agent or the run."""
    run = marker.get("run")
    if not run:
        print("run_guard: the marker of the run names no run; the event is not written.", file=sys.stderr)
        return
    path = folder / RUN_LOGS / run / EVENTS_NAME
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # One short write of a whole line: two hooks that end at the same
        # moment add a line each.
        with open(path, "a", encoding="utf-8") as events:
            events.write(json.dumps(event) + "\n")
    except OSError as error:
        print(f"run_guard: cannot write the event to {path}: {error}", file=sys.stderr)


def agent_launched(call):
    """Write the start of an agent: its id from the answer of the tool, its
    type and its task from the job. An agent in the background answers at
    once; an agent in the foreground answers when it ends, with its length,
    so its start is the time of the answer less that length."""
    folder = project_folder()
    marker = read_marker(folder)
    if marker is None:
        return EXIT_ALLOW
    tool_input = call.get("tool_input") or {}
    response = call.get("tool_response")
    if isinstance(response, dict):
        agent, status, length = response.get("agentId"), response.get("status"), response.get("totalDurationMs")
    else:
        found = AGENT_ID_IN_TEXT.search(str(response or ""))
        agent, status, length = (found.group("id") if found else None), None, None
    moment = datetime.datetime.now(datetime.timezone.utc)
    background = status == BACKGROUND_STATUS
    if not background and isinstance(length, (int, float)):
        moment -= datetime.timedelta(milliseconds=length)
    event = new_event(call, "agent-launched", moment)
    event.update({
        "agent": agent,
        "type": tool_input.get("subagent_type") or DEFAULT_AGENT_TYPE,
        "description": tool_input.get("description"),
        "background": background,
    })
    event.update(job_of(str(tool_input.get("prompt") or "")))
    write_event(folder, marker, event)
    return EXIT_ALLOW


def agent_stopped(call):
    """Write the end of an agent during a run, with the path of its journal
    and the task of its job, read from the first message of the journal:
    the start may be missing when the hook of the launch did not run."""
    folder = project_folder()
    marker = read_marker(folder)
    if marker is None:
        return
    event = new_event(call, "agent-stopped")
    event.update({
        "agent": call.get("agent_id"),
        "type": call.get("agent_type"),
        "agent_log": call.get("agent_transcript_path"),
    })
    event.update(job_of(first_message(call.get("agent_transcript_path"))))
    write_event(folder, marker, event)


# ---------------------------------------------------------------------------
# subagent-stop


TESTER_AGENT = "tester"
VERDICT_BLOCKS_BEFORE_GIVING_WAY = 2
# The status script, in the repository of this hook: it holds the reader of
# a tester log, so that the hook and `status.py done` read a log the same way.
STATUS_SCRIPT = PLUGIN_FOLDER / "tools" / "status.py"
# The line of the job of the tester that names its log; the lines of the
# task are those of every agent, above.
JOB_LOG_LINE = re.compile(r"^\s*Log:\s*(?P<path>\S.*?)\s*$", re.M)
# The path of a tester log in the answer of the agent, when its job has no
# line `Log:`, and the task that the name of such a log names:
# `1.2-1-tester.md` or `K1-2-tester.md`, but not `check-phase-1-1-tester.md`.
LOG_IN_ANSWER = re.compile(r"[^\s`'\"()<>*\[\]]+-tester\.md")
TASK_IN_LOG_NAME = re.compile(r"^(?!check-phase-)(?P<id>.+?)-\d+-tester\.md$")
QUOTES = "`'\""


def load_status_script():
    """The status script as a module, loaded from its file without byte code."""
    sys.dont_write_bytecode = True
    specification = importlib.util.spec_from_file_location("status", STATUS_SCRIPT)
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def first_message(journal_path):
    """The text of the first message in the journal of an agent: the job it
    was given. Empty when the journal cannot be read. The journal is JSON
    Lines; the message is an entry of type "user", whose content is a text
    or a list of blocks."""
    if not journal_path:
        return ""
    try:
        with open(Path(journal_path).expanduser(), encoding="utf-8", errors="replace") as journal:
            for line in journal:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict) or entry.get("type") != "user":
                    continue
                content = (entry.get("message") or {}).get("content")
                if isinstance(content, str):
                    return content
                if isinstance(content, list):
                    return "\n".join(
                        str(block.get("text", "")) for block in content
                        if isinstance(block, dict) and block.get("type") == "text"
                    )
                return ""
    except OSError:
        pass
    return ""


def tester_job(call, status):
    """The log and the tasks of the job of the tester, as (log, ids, kind),
    or None when nothing names a log: the tester was not called by a run.

    The log is the line `Log:` of the job, or else a path `...-tester.md`
    in the last answer of the agent. `kind` is "task" for `Task:`, "phase"
    for `Tasks:`; without either line the task comes from the name of the
    log, and the kind is left to the reader of the log."""
    job = first_message(call.get("agent_transcript_path"))
    log_line = JOB_LOG_LINE.search(job)
    if log_line:
        log = log_line.group("path").strip(QUOTES)
    else:
        in_answer = LOG_IN_ANSWER.search(str(call.get("last_assistant_message") or ""))
        if not in_answer:
            return None
        log = in_answer.group(0)
    tasks_line = JOB_TASKS_LINE.search(job)
    if tasks_line:
        ids = [part for part in re.split(r"[,;\s]+", tasks_line.group("ids").translate(status.CYRILLIC_LOOKALIKES))
               if part]
        return log, ids, status.PHASE_LOG if tasks_line.group("name") == "Tasks" else status.TASK_LOG
    named = TASK_IN_LOG_NAME.match(Path(log.replace("\\", "/")).name)
    if named:
        return log, [named.group("id")], status.TASK_LOG
    return log, [], None


def log_path_of(log):
    """The log as a path: a relative one is taken from the project folder,
    where the logs of a run are kept (`out/runs/`)."""
    path = Path(log).expanduser()
    return path if path.is_absolute() else project_folder() / path


def verdict_path_of(log_path):
    """The file of the verdict next to a log: `1.2-1-tester.md` gives
    `1.2-1-tester.verdict.json`."""
    return log_path.with_suffix(".verdict.json")


def earlier_blocks(verdict_path, agent):
    """How many times this hook has already kept this agent working: the
    counter of its file of the verdict, when that file is of the same agent."""
    try:
        earlier = json.loads(verdict_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if not isinstance(earlier, dict) or earlier.get("agent") != agent:
        return 0
    return int(earlier.get("blocks") or 0)


def what_a_log_holds(kind):
    """The lines a complete log of this kind holds, for the reason of a
    refusal."""
    if kind == "phase":
        return ('The log of a phase holds "Build: passed" or "Build: failed", for each card "Reason <id>: ..." and '
                '"Verdict <id>: done" or "Verdict <id>: not done", and "Phase verdict: ..."; never "Verdict: done".')
    return ('The log of one task holds "Build: passed" or "Build: failed" and ends with two lines: '
            '"Reason: ..." and "Verdict: done" or "Verdict: not done".')


def subagent_stop(call):
    """Write the end of the agent to the events of the run; for the tester,
    then check its log."""
    agent_stopped(call)
    if not is_tester(call.get("agent_type")):
        return EXIT_ALLOW
    return check_tester_log(call)


def is_tester(agent_type):
    """True for the tester of the run: `tester`, or with the name of the
    plugin in front, `orchestrator:tester`."""
    return str(agent_type or "").rsplit(":", 1)[-1] == TESTER_AGENT


def check_tester_log(call):
    """Keep the tester working until its log holds a complete verdict, and
    write the verdict next to the log."""
    try:
        status = load_status_script()
    except Exception as error:
        # Any failure of the script, not only a missing file: a broken
        # script must not hold the stop of the tester.
        print(f"run_guard: the status script cannot be loaded ({error}); the tester log is not checked.",
              file=sys.stderr)
        return EXIT_ALLOW
    job = tester_job(call, status)
    if job is None:
        return EXIT_ALLOW
    log, ids, kind = job
    log_path = log_path_of(log)
    if log_path.is_file():
        found = status.read_tester_log(log_path.read_text(encoding="utf-8", errors="replace"), ids, kind)
    else:
        found = {"kind": kind, "build": None, "verdicts": {}, "phase_verdict": None, "not_verified": [],
                 "missing": ["the log does not exist; write it with the Write tool"]}
    agent = call.get("agent_id")
    verdict_path = verdict_path_of(log_path)
    blocks = earlier_blocks(verdict_path, agent)
    complete = not found["missing"]
    hold = not complete and blocks < VERDICT_BLOCKS_BEFORE_GIVING_WAY
    if hold:
        blocks += 1
    verdict = {
        "log": log,
        "agent": agent,
        "time": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "kind": found["kind"],
        "tasks": ids,
        "complete": complete,
        "blocks": blocks,
        "build": found["build"],
        "verdicts": found["verdicts"],
        "phase_verdict": found["phase_verdict"],
        "not_verified": found["not_verified"],
        "missing": found["missing"],
    }
    try:
        verdict_path.parent.mkdir(parents=True, exist_ok=True)
        verdict_path.write_text(json.dumps(verdict, indent=2) + "\n", encoding="utf-8")
    except OSError as error:
        print(f"run_guard: cannot write {verdict_path}: {error}", file=sys.stderr)
    if hold:
        reason = (f"log {log}: " + "; ".join(found["missing"]) + ". " + what_a_log_holds(found["kind"])
                  + " Finish the log, then stop.")
        print(json.dumps({"decision": "block", "reason": reason}))
    elif not complete:
        print(f"run_guard: the tester log {log} is still not complete after {blocks} refusals; letting the "
              "tester stop.", file=sys.stderr)
    return EXIT_ALLOW


HOOKS = {
    "pre-tool": pre_tool,
    "stop": stop,
    "after-compact": after_compact,
    "agent-launched": agent_launched,
    "subagent-stop": subagent_stop,
}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1 or argv[0] not in HOOKS:
        print(f"usage: run_guard.py {{{'|'.join(HOOKS)}}}", file=sys.stderr)
        return 1
    try:
        call = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        call = {}
    return HOOKS[argv[0]](call)


if __name__ == "__main__":
    sys.exit(main())
