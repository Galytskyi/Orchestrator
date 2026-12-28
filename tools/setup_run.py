"""Prepare everything a run needs, so that a person only writes the plan and
starts the run.

The orchestrator keeps the statuses of the tasks in a git repository of its
own, the status server, and works in a temporary folder. A person should
not have to know that. At the start of every run, `/run-tasks` calls this
script first; it makes what is missing and changes nothing that is there:

    the folder of the project is not in git   it becomes a git repository,
                         with one commit of what it holds (the run merges
                         its tasks into a branch)
    the temporary folder is not set   TASKS_TEMP_DIR, else `temp` of
                         orchestrator.json, else `tmp` in the folder where
                         the tasks are run, which git ignores (it is added
                         to `.git/info/exclude`)
    the plan              `plan` of orchestrator.json, as before; without it,
                         the plan in the project itself, when it has
                         `docs/tasks/tasks.md`; a `tasks.md` written
                         straight into the folder of the plan moves there
                         with its `phase-*.md`, and the move is committed;
                         else the script ends with
                         exit code 3 and the orchestrator asks the person
                         once where the plan is, then calls it again with
                         --plan, which writes `plan` into orchestrator.json
    the plan has changes  the files of the tasks (`docs/tasks/*.md`) are
                         committed, so that the run reads what the person
                         wrote
    the status server     `status_server` of orchestrator.json, else the
                         remote `origin` of a planning folder of its own,
                         as before; else a bare repository in the temporary
                         folder, `<temp>/status-server.git`, made once. A
                         plan inside the project never uses the `origin`
                         of the project: the statuses stay on this machine
    the branch            the server gets the branch of the run, with what
                         the plan holds now

What it made and found is kept in `.git/orchestrator.local.json` of the
folder of the project, out of sight of the person and never in a commit:
the temporary folder and the status server, which are of this machine
only. A file of an older version, `orchestrator.local.json` in the folder
of the project, moves there. `product.py` reads it after orchestrator.json.

At the end of the run, `--finish` brings the statuses, the problems file
and the report from the server into the plan: a fast forward for a
planning folder of its own, a merge for a plan inside the project, whose
branch also holds the work of the run.

Run with Python and only its standard library:

    python <orchestrator>/tools/setup_run.py [--plan PATH]
    python <orchestrator>/tools/setup_run.py --finish

It prints what it did and then, one per line, `name: value` for plan,
server, temp, run and inside (yes when the plan is the project itself).

Exit codes:

    0  ready
    1  git failed, or the folders are in a state it does not repair: the
       message says what is wrong
    2  wrong call
    3  no plan found: ask the person where the plan is, then --plan
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import product  # noqa: E402

EXIT_READY = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_NO_PLAN = 3

TASKS_FOLDER = Path("docs") / "tasks"
TASKS_FILE = TASKS_FOLDER / "tasks.md"
SERVER_NAME = "status-server.git"
DEFAULT_TEMP_NAME = "tmp"
DEFAULT_BRANCH = "main"
# The author of the first commit of a folder that was not in git, when git
# knows no author on this machine.
FALLBACK_NAME = "Orchestrator"
FALLBACK_EMAIL = "orchestrator@localhost"


class SetupError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def git(folder, *arguments, check=True):
    result = subprocess.run(["git", "-C", str(folder), *arguments], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", check=False)
    if check and result.returncode != 0:
        raise SetupError(EXIT_FAILED, f"git {' '.join(arguments)} in {folder}: {result.stderr.strip()}")
    return result


def is_repository(folder):
    found = git(folder, "rev-parse", "--show-toplevel", check=False)
    return found.returncode == 0 and Path(found.stdout.strip()).resolve() == Path(folder).resolve()


def has_commits(folder):
    return git(folder, "rev-parse", "--verify", "--quiet", "HEAD", check=False).returncode == 0


def ensure_author(folder, said):
    """A local author for a folder that git knows none for."""
    if not git(folder, "config", "user.name", check=False).stdout.strip():
        git(folder, "config", "user.name", FALLBACK_NAME)
        said.append(f"{folder}: git knows no author here; the commits of the run are by {FALLBACK_NAME}")
    if not git(folder, "config", "user.email", check=False).stdout.strip():
        git(folder, "config", "user.email", FALLBACK_EMAIL)


def make_repository(folder, said):
    """Make the folder a git repository with one commit of what it holds,
    when it is not one; a repository without commits gets that commit."""
    folder = Path(folder)
    if not is_repository(folder):
        git(folder, "init", "--quiet", f"--initial-branch={DEFAULT_BRANCH}")
        said.append(f"{folder}: made a git repository")
    if not has_commits(folder):
        ensure_author(folder, said)
        git(folder, "add", "-A")
        git(folder, "commit", "--quiet", "--allow-empty", "-m", "Start: the project before the first run")
        said.append(f"{folder}: the first commit holds what the folder had")


def current_branch(folder):
    branch = git(folder, "branch", "--show-current").stdout.strip()
    if not branch:
        raise SetupError(EXIT_FAILED, f"{folder} is on no branch: switch it to the branch of the run")
    return branch


def exclude(folder, name):
    """Let git ignore a file of this machine in the folder."""
    common = git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    path = Path(common) / "info" / "exclude"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if name not in text.split() and f"/{name}" not in text.split():
        path.write_text(text + ("" if not text or text.endswith("\n") else "\n") + f"/{name}\n", encoding="utf-8")


def default_temp(folder):
    """The temporary folder of the project when nothing names one: `tmp` in
    the folder where the tasks are run; never the system TEMP, which is
    cleaned up. `prepare` lets git ignore it."""
    return Path(folder) / DEFAULT_TEMP_NAME


def plan_inside(folder):
    return (Path(folder) / TASKS_FILE).is_file()


def gather_plan(folder, said):
    """A plan written straight into the folder, `tasks.md` and `phase-*.md`
    next to it, moves into `docs/tasks/`, where the run reads it. A folder
    that has `docs/tasks/tasks.md` already stays as it is."""
    folder = Path(folder)
    if plan_inside(folder) or not (folder / TASKS_FILE.name).is_file():
        return
    names = [TASKS_FILE.name] + sorted(path.name for path in folder.glob("phase-*.md") if path.is_file())
    target = folder / TASKS_FOLDER
    taken = [name for name in names if (target / name).exists()]
    if taken:
        raise SetupError(EXIT_FAILED, f"{folder} has {', '.join(taken)} both in the folder and in "
                                      f"{TASKS_FOLDER.as_posix()}/: keep one of each")
    repository = is_repository(folder)
    tracked = set()
    if repository:
        tracked = set(git(folder, "ls-files", "--", *names).stdout.split())
    target.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).rename(target / name)
    moved = [f"{TASKS_FOLDER.as_posix()}/{name}" for name in names]
    said.append(f"{folder}: moved {', '.join(names)} into {TASKS_FOLDER.as_posix()}/")
    if not repository:
        return
    ensure_author(folder, said)
    git(folder, "add", "--", *moved)
    gone = sorted(tracked)
    if gone:
        git(folder, "rm", "--cached", "--quiet", "--", *gone)
    git(folder, "commit", "--quiet", "-m", "Plan: the files of the tasks moved into docs/tasks", "--", *moved, *gone)


def write_plan_setting(folder, plan):
    """Keep where the plan is in orchestrator.json, as a path from the
    project when it can be one."""
    config = Path(folder) / product.CONFIG_NAME
    settings = product.read_settings(folder)
    try:
        value = os.path.relpath(Path(plan).resolve(), Path(folder).resolve())
    except ValueError:
        value = str(Path(plan).resolve())
    settings["plan"] = Path(value).as_posix()
    config.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def commit_plan_files(plan, said):
    """Commit the changed files of the tasks of the plan, so that the run
    reads what the person wrote. Other changes of the plan stay as they are."""
    if not (Path(plan) / TASKS_FOLDER).is_dir():
        return
    changed = git(plan, "status", "--porcelain", "--", TASKS_FOLDER.as_posix()).stdout.strip()
    if not changed:
        return
    ensure_author(plan, said)
    git(plan, "add", "--", f"{TASKS_FOLDER.as_posix()}/*.md")
    if git(plan, "diff", "--cached", "--quiet", check=False).returncode != 0:
        git(plan, "commit", "--quiet", "-m", "Plan: the tasks as they are before the run")
        said.append(f"{plan}: committed the files of the tasks")


def move_problems(plan, results, run, said):
    """The problems file of an older version, `docs/tasks/problems.md`, goes
    to the reports of the run, `<results>/<run>/problems.md`, where the run
    writes it now; the move is committed. When both are there, both stay."""
    plan = Path(plan)
    old = plan / TASKS_FOLDER / "problems.md"
    new = plan / results / run / "problems.md"
    if not old.is_file() or new.exists():
        return False
    tracked = git(plan, "ls-files", "--", old.relative_to(plan).as_posix()).stdout.strip()
    new.parent.mkdir(parents=True, exist_ok=True)
    old.rename(new)
    moved = new.relative_to(plan).as_posix()
    said.append(f"{plan}: moved {TASKS_FOLDER.as_posix()}/problems.md to {moved}")
    ensure_author(plan, said)
    git(plan, "add", "--", moved)
    paths = [moved]
    if tracked:
        git(plan, "rm", "--cached", "--quiet", "--", tracked)
        paths.append(tracked)
    git(plan, "commit", "--quiet", "-m", "Plan: the problems file moved to the reports of the run", "--", *paths)
    return True


RENAMED = re.compile(r"^Branch: renamed refs/heads/(.+) to refs/heads/(.+)$")


def renamed_from(folder, run):
    """The names the branch of the run had before git renamed it
    (`git branch -m`), the latest first, from the log of the branch."""
    log = git(folder, "reflog", "show", "--format=%gs", f"refs/heads/{run}", check=False).stdout
    names = []
    for line in log.splitlines():
        found = RENAMED.match(line.strip())
        if found and found.group(1) not in names and found.group(1) != run:
            names.append(found.group(1))
    return names


def follow_renamed_branch(folder, plan, results, run, said):
    """The reports and the problems file of a run whose branch was renamed
    move from `<results>/<old name>/` to `<results>/<run>/`, so that the run
    finds them under its new name; the move is committed. When the new
    folder is there already, both stay."""
    plan = Path(plan)
    new = plan / results / run
    if new.exists():
        return False
    old_name = next((name for name in renamed_from(folder, run) if (plan / results / name).is_dir()), None)
    if old_name is None:
        return False
    old = plan / results / old_name
    tracked = git(plan, "ls-files", "--", old.relative_to(plan).as_posix()).stdout.split()
    new.parent.mkdir(parents=True, exist_ok=True)
    old.rename(new)
    said.append(f"{plan}: the branch {old_name} is now {run}; moved {old.relative_to(plan).as_posix()} "
                f"to {new.relative_to(plan).as_posix()}")
    ensure_author(plan, said)
    git(plan, "add", "--", new.relative_to(plan).as_posix())
    if tracked:
        git(plan, "rm", "-r", "--cached", "--quiet", "--", *tracked)
    git(plan, "commit", "--quiet", "-m", f"Plan: the reports of the run follow the branch {old_name}, now {run}",
        "--", new.relative_to(plan).as_posix(), *tracked)
    return True


def ensure_server(folder, settings, plan, inside, temp, local, said):
    """The status server: named, or the origin of a planning folder of its
    own, or a bare repository in the temporary folder."""
    named = settings.text("status_server")
    if named:
        return settings.status_server()
    if not inside:
        origin = git(plan, "remote", "get-url", "origin", check=False)
        if origin.returncode == 0 and origin.stdout.strip():
            return origin.stdout.strip()
    server = Path(local.get("status_server") or Path(temp) / SERVER_NAME)
    if not (server / "HEAD").is_file():
        server.parent.mkdir(parents=True, exist_ok=True)
        git(server.parent, "init", "--quiet", "--bare", str(server))
        said.append(f"{server}: made the status server")
    local["status_server"] = str(server)
    return str(server)


def bring_up(plan, server, run, inside, said):
    """The server and the plan on the same branch of the run: the plan first
    takes what the server has (the statuses of an earlier run), then the
    server gets what the plan has (the tasks as the person wrote them)."""
    known = git(plan, "ls-remote", "--heads", server, run).stdout.strip()
    if known:
        git(plan, "fetch", "--quiet", server, run)
        if git(plan, "merge-base", "--is-ancestor", "FETCH_HEAD", "HEAD", check=False).returncode != 0:
            how = ["merge", "--quiet", "--no-edit", "FETCH_HEAD"] if inside else ["merge", "--quiet", "--ff-only", "FETCH_HEAD"]
            merged = git(plan, *how, check=False)
            if merged.returncode != 0:
                git(plan, "merge", "--abort", check=False)
                raise SetupError(EXIT_FAILED, f"the plan {plan} and the status server {server} went apart on {run}: "
                                              f"{merged.stderr.strip()}")
            said.append(f"{plan}: took the statuses of the server")
    pushed = git(plan, "push", "--quiet", server, f"HEAD:refs/heads/{run}", check=False)
    if pushed.returncode != 0:
        raise SetupError(EXIT_FAILED, f"the status server {server} refused the branch {run}: {pushed.stderr.strip()}")


def prepare(folder, plan_argument=None, environment=None):
    """Make what a run needs; returns (lines of what it did, names)."""
    environment = os.environ if environment is None else environment
    said = []
    folder = Path(folder).resolve()
    make_repository(folder, said)
    if plan_argument:
        plan_path = Path(plan_argument).expanduser()
        if plan_path.is_file() and plan_path.name == TASKS_FILE.name:
            plan_path = plan_path.parent.parent.parent if plan_path.parent.parent.name == "docs" else plan_path.parent
        if plan_path.is_dir():
            gather_plan(plan_path, said)
        if not (plan_path / TASKS_FILE).is_file():
            raise SetupError(EXIT_USAGE, f"{plan_path} has no {TASKS_FILE.as_posix()}")
        write_plan_setting(folder, plan_path)
        ensure_author(folder, said)
        git(folder, "add", "--", product.CONFIG_NAME)
        git(folder, "commit", "--quiet", "-m", "Settings: where the plan of the orchestrator is", "--",
            product.CONFIG_NAME)
        said.append(f"{folder / product.CONFIG_NAME}: the plan is {plan_path.resolve()}")
    settings = product.load_folder(folder)
    local = product.read_local_settings(folder)
    plan = settings.plan
    if plan is not None and Path(plan).is_dir():
        gather_plan(plan, said)
    if plan is None:
        gather_plan(folder, said)
        if not plan_inside(folder):
            raise SetupError(EXIT_NO_PLAN, f"no plan: {folder} has no {TASKS_FILE.as_posix()} and "
                                           f"{product.CONFIG_NAME} names no plan; ask where the plan is")
        plan = folder
    plan = Path(plan).resolve()
    if not (plan / TASKS_FILE).is_file():
        raise SetupError(EXIT_NO_PLAN, f"the plan {plan} has no {TASKS_FILE.as_posix()}; ask where the plan is")
    inside = plan == folder
    temp = settings.temp(environment)
    if temp is None:
        temp = Path(local.get("temp") or default_temp(folder))
        if not local.get("temp"):
            said.append(f"the temporary folder is {temp}")
        local["temp"] = str(temp)
    Path(temp).mkdir(parents=True, exist_ok=True)
    if Path(temp).resolve() == default_temp(folder).resolve():
        exclude(folder, DEFAULT_TEMP_NAME)
    if not inside:
        make_repository(plan, said)
    commit_plan_files(plan, said)
    run = current_branch(folder)
    if not inside and current_branch(plan) != run:
        if git(plan, "status", "--porcelain").stdout.strip():
            raise SetupError(EXIT_FAILED, f"the plan {plan} is on {current_branch(plan)} with changes; "
                                          f"the run is on {run}")
        exists = git(plan, "rev-parse", "--verify", "--quiet", f"refs/heads/{run}", check=False).returncode == 0
        git(plan, "switch", "--quiet", *([run] if exists else ["-c", run]))
        said.append(f"{plan}: switched to the branch of the run, {run}")
    server = ensure_server(folder, settings, plan, inside, temp, local, said)
    bring_up(plan, server, run, inside, said)
    # After the plan took what the server has: a file the server changed
    # since is moved in its last form, and nothing goes apart.
    moved = follow_renamed_branch(folder, plan, settings.results, run, said)
    moved = move_problems(plan, settings.results, run, said) or moved
    if moved:
        bring_up(plan, server, run, inside, said)
    if (environment.get("TASKS_RUN_BY_PHASES", "").strip().lower() == "off"
            and environment.get("TASKS_TEST_EACH_TASK", "").strip().lower() == "off"):
        said.append("TASKS_RUN_BY_PHASES is off: the tester checks each task, TASKS_TEST_EACH_TASK=off works as on")
    if local:
        product.write_local_settings(folder, local)
    names = {"plan": str(plan), "server": server, "temp": str(temp), "run": run, "inside": "yes" if inside else "no"}
    return said, names


def finish(folder, environment=None):
    """Bring what the run wrote on the server into the plan."""
    folder = Path(folder).resolve()
    settings = product.load_folder(folder)
    plan = Path(settings.plan or folder).resolve()
    inside = plan == folder
    server = settings.text("status_server") and settings.status_server()
    if not server:
        local = product.read_local_settings(folder)
        server = local.get("status_server") or git(plan, "remote", "get-url", "origin").stdout.strip()
    run = current_branch(plan)
    git(plan, "fetch", "--quiet", server, run)
    how = ["merge", "--quiet", "--no-edit", "FETCH_HEAD"] if inside else ["merge", "--quiet", "--ff-only", "FETCH_HEAD"]
    merged = git(plan, *how, check=False)
    if merged.returncode != 0:
        git(plan, "merge", "--abort", check=False)
        raise SetupError(EXIT_FAILED, f"the plan {plan} does not take the branch {run} of {server}: {merged.stderr.strip()}")
    return [f"{plan}: brought up to the status server"]


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Prepare what a run of the orchestrator needs.")
    parser.add_argument("--plan", help="where the plan is: a folder with docs/tasks/tasks.md")
    parser.add_argument("--finish", action="store_true", help="bring the statuses and the report into the plan")
    arguments = parser.parse_args(argv)
    try:
        folder = product.product_folder()
        if arguments.finish:
            for line in finish(folder):
                print(line)
            return EXIT_READY
        said, names = prepare(folder, arguments.plan)
    except (SetupError, product.ProductError) as error:
        print(error, file=sys.stderr)
        return getattr(error, "code", EXIT_FAILED)
    for line in said:
        print(line)
    for name, value in names.items():
        print(f"{name}: {value}")
    return EXIT_READY


if __name__ == "__main__":
    sys.exit(main())
