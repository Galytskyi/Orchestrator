"""Wait for the agents of a run, and wake as soon as one of them ends.

Why this script exists: the orchestrator launches its agents (developer,
tester, reviewer, card-checker, Explore) in the background and then must
stay busy until they end: a session without a window stops its agents when
its turn ends. The notice "the agent finished" reaches the orchestrator only
between two of its tool calls. A plain `sleep 270` therefore keeps it asleep
for the rest of the 270 seconds even when the agent ended after ten: in one
rehearsal that was 2 to 3 minutes lost after every agent.

This script is the same wait cut into short steps. Every step (10 seconds by
default) it looks at the signs of the end of the agents it was given, and
returns at once when one of them ended; else it returns after the longest
wait (270 seconds by default: the cache of the conversation lives 5 minutes,
and a call shorter than that keeps it).

The signs of an end:

    the journal of the agent   the coding assistant writes a file of JSON
                               lines for every agent,
                               <config>/projects/<project>/<session>/subagents/agent-<id>.jsonl;
                               the agent has ended when the last turn in it
                               is its own answer (type "assistant") with
                               stop_reason "end_turn"
    a file (--file)            a report or a verdict the agent writes at
                               its end, when there is one

<config> is the environment variable CLAUDE_CONFIG_DIR, or else ~/.claude.
A journal that is not there yet (the agent has just started) is looked for
again at every step.

It only looks and changes nothing. It is not a command of status.py:
`status.py renew` commits and pushes at every call, so it cannot run every
ten seconds; the orchestrator renews after this wait, as before.

Usage:

    python wait_agent.py ID [ID ...] [--file PATH ...] [--max SECONDS] [--step SECONDS]

It prints one line:

    ended <id>                 the agent with this id ended
    file <path>                this file is there
    working <id> <id> ...      nothing ended; the line says how long it waited

The exit code is 0 in every case: a look that finds nothing is not an
error. Only wrong arguments give 2 (argparse).

Run with Python and only its standard library, without the bytecode
cache:

    PYTHONDONTWRITEBYTECODE=1 python tools/wait_agent.py <agent id> --file <report>
"""

import argparse
import glob
import json
import os
import sys
import time
from pathlib import Path

# The longest wait of one call and the step between two looks, in seconds.
DEFAULT_MAX_SECONDS = 270
DEFAULT_STEP_SECONDS = 10


def config_folder():
    """The folder of the settings of the coding assistant: CLAUDE_CONFIG_DIR,
    or else ~/.claude."""
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(configured) if configured else Path.home() / ".claude"


def find_journal(agent_id):
    """The journal of the agent with this id, or None when it is not there
    yet. The project and the session folder are not known to the caller, so
    every one of them is looked in."""
    pattern = str(config_folder() / "projects" / "*" / "*" / "subagents" / f"agent-{agent_id}.jsonl")
    found = glob.glob(pattern)
    return Path(found[0]) if found else None


def journal_ended(path):
    """True when the last turn of the journal is the final answer of the
    agent: type "assistant" and stop_reason "end_turn". A line that cannot
    be read is skipped: the last line may be half written while
    the agent works. A journal that cannot be opened has not ended."""
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return False
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        # Only the turns of the conversation count: an answer of the agent
        # ("assistant") or what it got back ("user", such as the result of a
        # tool). Other lines the assistant may add (a summary, a note of the
        # system) say nothing about the end.
        if not isinstance(entry, dict) or entry.get("type") not in ("assistant", "user"):
            continue
        message = entry.get("message")
        stop_reason = message.get("stop_reason") if isinstance(message, dict) else None
        return entry.get("type") == "assistant" and stop_reason == "end_turn"
    return False


def first_end(agent_ids, files):
    """The line for the first sign of an end, or None when there is none
    now. The journals are looked for again every time: a journal appears
    only some moments after the launch of its agent."""
    for agent_id in agent_ids:
        journal = find_journal(agent_id)
        if journal is not None and journal_ended(journal):
            return f"ended {agent_id}"
    for path in files:
        if Path(path).exists():
            return f"file {path}"
    return None


def wait(agent_ids, files, max_seconds, step_seconds, clock=time.monotonic, sleep=time.sleep):
    """Look every step_seconds until a sign of an end, at most max_seconds;
    return the line to print. The clock and the sleep can be given, for the
    tests."""
    started = clock()
    while True:
        line = first_end(agent_ids, files)
        if line:
            return line
        waited = clock() - started
        if waited >= max_seconds:
            names = " ".join(agent_ids) or "nothing"
            return f"working {names} (waited {round(waited)} s)"
        sleep(min(step_seconds, max_seconds - waited))


def parse_arguments(argv):
    parser = argparse.ArgumentParser(description="Wait for the agents of a run; wake as soon as one ends.")
    parser.add_argument("agents", nargs="*", metavar="ID", help="the agent ids given at the launch")
    parser.add_argument("--file", action="append", default=[], help="a report or verdict the agent writes at its end")
    parser.add_argument("--max", type=float, default=DEFAULT_MAX_SECONDS, help="the longest wait, in seconds")
    parser.add_argument("--step", type=float, default=DEFAULT_STEP_SECONDS, help="the time between two looks")
    arguments = parser.parse_args(argv)
    if not arguments.agents and not arguments.file:
        parser.error("give at least one agent id or one --file")
    if arguments.step <= 0 or arguments.max < 0:
        parser.error("--step must be above 0 and --max not below 0")
    return arguments


def main(argv=None):
    arguments = parse_arguments(sys.argv[1:] if argv is None else argv)
    print(wait(arguments.agents, arguments.file, arguments.max, arguments.step), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
