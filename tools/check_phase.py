"""Check that a phase is finished: every task of it is done and checked by the tester.

A phase is closed by this check, not by the judgement of an agent. The check
reads the status file that `status.py` keeps and passes only when every task
of the phase is `done` and has a tester log that exists. A task that is
still `todo`, `in_progress`, `test` or `blocked`, or a done task without
its tester log, fails the check. A task that was finished before the status
file existed needs no log. The rule itself lives in `status.py`, which runs
the same check before it accepts a checkpoint.

Run with Python and only its standard library, from the main folder of the
repository of the product, without the bytecode cache:

    PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/check_phase.py orchestrator
    PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/check_phase.py --server --repo <clone> 1

The phase is a number, "orchestrator" or "practice". The status file is
read as it is in the planning repository given with --repo or the
environment variable TASKS_STATUS_REPO; by default, the planning folder that
`orchestrator.json` of the product names. With --server the script fetches the server of that
repository and reads the copy of the server, which is the one that counts;
the files of the repository stay as they are. --except leaves a task out of
the check: the checkpoint that is being closed, which is still in the test.
A relative tester log is a path from the main folder of the product.

Exit codes:

    0  the phase is finished
    1  the phase is not finished; standard output lists every task that
       keeps it open: "<task> - <status> - <what is missing>"
    2  wrong call, or the status file cannot be read
"""

import argparse
import json
import os
import sys
from pathlib import Path

import status

EXIT_FINISHED = 0
EXIT_NOT_FINISHED = 1
EXIT_USAGE = 2


def parse_arguments(argv):
    parser = argparse.ArgumentParser(description="Check that every task of a phase is done by the tester.")
    parser.add_argument("phase", help='phase number, "orchestrator" or "practice"')
    parser.add_argument("--repo", help=f"planning repository (or {status.REPO_ENVIRONMENT_VARIABLE})")
    parser.add_argument("--server", action="store_true", help="read the status file as the server has it")
    parser.add_argument("--except", dest="skip", action="append", default=[], metavar="ID", help="leave a task out")
    return parser.parse_args(argv)


def load_from_server(repo):
    """The status file as the server has it. Only the remote branch of the
    repository moves; its files and its own branch stay as they are."""
    status.check_server(repo)
    branch = status.git(repo, "symbolic-ref", "--short", "HEAD").stdout.strip()
    status.git(repo, "fetch", "--quiet", status.REMOTE)
    path = status.status_in(repo).as_posix()
    text = status.git(repo, "show", f"{status.REMOTE}/{branch}:{path}").stdout
    return status.data_of_file(json.loads(text), "server copy")


def main(argv=None):
    arguments = parse_arguments(argv)
    try:
        repo = Path(arguments.repo or os.environ.get(status.REPO_ENVIRONMENT_VARIABLE) or status.default_repo())
    except status.StatusError as error:
        print(error, file=sys.stderr)
        return EXIT_USAGE
    try:
        data = load_from_server(repo) if arguments.server else status.load(repo)
    except (status.StatusError, OSError, ValueError) as error:
        print(f"cannot read the status file of {repo}: {error}", file=sys.stderr)
        return EXIT_USAGE
    problems = status.phase_problems(data, arguments.phase, skip=set(arguments.skip))
    if problems:
        print(f"phase {arguments.phase} is not finished:")
        for line in problems:
            print(line)
        return EXIT_NOT_FINISHED
    print(f"phase {arguments.phase} is finished")
    return EXIT_FINISHED


if __name__ == "__main__":
    sys.exit(main())
