"""Build and test a folder with the check commands of a phase, and find the task whose merge broke them.

Two tasks that run side by side are each built and tested in their own
branch, and neither sees the other. The branch they are merged into holds
both together, and nobody built that until the checkpoint. This script
closes the gap:

    run   runs the check commands of a phase in a folder: the build and the
          tests. The orchestrator runs it after every merge, before the
          merge is committed. With --same-as <branch> it first compares
          the files the merge gives with that branch, which was checked
          already: the same tree of files, byte for byte, needs no second
          build, so it says so and builds nothing. At the end of a phase
          the merge of the fixes of the checkpoint and the merge of the
          phase give the very tree the tester has just built and tested.
          With --checked <file> it remembers every tree of files it
          passed, in that file, and builds no tree a second time: the
          developer ends its task with this script in its own folder, so the
          merge of the task, when the target has not moved, gives a tree
          the file names already. A tree that differs from a checked one
          only in files that need no build (the documents, and those the
          product names, such as the files of a page that the build only
          copies and no test reads) needs no build either.
    find  goes along the merges of a branch, one after another, from its
          base: after the first task, after the second, and so on. It runs
          the check commands after each and names the first task after
          whose merge they fail. The search goes in order, not by halves,
          so that its log reads without explanation.

The check commands are the block of the phase description
`docs/tasks/phase-<N>.md` of the planning repository: the fenced
block after the label "Команды проверки" (the descriptions are written in
Russian; the words mean "Check commands", which is taken too): a heading,
or the words in bold or followed by a dot or a colon, such as
"**Команды проверки.**" or "## Команды проверки". A
phase without such a block uses the block of the nearest earlier phase,
earlier in the order of the phases in tasks.md, and with none at all, `check_commands` of the settings of the product,
`orchestrator.json` (see product.py). The files whose change needs no
build are `files_without_build` of the same settings, read in the folder
that is checked.

Run with Python and only its standard library, from the main folder of the
repository of the product, without the bytecode cache:

    PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/check_build.py run --phase 1 --folder <folder>
    PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/check_build.py run --phase 1 --folder <slot> \\
        --checked out/runs/<run>/checked-trees.txt --base <target>
    PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/check_build.py find --phase 1 \\
        --branch main-phase-1 --base main --worktree <temp>/wt/<run>/search

With --log, the output of every command goes to that file, and at the end
the script adds one line to `events.jsonl` in the folder of the log, the
events of the run: when the check started and ended, its exit code and
whether it built anything. The report of the run takes the time of the
check after a merge from there, not from the times of the files:

    {"time": ..., "event": "check", "command": "run", "phase": "1",
     "log": ".../1.2-1-merge.log", "start": ..., "end": ..., "exit": 0, "built": true}

The planning repository is given with --plan or the environment variable
TASKS_STATUS_REPO; by default, the planning folder of the settings of the
product.
`find` works in a working folder of its own (--worktree), made on the first
call and kept for the next one, so that its build folder is reused; the
folder of the orchestrator never changes its branch.

Exit codes of `run`:

    0  every command passed
    1  a command failed; standard output names it and its first error line
    2  wrong call: no check commands, or the folder is missing

Exit codes of `find`:

    0  found: the last line of standard output is the id of the task
    1  the check commands pass at the end of the branch: nothing is broken
    2  wrong call
    3  the check commands fail already at the base, before any merge
"""

import argparse
import datetime
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import product  # noqa: E402  (the settings of the product, next to this script)
import status  # noqa: E402  (the cards of the tasks and the order of their phases)

EXIT_PASSED = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_BASE_FAILS = 3

FOUND = 0
NOTHING_BROKEN = 1

REPO_ENVIRONMENT_VARIABLE = "TASKS_STATUS_REPO"
TASKS_DIR = Path("docs") / "tasks"
# The folder of the tasks before the documents of the plan moved out of
# docs/work; a planning folder that has only this one is read there.
OLD_TASKS_DIR = Path("docs") / "work" / "tasks"
PHASE_FILE = "phase-{phase}.md"
CHECK_COMMANDS_LABEL = "**Команды проверки.**"
# The label in any form a person writes it: a heading, bold, or the bare
# words followed by a dot or a colon; "Check commands" as well. Bare words
# in a sentence ("the check commands of ...") are not a label.
LABEL_WORDS = r"(?:команды\s+проверки|check\s+commands)"
LABEL_LINE = re.compile(
    r"^\s*(?:#{1,6}\s+(?:\*\*|__)?\s*" + LABEL_WORDS + r"\b"
    r"|(?:\*\*|__)\s*" + LABEL_WORDS + r"\s*[.:]?\s*(?:\*\*|__)"
    r"|" + LABEL_WORDS + r"\s*[.:](?:\s|$))",
    re.IGNORECASE,
)
HEADING = re.compile(r"^\s*#{1,6}\s")
FENCE = "```"
COMMENT = "#"

# One command of a check (a full build of the product) may take long, but
# not this long: past it the command is taken as failed, not waited for.
COMMAND_TIMEOUT_SECONDS = 3600

# The merge message of a task, as the orchestrator writes it:
# "Commit <k>: Merge - task <id> into <branch>".
TASK_MERGE = re.compile(r"^Commit \d+: Merge - task (\S+) into ", re.MULTILINE)
ERROR_LINE = re.compile(r"\berror\b|\bfailed\b", re.IGNORECASE)
SHORT_HASH_LENGTH = 7

# Files whose change cannot change the result of the check commands: by
# default the documents. A product names its own in its settings
# (`files_without_build`), for example the files of a page that the build
# only copies and no test reads; `use_settings` sets them. Any other file,
# a script or a setting of git among them, makes the commands run.
FILES_WITHOUT_BUILD = product.DEFAULT_FILES_WITHOUT_BUILD

# The length of the key of the check commands in the file of checked trees.
COMMANDS_KEY_LENGTH = 12

# The end of the line of a check that built nothing, and the file of the
# events of the run next to the log.
NOTHING_BUILT = "nothing built"
EVENTS_NAME = "events.jsonl"


class CheckError(Exception):
    """A wrong call: the script cannot check anything."""


def use_settings(settings):
    """Take the files that need no build from the settings of the product."""
    global FILES_WITHOUT_BUILD
    FILES_WITHOUT_BUILD = tuple(settings.files_without_build)


def check_commands(plan, phase, fallback=()):
    """The check commands of the phase, as a list of lines: from its own
    description, or from the nearest earlier phase that has them, or else
    the commands of the product, `fallback`."""
    tasks_dir = Path(plan) / TASKS_DIR
    if not tasks_dir.is_dir() and (Path(plan) / OLD_TASKS_DIR).is_dir():
        tasks_dir = Path(plan) / OLD_TASKS_DIR
    for candidate in phases_to_look_in(phase, order_of_phases(tasks_dir)):
        path = tasks_dir / PHASE_FILE.format(phase=candidate)
        if path.is_file():
            commands = read_check_block(path.read_text(encoding="utf-8"))
            if commands:
                return commands
    if fallback:
        return list(fallback)
    raise CheckError(f"no check commands for phase {phase} or an earlier one in {tasks_dir}, and none in the settings of the product")


def order_of_phases(tasks_dir):
    """The phases in the order of the cards of tasks.md, or, when the cards
    cannot be read now, in the order the status file next to them keeps;
    None when neither is there."""
    tasks_file = tasks_dir / status.TASKS_FILE.name
    cards = status.readable_cards(tasks_file) if tasks_file.is_file() else None
    if cards:
        return status.phases_of_cards(cards)
    try:
        stored = json.loads(status.status_of_tasks(tasks_dir).read_text(encoding="utf-8")).get("phase_order")
    except (OSError, ValueError, AttributeError):
        return None
    return [str(one) for one in stored] if isinstance(stored, list) else None


def phases_to_look_in(phase, order=None):
    """The phase itself, then the phases before it, the nearest first, in
    the order of the phases in tasks.md, whatever their markers. Without
    that order, or for a phase not in it: the earlier phases by number,
    down to 0, and a phase that is not a number has only its own
    description."""
    if order and phase in order:
        return [phase, *reversed(order[: order.index(phase)])]
    if not phase.isdigit():
        return [phase]
    return [str(number) for number in range(int(phase), -1, -1)]


def read_check_block(text):
    """The lines of the fenced block after the label of the check commands,
    without empty lines and comments; an empty list when there is none. A
    heading before the block ends the search: the block belongs to another
    section."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if LABEL_LINE.match(line):
            return lines_of_next_block(lines[index + 1 :])
    return []


def lines_of_next_block(lines):
    inside = False
    commands = []
    for line in lines:
        if not inside and HEADING.match(line):
            return commands
        if line.strip().startswith(FENCE):
            if inside:
                return commands
            inside = True
            continue
        if inside and line.strip() and not line.strip().startswith(COMMENT):
            commands.append(line.strip())
    return commands


def run_commands(folder, commands, log=None):
    """Run the commands in the folder one after another and stop at the
    first that fails. Returns None when all pass, or a short reason: the
    command and its first error line."""
    for command in commands:
        try:
            result = subprocess.run(
                command,
                shell=True,
                cwd=folder,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=COMMAND_TIMEOUT_SECONDS,
            )
            output, code = result.stdout + result.stderr, result.returncode
        except subprocess.TimeoutExpired:
            output, code = f"no answer in {COMMAND_TIMEOUT_SECONDS} seconds", None
        if log is not None:
            log.write(f"$ {command}\n{output}\n")
        if code != 0:
            return f"failed: {command}: {first_error_line(output)}"
    return None


def tree_of_folder(folder):
    """The hash of the tree of files the folder holds, or None when git
    cannot name it. It is the tree of the index (a merge made with
    --no-commit waits there) when no file of the working folder differs from
    the index and there is no new file that git does not ignore: a new file
    that is not added could make the build pass here and fail elsewhere."""
    try:
        index_tree = git(folder, "write-tree")
        new_files = git(folder, "ls-files", "--others", "--exclude-standard")
    except CheckError:
        return None
    unstaged = subprocess.run(["git", "-C", str(folder), "diff", "--quiet"], capture_output=True)
    if unstaged.returncode != 0 or new_files:
        return None
    return index_tree


def tree_of(folder, revision):
    """The hash of the tree of a commit or a branch, or None when git does
    not know it."""
    try:
        return git(folder, "rev-parse", "--verify", "--quiet", f"{revision}^{{tree}}")
    except CheckError:
        return None


def same_tree_as(folder, branch):
    """True when the folder holds exactly the files of the branch. A branch
    git does not know is never the same, so the check runs."""
    tree = tree_of_folder(folder)
    return tree is not None and tree == tree_of(folder, branch)


def commands_key(commands):
    """A short key of the check commands: a tree passed with other commands
    is not taken as checked with these."""
    text = "\n".join(commands).encode("utf-8")
    return hashlib.sha1(text).hexdigest()[:COMMANDS_KEY_LENGTH]


def read_checked(path):
    """The pairs (tree, key of the commands) of the file of checked trees.
    A missing file holds none. A line that is not "<tree> <key> ..." is
    skipped: a broken line can only make a check run, never skip one."""
    checked = set()
    if not Path(path).is_file():
        return checked
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        words = line.split()
        if len(words) >= 2:
            checked.add((words[0], words[1]))
    return checked


def remember(path, tree, key, how):
    """Add one line to the file of checked trees: the tree, the key of the
    commands and how it was checked. The file only grows during a run."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as file:
        file.write(f"{tree} {key} {how}\n")


def files_changed_since(folder, base):
    """The files whose content in the index differs from the base commit:
    a renamed file counts twice, by its old and by its new name."""
    listed = git(folder, "diff", "--cached", "--name-only", "--no-renames", "-z", base)
    return [name for name in listed.split("\0") if name]


def needs_no_build(names):
    """True when every file is one whose change needs no build."""
    return all(any(fnmatch.fnmatchcase(name, pattern) for pattern in FILES_WITHOUT_BUILD) for name in names)


def checked_already(folder, tree, key, checked, base):
    """Why the tree needs no run of the commands, or None when it needs one.
    The tree is in the file of checked trees; or the tree of the base is
    there and only files that need no build differ from it."""
    if (tree, key) in checked:
        return f"the tree {tree[:SHORT_HASH_LENGTH]} was checked already"
    base_tree = tree_of(folder, base)
    if base_tree is None or (base_tree, key) not in checked:
        return None
    changed = files_changed_since(folder, base)
    if needs_no_build(changed):
        return f"since the checked tree of {base} only files that need no build changed ({len(changed)} files)"
    return None


def run_with_memory(folder, commands, checked_file, base, same_as, log=None):
    """The command `run`: returns (exit code, line to print). With a file of
    checked trees, a tree checked already is not built again, and every
    tree that passes is added to the file."""
    tree = tree_of_folder(folder)
    key = commands_key(commands)
    reason_to_skip = None
    if same_as and same_tree_as(folder, same_as):
        reason_to_skip = f"the same tree of files as {same_as}, checked already"
    elif checked_file and tree is not None:
        reason_to_skip = checked_already(folder, tree, key, read_checked(checked_file), base)
    if reason_to_skip:
        line = f"passed: {reason_to_skip}; {NOTHING_BUILT}"
        if log is not None:
            log.write(line + "\n")
        if checked_file and tree is not None:
            remember(checked_file, tree, key, "no build: " + reason_to_skip)
        return EXIT_PASSED, line
    reason = run_commands(folder, commands, log)
    if reason:
        return EXIT_FAILED, reason
    if checked_file and tree is not None and tree_of_folder(folder) == tree:
        remember(checked_file, tree, key, "built and tested")
    return EXIT_PASSED, "passed"


def first_error_line(output):
    """The first line that speaks of an error, or else the last line."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    for line in lines:
        if ERROR_LINE.search(line):
            return line
    return lines[-1] if lines else "no output"


def git(folder, *arguments):
    result = subprocess.run(
        ["git", "-C", str(folder), *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
    )
    if result.returncode != 0:
        raise CheckError(f"git {' '.join(arguments)}: {result.stderr.strip()}")
    return result.stdout.strip()


def merges_in_order(repo, base, branch):
    """The commits of the branch after its base, along the first parent,
    oldest first: one merge for each task."""
    start = git(repo, "merge-base", base, branch)
    listed = git(repo, "rev-list", "--first-parent", "--reverse", f"{start}..{branch}")
    return start, listed.split()


def name_of(repo, commit):
    """"task <id>" for the merge of a task, or else the subject of the commit."""
    message = git(repo, "log", "-1", "--format=%B", commit)
    match = TASK_MERGE.search(message)
    if match:
        return f"task {match.group(1)}"
    return message.splitlines()[0] if message else commit


def task_id_of(repo, commit):
    match = TASK_MERGE.search(git(repo, "log", "-1", "--format=%B", commit))
    return match.group(1) if match else commit[:SHORT_HASH_LENGTH]


def prepare_worktree(repo, worktree, commit):
    """The working folder of the search on the commit: made on the first
    call, moved to the commit on the next ones."""
    if not Path(worktree).exists():
        git(repo, "worktree", "add", "--detach", str(worktree), commit)
    else:
        git(worktree, "switch", "--detach", commit)


def find_breaking_merge(repo, worktree, base, branch, commands, log=None):
    """Go along the merges in order and return (exit code, lines to print).

    The task named is the first one after which the check fails while it
    passed before. A base that fails is no stop by itself: in the first
    phase of a product nothing builds before its first task (there is no
    project yet), so the search goes on until the check passes once, and
    names the first failure after that. When the base fails and no merge
    ever passes, the first task, the one that had to make it build, is
    named; with no merge at all the base fails alone."""
    start, merges = merges_in_order(repo, base, branch)
    lines = []
    prepare_worktree(repo, worktree, start)
    reason = run_commands(worktree, commands, log)
    if reason and not merges:
        return EXIT_BASE_FAILS, [f"base {start[:SHORT_HASH_LENGTH]}: {reason}"]
    passed = not reason
    lines.append(f"base {start[:SHORT_HASH_LENGTH]}: " + ("passed" if passed else f"{reason}; the search goes on"))
    for commit in merges:
        prepare_worktree(repo, worktree, commit)
        reason = run_commands(worktree, commands, log)
        label = f"after {name_of(repo, commit)} ({commit[:SHORT_HASH_LENGTH]})"
        if reason and passed:
            lines.append(f"{label}: {reason}")
            lines.append(task_id_of(repo, commit))
            return FOUND, lines
        if reason:
            lines.append(f"{label}: {reason}; it did not pass before either")
            continue
        passed = True
        lines.append(f"{label}: passed")
    if not passed:
        lines.append("the check never passed: the first task, which had to make it pass, is named")
        lines.append(task_id_of(repo, merges[0]))
        return FOUND, lines
    lines.append("nothing broken: the check passes at the end of the branch")
    return NOTHING_BROKEN, lines


def parse_arguments(argv):
    parser = argparse.ArgumentParser(description="Build and test with the check commands of a phase.")
    parser.add_argument("--plan", help=f"planning repository (or {REPO_ENVIRONMENT_VARIABLE})")
    parser.add_argument("--log", help="file to write the output of every command to")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run the check commands in a folder")
    run.add_argument("--phase", required=True)
    run.add_argument("--folder", required=True, help="the folder to build and test")
    run.add_argument("--same-as", help="a branch already checked: the same tree of files is not built again")
    run.add_argument("--checked", help="the file of the trees checked already: read, and a passed tree added")
    run.add_argument(
        "--base",
        default="HEAD",
        help="with --checked, the commit to compare with: when its tree is checked and only documents and "
        "files that need no build differ, nothing is built (default: HEAD, the target of a merge)",
    )
    find = commands.add_parser("find", help="find the first merge after which the check fails")
    find.add_argument("--phase", required=True)
    find.add_argument("--branch", required=True, help="the branch the tasks are merged into")
    find.add_argument("--base", required=True, help="the branch it started from")
    find.add_argument("--worktree", required=True, help="the working folder of the search")
    find.add_argument("--repo", help="a folder of the git repository of the product (default: the current one)")
    return parser.parse_args(argv)


def plan_folder(arguments, settings):
    named = arguments.plan or os.environ.get(REPO_ENVIRONMENT_VARIABLE)
    return Path(named) if named else settings.require_plan()


def utc_text(moment):
    """A moment as UTC in ISO 8601 with a "Z", to the second."""
    return moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_check_event(arguments, start, end, code, built):
    """Add the line of this check to the events of the run, in the folder of
    its log. A failure only warns: the result of the check stays."""
    path = Path(arguments.log).parent / EVENTS_NAME
    event = {
        "time": utc_text(end),
        "event": "check",
        "command": arguments.command,
        "phase": arguments.phase,
        "log": str(arguments.log),
        "start": utc_text(start),
        "end": utc_text(end),
        "exit": code,
        "built": built,
    }
    try:
        with open(path, "a", encoding="utf-8") as events:
            events.write(json.dumps(event) + "\n")
    except OSError as error:
        print(f"check_build: cannot write the event to {path}: {error}", file=sys.stderr)


def check(arguments, log):
    """Run the command of the call: returns (exit code, whether it built)."""
    if arguments.command == "run":
        if not Path(arguments.folder).is_dir():
            raise CheckError(f"no folder {arguments.folder}")
        settings = product.load_folder(arguments.folder)
    else:
        arguments.repo = arguments.repo or str(product.product_folder())
        settings = product.load_folder(arguments.repo)
    use_settings(settings)
    commands = check_commands(plan_folder(arguments, settings), arguments.phase, settings.check_commands)
    if arguments.command == "run":
        code, line = run_with_memory(arguments.folder, commands, arguments.checked, arguments.base, arguments.same_as, log)
        print(line)
        return code, not line.endswith(NOTHING_BUILT)
    code, lines = find_breaking_merge(arguments.repo, arguments.worktree, arguments.base, arguments.branch, commands, log)
    print("\n".join(lines))
    return code, True


def main(argv=None):
    arguments = parse_arguments(argv)
    start = datetime.datetime.now(datetime.timezone.utc)
    log = open(arguments.log, "a", encoding="utf-8") if arguments.log else None
    code, built = EXIT_USAGE, False
    try:
        code, built = check(arguments, log)
    except (CheckError, product.ProductError) as error:
        print(error, file=sys.stderr)
    finally:
        if log is not None:
            log.close()
            write_check_event(arguments, start, datetime.datetime.now(datetime.timezone.utc), code, built)
    return code


if __name__ == "__main__":
    sys.exit(main())
