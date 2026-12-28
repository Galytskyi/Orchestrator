"""Run the tasks of every phase, each phase in a new session of the orchestrator.

A single conversation of the orchestrator grows with every task, and every
turn of it reads the whole conversation again. This script starts a new
session without a window for each phase, so that each phase has a short
conversation of its own:

    claude -p "/run-tasks" --plugin-dir <orchestrator> --add-dir <plan>
           --permission-mode bypassPermissions
           --output-format stream-json --verbose      (TASKS_SESSION_PHASE=<P>)

The orchestrator comes into the session of the product as a plugin of the
coding assistant, for this session only: the folder of this repository,
with its skill, its agents and its hooks (`--plugin-dir`). The planning
folder of the product is added to the folders the session may use.

The skill run-tasks then works only on phase P and ends the session with
the last line "Phase <P>: closed" or "Phase <P>: not closed: <why>"; the
stop hook holds the session while its phase has work. Where the run stands
comes only from the status file, as in a session started by a person, so a
session that broke off is simply started again:

    the files of the tasks changed ──► a session that only reads them (task-finder)
    the clone of the status server, init ──► status.json
         │ P: the first phase that is not finished, in the order of the cards
         ├─ a session of phase P ──► the orchestrator of phase P only
         ├─ P is finished ─────────► the next phase
         ├─ P is open, its tasks moved ─► the same phase again
         └─ P is waiting (blocked), did not move, failed twice,
            or had MAX_SESSIONS_OF_A_PHASE sessions ──► the end

The script itself changes no status: it only clones the status server,
adds the tasks of the cards (`status.py init --all --commit`, as the skill
does at its start) and reads. When every phase is finished but the marker
of the run is still there (a session broke off before the end of the run),
one more session of the last phase ends the run: it closes the phase and
cleans up.

What it reads, in the folder of the product (the current one, or --folder):

- the branch of the folder: the run, `<run>`;
- the settings of the product, `orchestrator.json` (see product.py): the
  planning folder `plan`, the status server (`status_server`, by default
  the remote `origin` of the plan) and the temporary folder `temp`. First
  the script prepares what is missing, as the skill does at its start
  (setup_run.py): git in the folder, the plan in the folder itself when
  it has `docs/tasks/tasks.md`, the temporary folder (by default `tmp`
  in this folder, which git ignores) and the status server;
- the section `env` of `.claude/settings.json` and `.claude/settings.local.json`:
  `TASKS_TEMP_DIR`, the temporary folder, which wins over `temp`, and the
  switches that the status script reads in a session (`TASKS_TEST_EACH_TASK`,
  `TASKS_USE_JIRA` ...).

What it writes, in `out/runs/<run>/` of the folder of the product:

- `session-<P>-<k>.jsonl`, the output of the k-th session of phase P, and
  `session-<P>-<k>.stderr.txt`, its error output;
- `sessions.jsonl`, one line of JSON for each session: the phase, its
  number, the session id, the start and the end, the cost that the coding
  assistant estimates, the exit code, the last line of its answer.

The environment of a session is that of this script, without the variables
that a running session of the coding assistant gives its children (every
name that starts with CLAUDE, except those in KEPT_VARIABLES): started from
a session, the child would otherwise be a child session, and
CLAUDE_CODE_ENABLE_TASKS=0 would take the tools of the background agents
from it. The settings give the session its configuration again. The script
adds TASKS_SESSION_PHASE and CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS: after
its last turn, a session without a window waits for the agents still in
the background only so long, and then stops them and drops their work.

Run from the main folder of the product, in Git Bash or another shell,
with Python and only its standard library:

    PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/run_tasks.py

Exit codes: 0 every phase is finished and the run ended; 1 the run stopped
before its end (the table and the last line say why); 2 a wrong call or a
setting missing.
"""

import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import product  # noqa: E402  (the settings of the product, next to this script)
import setup_run  # noqa: E402  (what a first run needs, as the skill prepares it)

EXIT_OK = 0
EXIT_STOPPED = 1
EXIT_USAGE = 2

# Sessions of one phase that end with the phase not finished, before the
# script gives up: each one costs money, and a phase that does not finish
# in three sessions needs a person.
MAX_SESSIONS_OF_A_PHASE = 3
# Failed sessions of one phase in a row (an exit code other than 0, or an
# error in the result): the first one is tried again, the second ends.
MAX_FAILED_SESSIONS_IN_A_ROW = 2
# How long a session waits for its agents after its last turn, in
# milliseconds: 2 hours, longer than any honest build. 0 would wait for
# ever, and a hung agent would hold the process.
BACKGROUND_WAIT_CEILING_MS = 2 * 60 * 60 * 1000
BACKGROUND_WAIT_VARIABLE = "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"
SESSION_PHASE_VARIABLE = "TASKS_SESSION_PHASE"
TEMP_VARIABLE = "TASKS_TEMP_DIR"
# The variables of a running session that a new one must not inherit start
# with this; these are settings of the machine, not of a session.
SESSION_VARIABLE_PREFIX = "CLAUDE"
KEPT_VARIABLES = ("CLAUDE_CODE_GIT_BASH_PATH", "CLAUDE_CONFIG_DIR")

DEFAULT_PROMPT = "/run-tasks"
# The session that only reads the tasks, when their files changed since the
# last start: the script cannot call the agent task-finder by itself. Its
# phase is a name no phase has, so that the hooks let it take no task and
# hold it for none.
READING_SESSION = "read-tasks"
READING_PROMPT = """\
Read the tasks of the run, and do nothing else: take no task, change no file of the product.
1. Call the agent `orchestrator:task-finder` with the folder `{tasks}` (the files of the tasks \
in the clone of the status server, whose lines the status script counts).
2. Its answer `Cannot` with reasons: end with the last line `Tasks: not read: <the reasons in one line>`.
3. Its JSON: save it as it is to `{index}`, then run
   "{python}" "{status}" --repo "{clone}" index --from "{index}" --commit
   An error of it names what is wrong in the answer: call the agent once more with those lines and run \
the command again; a second error: end with the last line `Tasks: not read: <the error in one line>`.
4. When the command succeeds, end with the last line `Tasks: read`."""
DEFAULT_PERMISSION_MODE = "bypassPermissions"

# The plugin of the coding assistant that this script belongs to: the root
# of the repository of the orchestrator.
PLUGIN_FOLDER = Path(__file__).resolve().parents[1]
STATUS_SCRIPT = Path(__file__).resolve().parent / "status.py"
SETTINGS_FILES = (Path(".claude") / "settings.json", Path(".claude") / "settings.local.json")
MARKER = Path("out") / "run" / "active.json"
RUN_LOGS = Path("out") / "runs"
SESSIONS_FILE = "sessions.jsonl"
TASKS_FOLDER = Path("docs") / "tasks"
STATUS_FILE = Path("docs") / "results" / "status.json"
# The status file before the documents of the plan moved out of docs/work:
# a clone of a run started before the move has it there.
OLD_STATUS_FILE = Path("docs") / "work" / "tasks" / "status.json"

FINISHED = "finished"
OPEN = "open"
WAITING = "waiting"


class RunError(Exception):
    """A failure that ends the script, with its exit code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc)


def time_text(moment):
    """A moment as UTC in ISO 8601 with a "Z", to the second."""
    return moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def git(folder, *arguments):
    """Run git in a folder; its output, or RunError when it fails."""
    result = subprocess.run(
        ["git", "-C", str(folder), *arguments], capture_output=True, text=True, encoding="utf-8", check=False
    )
    if result.returncode != 0:
        raise RunError(EXIT_STOPPED, f"git {' '.join(arguments)} in {folder}: {result.stderr.strip()}")
    return result.stdout.strip()


# ---------------------------------------------------------------------------
# The settings of the run.


def settings_environment(folder):
    """The section `env` of the settings of the coding assistant in the
    folder: `settings.json`, then `settings.local.json`, whose values win.
    A file that is missing or cannot be read adds nothing."""
    environment = {}
    for name in SETTINGS_FILES:
        try:
            data = json.loads((folder / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        section = data.get("env") if isinstance(data, dict) else None
        if isinstance(section, dict):
            environment.update({key: str(value) for key, value in section.items()})
    return environment


def session_environment(base, phase):
    """The environment of a session of the phase: the base without the
    variables of a running session, with the phase and the wait for the
    agents in the background."""
    environment = {
        name: value
        for name, value in base.items()
        if not name.upper().startswith(SESSION_VARIABLE_PREFIX) or name.upper() in KEPT_VARIABLES
    }
    environment[SESSION_PHASE_VARIABLE] = phase
    environment[BACKGROUND_WAIT_VARIABLE] = str(BACKGROUND_WAIT_CEILING_MS)
    return environment


def assistant_command(given):
    """The command that starts the coding assistant: the program given, or
    `claude` found on PATH. A Python script is started with this Python, as
    a stand-in of the assistant in the tests is one."""
    program = given or shutil.which("claude")
    if not program:
        raise RunError(EXIT_USAGE, "claude is not found on PATH; give its path with --claude")
    if Path(program).suffix.lower() == ".py":
        return [sys.executable, program]
    return [program]


# ---------------------------------------------------------------------------
# The status file, through the status script.


class Statuses:
    """The clone of the status server and the status script run on it with
    the switches of the settings, as a session runs it."""

    def __init__(self, folder, clone, environment):
        self.folder = folder
        self.clone = clone
        self.environment = dict(environment, PYTHONDONTWRITEBYTECODE="1")

    def run(self, *arguments):
        """Run the status script; its output, or RunError when it fails."""
        result = subprocess.run(
            [sys.executable, str(STATUS_SCRIPT), "--repo", str(self.clone), *arguments],
            capture_output=True, text=True, encoding="utf-8", env=self.environment, cwd=self.folder, check=False,
        )
        if result.returncode != 0:
            raise RunError(EXIT_STOPPED, f"status.py {' '.join(arguments)}: {(result.stderr or result.stdout).strip()}")
        return result.stdout

    def pull(self):
        git(self.clone, "pull", "--quiet", "--ff-only")

    def phases(self):
        """The phases of the cards in their order, with the state of each:
        [(phase, "finished" | "open" | "waiting")]."""
        return [tuple(line.split(None, 1)) for line in self.run("phases").splitlines() if line.strip()]

    def file_hash(self):
        """A hash of the status file in the clone, to see whether a session
        moved anything."""
        path = self.clone / STATUS_FILE
        if not path.is_file():
            path = self.clone / OLD_STATUS_FILE
        return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def prepare_clone(folder, settings, temp, run, environment, read_tasks=None):
    """The clone of the status server for the run, brought up to the server,
    with the tasks of the cards added: the steps the skill takes at its
    start, so that the script knows the phases before the first session.
    When the files of the tasks changed since the last start, they are read
    first by `read_tasks(clone)`, a session of the agent task-finder; when
    they are still not read after it, nothing starts."""
    try:
        server = settings.status_server()
    except product.ProductError as error:
        raise RunError(EXIT_USAGE, str(error)) from error
    clone = temp / "status" / run
    if not clone.is_dir():
        git(folder, "clone", "--quiet", "-b", run, server, str(clone))
    statuses = Statuses(folder, clone, environment)
    statuses.pull()
    # No session runs now: a task in progress is of one that ended, and a
    # break is not a failure. Before any other change, which would count
    # its lease that ran out as a failed attempt.
    statuses.run("resume")
    if statuses.run("index", "--check").strip() != "fresh":
        if read_tasks is None:
            raise RunError(EXIT_STOPPED, "the files of the tasks changed and must be read again first")
        entry = read_tasks(clone)
        statuses.pull()
        if statuses.run("index", "--check").strip() != "fresh":
            why = entry.get("last_line") or "the session ended without an answer"
            raise RunError(EXIT_STOPPED, f"the tasks were not read: {why}; output in {entry.get('output')}")
    statuses.run("init", "--all", "--commit")
    return statuses


def reading_prompt(clone, temp, run):
    """The prompt of the session that reads the tasks."""
    index = Path(temp) / "index" / f"{run}.json"
    return READING_PROMPT.format(tasks=(clone / TASKS_FOLDER).as_posix() + "/", index=index.as_posix(),
                                 python=Path(sys.executable).as_posix(), status=STATUS_SCRIPT.as_posix(),
                                 clone=clone.as_posix())


# ---------------------------------------------------------------------------
# One session.


def read_stream(path):
    """What the output of a session says: its id, from the first line, and
    the last message "result": the cost, the error flag and the answer."""
    found = {"session_id": None, "result": None}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return found
    for line in lines:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict):
            continue
        found["session_id"] = found["session_id"] or message.get("session_id")
        if message.get("type") == "result":
            found["result"] = message
    return found


def last_line(text):
    """The last line of an answer that is not empty."""
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


def session_number(logs, phase):
    """The number of the next session of the phase: one more than those
    already in the file of the sessions, so that a second start of the
    script writes over nothing."""
    numbers = [0]
    for entry in read_sessions(logs):
        if entry.get("phase") == phase:
            numbers.append(int(entry.get("number") or 0))
    return max(numbers) + 1


def read_sessions(logs):
    """The lines of the file of the sessions, as dictionaries."""
    try:
        lines = (logs / SESSIONS_FILE).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    entries = []
    for line in lines:
        try:
            entries.append(json.loads(line))
        except ValueError:
            continue
    return entries


def run_session(folder, logs, command, prompt, permission_mode, environment, phase, plan):
    """Start one session of the phase, wait for its end, and write its line
    to the file of the sessions. Returns that line as a dictionary."""
    number = session_number(logs, phase)
    stream = logs / f"session-{phase}-{number}.jsonl"
    errors = logs / f"session-{phase}-{number}.stderr.txt"
    arguments = [*command, "-p", prompt, "--plugin-dir", str(PLUGIN_FOLDER), "--add-dir", str(plan),
                 "--permission-mode", permission_mode, "--output-format", "stream-json", "--verbose"]
    started = utc_now()
    print(f"{time_text(started)} phase {phase}: session {number} starts, output in {stream}", flush=True)
    interrupted = False
    with open(stream, "w", encoding="utf-8") as output, open(errors, "w", encoding="utf-8") as error_output:
        process = subprocess.Popen(arguments, cwd=folder, env=session_environment(environment, phase),
                                   stdin=subprocess.DEVNULL, stdout=output, stderr=error_output)
        try:
            code = process.wait()
        except KeyboardInterrupt:
            # Ctrl+C reaches the session too; its line is still written,
            # and the next start of the script goes on from the status file.
            interrupted = True
            code = stop_process(process)
    finished = utc_now()
    found = read_stream(stream)
    result = found["result"] or {}
    entry = {
        "phase": phase,
        "number": number,
        "session_id": result.get("session_id") or found["session_id"],
        "started": time_text(started),
        "finished": time_text(finished),
        "total_cost_usd": result.get("total_cost_usd"),
        "exit_code": code,
        "is_error": bool(result.get("is_error")) if result else True,
        "last_line": last_line(result.get("result")),
        "output": str(stream),
        "interrupted": interrupted,
    }
    with open(logs / SESSIONS_FILE, "a", encoding="utf-8") as sessions:
        sessions.write(json.dumps(entry) + "\n")
    print(f"{time_text(finished)} phase {phase}: session {number} ended, exit code {code}: "
          f"{entry['last_line'] or 'no answer'}", flush=True)
    if interrupted:
        raise KeyboardInterrupt
    return entry


def stop_process(process, grace_seconds=30):
    """The exit code of a session after Ctrl+C: it gets the same signal and
    ends by itself; one that is still there after the grace time is killed."""
    try:
        return process.wait(timeout=grace_seconds)
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        process.kill()
        return process.wait()


def failed(entry):
    """True when the session broke: an exit code other than 0, or no result
    or an error in it."""
    return entry["exit_code"] != 0 or entry["is_error"]


# ---------------------------------------------------------------------------
# The run.


class Run:
    """The phases of a run, one session after another, and what each
    session gave."""

    def __init__(self, folder, statuses, logs, start_session):
        self.folder = folder
        self.statuses = statuses
        self.logs = logs
        self.start_session = start_session
        self.entries = []
        self.outcome = {}

    def marker_exists(self):
        return (self.folder / MARKER).is_file()

    def stopped(self, why):
        """The exit code and the line of a run that stops before its end;
        the line says when the marker of the run stays, so that the hooks
        still treat the folder as in a run."""
        if self.marker_exists():
            why += f"; the marker {MARKER} stays until the run goes on and ends"
        return EXIT_STOPPED, why

    def go(self):
        """Run the phases until the run ends or stops; returns the exit code
        and the line that says why."""
        sessions = {}
        failures = {}
        ending_session = False
        while True:
            states = self.statuses.phases()
            unfinished = [(phase, state) for phase, state in states if state != FINISHED]
            if not unfinished:
                if not self.marker_exists():
                    return EXIT_OK, "every phase is finished"
                if ending_session or not states:
                    return EXIT_STOPPED, f"every phase is finished, but the marker {MARKER} stays: the run did not end"
                # A session broke off after its phase was finished but
                # before the end of the run: one more session of the last
                # phase closes it and cleans up.
                ending_session = True
                phase, state = states[-1]
            else:
                phase, state = unfinished[0]
                if state == WAITING and not self.marker_exists():
                    self.outcome[phase] = "waiting"
                    return self.stopped(f"phase {phase} cannot go on: its tasks are blocked or wait; see problems.md")
            before = self.statuses.file_hash()
            entry = self.start_session(phase)
            self.entries.append(entry)
            self.statuses.pull()
            states_after = dict(self.statuses.phases())
            state_after = states_after.get(phase, FINISHED)
            self.outcome[phase] = entry["last_line"] or state_after
            if state_after == FINISHED:
                continue
            if state_after == WAITING:
                return self.stopped(f"phase {phase} cannot go on: its tasks are blocked or wait; see problems.md")
            sessions[phase] = sessions.get(phase, 0) + 1
            failures[phase] = failures.get(phase, 0) + 1 if failed(entry) else 0
            if failures[phase] >= MAX_FAILED_SESSIONS_IN_A_ROW:
                return self.stopped(f"phase {phase}: {failures[phase]} sessions in a row failed; see {entry['output']}")
            if not failed(entry) and self.statuses.file_hash() == before:
                return self.stopped(f"phase {phase}: the session ended and nothing moved in the status file")
            if sessions[phase] >= MAX_SESSIONS_OF_A_PHASE:
                return self.stopped(f"phase {phase}: not finished after {sessions[phase]} sessions")

    def table(self):
        """The sessions of this start of the script by phase: their number,
        minutes, the estimated cost and the outcome."""
        lines = ["| Phase | Sessions | Minutes | Cost, $ (estimate) | Outcome |", "|---|---|---|---|---|"]
        phases = list(dict.fromkeys(entry["phase"] for entry in self.entries))
        for phase in phases:
            of_phase = [entry for entry in self.entries if entry["phase"] == phase]
            seconds = sum(
                (datetime.datetime.fromisoformat(entry["finished"].replace("Z", "+00:00"))
                 - datetime.datetime.fromisoformat(entry["started"].replace("Z", "+00:00"))).total_seconds()
                for entry in of_phase
            )
            costs = [entry["total_cost_usd"] for entry in of_phase if isinstance(entry["total_cost_usd"], (int, float))]
            cost = f"{sum(costs):.2f}" if costs else "-"
            lines.append(f"| {phase} | {len(of_phase)} | {round(seconds / 60)} | {cost} | {self.outcome.get(phase, '')} |")
        return "\n".join(lines)


def parse_arguments(argv):
    parser = argparse.ArgumentParser(description="Run the tasks of every phase, each in a new session of the orchestrator.")
    parser.add_argument("--claude", help="the program of the coding assistant (default: claude on PATH)")
    parser.add_argument("--folder", help="the main folder of the product (default: the current one)")
    parser.add_argument("--prompt", default=DEFAULT_PROMPT, help=f"the start of each session (default: {DEFAULT_PROMPT})")
    parser.add_argument("--permission-mode", default=DEFAULT_PERMISSION_MODE,
                        help=f"the permission mode of the sessions (default: {DEFAULT_PERMISSION_MODE})")
    return parser.parse_args(argv)


def main(argv=None):
    arguments = parse_arguments(sys.argv[1:] if argv is None else argv)
    folder = Path(arguments.folder).resolve() if arguments.folder else product.product_folder()
    started = time.monotonic()
    try:
        command = assistant_command(arguments.claude)
        environment = dict(os.environ)
        environment.update(settings_environment(folder))
        try:
            said, names = setup_run.prepare(folder, environment=environment)
            for line in said:
                print(line, flush=True)
            settings = product.load(folder, environment)
            plan = settings.require_plan()
        except setup_run.SetupError as error:
            if error.code == setup_run.EXIT_NO_PLAN:
                raise RunError(EXIT_USAGE, f"{error}; name it once: python <orchestrator>/tools/setup_run.py "
                                           "--plan <folder>") from error
            raise RunError(EXIT_USAGE if error.code == setup_run.EXIT_USAGE else EXIT_STOPPED, str(error)) from error
        except product.ProductError as error:
            raise RunError(EXIT_USAGE, str(error)) from error
        temp = str(settings.temp(environment) or names["temp"]).strip()
        run = git(folder, "branch", "--show-current")
        if not run:
            raise RunError(EXIT_USAGE, f"{folder} is on no branch: the run is the branch of this folder")
        logs = folder / RUN_LOGS / run
        logs.mkdir(parents=True, exist_ok=True)

        def read_tasks(clone):
            print(f"{time_text(utc_now())} the files of the tasks changed: a session reads them first", flush=True)
            return run_session(folder, logs, command, reading_prompt(clone, temp, run), arguments.permission_mode,
                               environment, READING_SESSION, plan)

        statuses = prepare_clone(folder, settings, Path(temp), run, environment, read_tasks)

        def start_session(phase):
            return run_session(folder, logs, command, arguments.prompt, arguments.permission_mode, environment, phase,
                               plan)

        progress = Run(folder, statuses, logs, start_session)
        try:
            code, why = progress.go()
        except KeyboardInterrupt:
            code, why = EXIT_STOPPED, "stopped with Ctrl+C; start the script again to go on from the status file"
    except RunError as error:
        print(f"run_tasks: {error}", file=sys.stderr)
        return error.code
    if progress.entries:
        print(progress.table())
    print(f"{round((time.monotonic() - started) / 60)} min; {why}")
    return code


if __name__ == "__main__":
    sys.exit(main())
