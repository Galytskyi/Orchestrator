"""The settings of the product that the orchestrator builds.

The orchestrator is a tool of its own: it takes the plan of a product (its
phases and cards) and gives back the code in the git repository of the
product, the status file and the report of the run. What differs from one
product to another is in one file at the root of the repository of the
product, `orchestrator.json`, tracked in git:

    {
      "product": "Hello",
      "plan": "../hello-plan",
      "results": "docs/results",
      "status_server": "",
      "temp": "",
      "check_commands": ["python -m unittest discover -s tests"],
      "files_without_build": ["*.md"],
      "build_commands": "",
      "notes": {"developer": ".claude/orchestrator/developer.md",
                "tester": ".claude/orchestrator/tester.md"}
    }

    product              the name of the product, for the texts
    plan                 the planning folder: `docs/tasks/` with the cards
                         (`tasks.md`, `phase-<N>.md`), the status file and
                         the problems file, and the folder of the reports;
                         a path from the root of the product
    results              the folder of the reports of the runs inside the
                         plan; the report of a run goes to `<results>/<run>/`
    status_server        the git repository that keeps the status file; by
                         default the remote `origin` of the plan
    temp                 the temporary folder; the environment variable
                         TASKS_TEMP_DIR, when it is set, wins over it
    check_commands       the check commands of a phase whose description
                         has no block of its own
    files_without_build  patterns of the files whose change needs no build
    build_commands       a regular expression: the commands of the agents
                         that the report counts as the build and the tests
    notes                the notes of the product for each agent of the
                         run: how to build and test it, and what a run on
                         this machine cannot check

Without `plan`, a project that holds `docs/tasks/tasks.md` is its own
plan. What is of this machine only, the temporary folder and the status
server that `setup_run.py` made, is kept in `.git/orchestrator.local.json`
of the main folder: out of sight of the person, and never in a commit; a
field of orchestrator.json wins over it. A file of an older version,
`orchestrator.local.json` in the main folder itself, is still read.

A field that is missing or empty takes its default. A relative path is a
path from the main folder of the product: a task works in a linked working
folder of git elsewhere, and its paths still mean the same folders.

The main folder of the product is the environment variable
TASKS_PRODUCT_DIR, or else the main working folder of the git repository
of the current folder.

Python, standard library only.
"""

import json
import os
import subprocess
from pathlib import Path

CONFIG_NAME = "orchestrator.json"
LOCAL_CONFIG_NAME = "orchestrator.local.json"
LOCAL_FIELDS = ("temp", "status_server")
TASKS_FILE = Path("docs") / "tasks" / "tasks.md"
PRODUCT_VARIABLE = "TASKS_PRODUCT_DIR"
TEMP_VARIABLE = "TASKS_TEMP_DIR"

DEFAULT_RESULTS = "docs/results"
DEFAULT_FILES_WITHOUT_BUILD = ("*.md",)
# The build and the test commands of the usual tool chains: what the report
# counts as "build and tests" when the product names nothing else.
DEFAULT_BUILD_COMMANDS = (
    r"cmake\s+(--build|--preset|-S|-B)|msbuild|\bctest\b|\bmake\b|\bninja\b|\bpytest\b|unittest"
    r"|\bnpm\s+(run\s+)?(test|build)\b|\bcargo\s+(build|test)\b|\bgo\s+(build|test)\b|\bdotnet\s+(build|test)\b"
    r"|_tests?(\.exe)?\b|-tests?\.exe"
)
AGENTS = ("developer", "tester", "reviewer", "card-checker")


class ProductError(Exception):
    """The settings of the product are missing or wrong."""


def main_folder(start):
    """The main working folder of the git repository that holds `start`,
    also when `start` is a linked working folder; `start` itself outside
    git."""
    try:
        common = subprocess.run(
            ["git", "-C", str(start), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True, text=True, check=False,
        )
    except OSError:
        return Path(start).resolve()
    if common.returncode != 0 or not common.stdout.strip():
        return Path(start).resolve()
    git_dir = Path(common.stdout.strip())
    return git_dir.parent if git_dir.name == ".git" else Path(start).resolve()


def product_folder(start=None, environment=None):
    """The main folder of the product: TASKS_PRODUCT_DIR, else the main
    working folder of the repository of `start` (the current folder)."""
    environment = os.environ if environment is None else environment
    named = environment.get(PRODUCT_VARIABLE, "").strip()
    if named:
        return Path(named).resolve()
    return main_folder(Path(start) if start else Path.cwd())


class Product:
    """The settings of one product, read from its `orchestrator.json`."""

    def __init__(self, folder, settings, local=None):
        self.folder = Path(folder)
        self.settings = settings
        self.local = local or {}

    def text(self, name):
        value = self.settings.get(name)
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ProductError(f"{CONFIG_NAME}: {name} must be a string")
        return value.strip()

    def path(self, name):
        """A path field, relative to the main folder of the product; None
        when the field is empty."""
        value = self.text(name)
        if not value:
            return None
        path = Path(os.path.expandvars(value))
        return path if path.is_absolute() else (self.folder / path).resolve()

    def lines(self, name, default=()):
        value = self.settings.get(name)
        if value in (None, "", []):
            return tuple(default)
        if not isinstance(value, list) or not all(isinstance(line, str) for line in value):
            raise ProductError(f"{CONFIG_NAME}: {name} must be a list of strings")
        return tuple(value)

    @property
    def name(self):
        return self.text("product") or self.folder.name

    @property
    def plan(self):
        """The planning folder: `plan`, or the project itself when it
        holds the cards; None without either."""
        named = self.path("plan")
        if named is None and (self.folder / TASKS_FILE).is_file():
            return self.folder.resolve()
        return named

    def require_plan(self):
        plan = self.plan
        if plan is None:
            raise ProductError(f"no planning folder: {self.folder / CONFIG_NAME} names no \"plan\"")
        return plan

    @property
    def results(self):
        return self.text("results") or DEFAULT_RESULTS

    def temp(self, environment=None):
        environment = os.environ if environment is None else environment
        named = environment.get(TEMP_VARIABLE, "").strip()
        if named:
            return Path(named)
        if self.path("temp") is None and str(self.local.get("temp") or "").strip():
            return Path(self.local["temp"])
        return self.path("temp")

    def status_server(self):
        """The repository of the status file: the field, or the remote
        `origin` of the plan."""
        named = self.text("status_server")
        if named:
            path = Path(os.path.expandvars(named))
            if not path.is_absolute() and not named.startswith(("http:", "https:", "ssh:", "git@")):
                path = (self.folder / path).resolve()
            return str(path)
        if str(self.local.get("status_server") or "").strip():
            return str(self.local["status_server"]).strip()
        plan = self.require_plan()
        if Path(plan).resolve() == self.folder.resolve():
            raise ProductError(f"the plan is the project {plan} itself, and no status server is named: "
                               "the run prepares one (setup_run.py)")
        found = subprocess.run(["git", "-C", str(plan), "remote", "get-url", "origin"],
                               capture_output=True, text=True, check=False)
        if found.returncode != 0 or not found.stdout.strip():
            raise ProductError(f"the planning folder {plan} has no remote origin, and {CONFIG_NAME} names no status_server")
        return found.stdout.strip()

    @property
    def check_commands(self):
        return self.lines("check_commands")

    @property
    def files_without_build(self):
        return self.lines("files_without_build", DEFAULT_FILES_WITHOUT_BUILD)

    @property
    def build_commands(self):
        return self.text("build_commands") or DEFAULT_BUILD_COMMANDS

    def notes(self):
        """The note of the product for each agent that has one: name -> path."""
        value = self.settings.get("notes") or {}
        if not isinstance(value, dict):
            raise ProductError(f"{CONFIG_NAME}: notes must be an object of agent names and paths")
        found = {}
        for agent, path in value.items():
            if agent not in AGENTS:
                raise ProductError(f"{CONFIG_NAME}: notes names {agent!r}, not an agent of the run: {', '.join(AGENTS)}")
            if path:
                found[agent] = (self.folder / path).resolve()
        return found


def read_settings(folder):
    """The settings of `orchestrator.json` in `folder`, an empty dict when
    there is no such file."""
    config = Path(folder) / CONFIG_NAME
    if not config.is_file():
        return {}
    try:
        settings = json.loads(config.read_text(encoding="utf-8-sig"))
    except ValueError as error:
        raise ProductError(f"{config} is not JSON: {error}") from error
    if not isinstance(settings, dict):
        raise ProductError(f"{config} must hold one JSON object")
    return settings


def local_settings_path(folder):
    """Where the settings of this machine are kept: in the folder of git of
    the main folder, `.git/orchestrator.local.json`."""
    git_folder = Path(folder) / ".git"
    if not git_folder.is_dir():
        found = subprocess.run(["git", "-C", str(folder), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        if found.returncode == 0 and found.stdout.strip():
            git_folder = Path(found.stdout.strip())
    return git_folder / LOCAL_CONFIG_NAME


def old_local_settings_path(folder):
    """Where an older version kept them: in the main folder itself."""
    return Path(folder) / LOCAL_CONFIG_NAME


def read_local_settings(folder):
    """The settings of this machine, `.git/orchestrator.local.json` of the
    main folder (or the file of an older version in the main folder); an
    empty dict when there are none or they cannot be read."""
    path = local_settings_path(folder)
    if not path.is_file():
        path = old_local_settings_path(folder)
    try:
        settings = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return {name: settings[name] for name in LOCAL_FIELDS if isinstance(settings, dict) and settings.get(name)}


def write_local_settings(folder, settings):
    """Keep the settings of this machine in `.git/orchestrator.local.json`;
    the file of an older version in the main folder goes."""
    path = local_settings_path(folder)
    kept = {name: str(settings[name]) for name in LOCAL_FIELDS if settings.get(name)}
    path.write_text(json.dumps(kept, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    old = old_local_settings_path(folder)
    if old.is_file() and old.resolve() != path.resolve():
        old.unlink()


def load(start=None, environment=None):
    """The settings of the product whose folder holds `start` (by default
    the current folder)."""
    folder = product_folder(start, environment)
    return Product(folder, read_settings(folder), read_local_settings(folder))


def load_folder(folder):
    """The settings kept in exactly this folder, a working folder of a task
    among them; relative paths still start from the main folder."""
    main = main_folder(folder)
    return Product(main, read_settings(folder), read_local_settings(main))


if __name__ == "__main__":
    import sys

    product = load()
    print(json.dumps({
        "folder": str(product.folder),
        "product": product.name,
        "plan": str(product.plan) if product.plan else None,
        "results": product.results,
        "temp": str(product.temp()) if product.temp() else None,
        "check_commands": list(product.check_commands),
        "files_without_build": list(product.files_without_build),
        "notes": {agent: str(path) for agent, path in product.notes().items()},
    }, indent=2))
    sys.exit(0)
