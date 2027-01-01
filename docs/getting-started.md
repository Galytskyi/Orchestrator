# Getting started

[← Back to the README](../README.md) · [How it works inside](inside.md)

## Two steps

**1. Write the plan.** In the folder of your project, write `docs/tasks/tasks.md`: the task cards
([how to write tasks](tasks-format.md)) and, if you want phases, `docs/tasks/phase-<N>.md` next to it
([how to describe phases](phases-format.md)). Files written straight into the folder of the project,
`tasks.md` and `phase-<N>.md`, are moved into `docs/tasks/` at the start of the run.

```
your-project/
└── tasks.md          ← your plan as task cards
```

**2. Run** in the folder of your project:

```bash
claude --permission-mode bypassPermissions "/orchestrator:run-tasks"
```

The orchestrator is a plugin of Claude Code: a folder with its skill, agents, hooks and scripts. For the command to work,
put this folder once where plugins are found by themselves: `%USERPROFILE%\.claude\skills\orchestrator\` (on Linux and
macOS: `~/.claude/skills/orchestrator/`).

Or, without that step, name the folder of the plugin at every start:

```bash
claude --plugin-dir <orchestrator> --permission-mode bypassPermissions "/orchestrator:run-tasks"
```

The same command goes on after a break: everything is taken from the status file.

The first start does the rest by itself:

| What | How |
|---|---|
| git | a folder without git becomes a repository on `main` with a first commit; the plan files are committed |
| the status server | with no server named, a bare git repository `<temp>/status-server.git`; the status file lives there, and every status change is a commit pushed to it, so two agents never take the same task |
| the temporary folder | `tmp` in the folder where the tasks are run, which git ignores (`.git/info/exclude`): the clone of the status server, the worktrees, the notes; the start says where it is |
| the first statuses | all the tasks of the plan are added at the first start |
| the place of the plan | `docs/tasks/tasks.md` in the project (a `tasks.md` in the folder of the project moves there with its `phase-<N>.md`); if it is not there, the orchestrator asks once where the plan is and keeps the answer in `orchestrator.json` |

What is of this machine only, the temporary folder and the status server, is kept in `.git/orchestrator.local.json`, out of sight and never in a commit.
During a run, `tasks.md`, `phase-*.md` and `problems.md` are not edited: a hook stops it.

**Read the result:** first `orchestrator-result.txt` in the folder of the project, a plain text file whose first line says
whether all is well (the same text as the last answer of the run); then, when you want more, `docs/results/<run>/problems.md` and the
report of the run in
`docs/results/<run>/` of the plan (`<orchestrator>/tools/run_report.py`).

Needs Claude Code, Git and Python (standard library only; Git Bash on Windows). The agents and the rules are written for the example
product: to build another one, adapt them and the check commands.

## Manual setup (optional)

Everything below is needed only when the defaults above do not fit.

<details>
<summary>The plan in a folder of its own, with a status server of your own</summary>

The plan can live in a planning repository next to the project, for example `../plan`, with `docs/tasks/` inside. Name it in
`orchestrator.json` at the root of the project:

```json
{ "plan": "../plan" }
```

When the planning repository has an `origin`, that `origin` is the status server, as before; `status_server` in `orchestrator.json`
names another one. `temp` there, or the variable `TASKS_TEMP_DIR`, names the temporary folder. The other fields of
`orchestrator.json` are described in `<orchestrator>/tools/product.py`.

| File in `docs/tasks/` | What it holds |
|---|---|
| `tasks.md` | the task cards; with phases, the cards of each phase and, if you want, its checkpoint card `KN` |
| `phase-N.md` | the description of phase N, with its check commands: the fenced block after the line `**Команды проверки.**` ("Check commands"; the label is fixed in `check_build.py`) |

The orchestrator keeps its own files with the reports, out of `docs/tasks/`: `docs/results/status.json`, the status of every
task, written by `status.py` and never by hand; and `docs/results/<run>/problems.md`, the blocked tasks and the findings for
later of the run.

</details>

<details>
<summary>Settings</summary>

In `.claude/settings.local.json` of the project, section `env` (not in git):

| Variable | What it sets | Default |
|---|---|---|
| `TASKS_TEMP_DIR` | the temporary folder | `temp` of `orchestrator.json`, else `tmp` in the folder where the tasks are run |
| `TASKS_TEST_EACH_TASK` | `on`: the tester builds and tests each task right after the developer makes it; `off`: no build at each task, the tester builds the phase once and checks all its tasks at once (only when the tasks run by phases) | `off` when the tasks run by phases, else `on` |
| `TASKS_RUN_BY_PHASES` | `on`: a branch for each phase, a review and a full check at its end; `off`: the plan runs as a list of tasks, straight into the run branch, with one review at the end | `on` when the plan has phases |
| `TASKS_ATTEMPTS_PER_TASK` | how many failed attempts block a task, a whole number from 1 to 9 | `2` |
| `TASKS_BUILD_LOCAL` | build and test on this machine; only the default works for now | `on` |
| `TASKS_TEST_RESULTS_FROM` | whose results decide that a task is done; only the default works for now | `local` |
| `TASKS_USE_JIRA` | `on`: mirror every status change in Jira (`TASKS_JIRA_URL`, `TASKS_JIRA_AUTH_FILE`, `TASKS_JIRA_STATUSES`); with `TASKS_JIRA_KEY`, the key of a project, the orchestrator opens the issues of the tasks and phases that have none by itself, with no question | `off` |
| `TASKS_STATUS_REPO`, `TASKS_PROBLEMS_FILE` | the clone of the status server; the problems file | the orchestrator passes them |

`TASKS_USE_GITHUB`, `TASKS_BUILD_GITHUB` and `TASKS_USE_ADO` exist, but only `off` works now; the other values of the build switches come
with GitHub.

A tracker is optional. When it is on (now only Jira, `TASKS_USE_JIRA`), the statuses of the tasks are copied there and
the commits of the run start with the keys of its issues; the tasks in `tasks.md` still need only their markers. When it
is off, the run works just the same and no tracker is named anywhere: not in commits, not in the reports.

</details>

<details>
<summary>A run without a window</summary>

One short session for each phase:

```bash
python <orchestrator>/tools/run_tasks.py        # claude -p "/run-tasks" per phase, TASKS_SESSION_PHASE=<N>
```

It does not prepare the project itself: start once with `/run-tasks` in a window, or set up the plan and the status server by hand.
`run_tasks.py` is tried so far only with a stand-in of the assistant in its tests.

</details>

<details>
<summary>The secret check</summary>

Install it once in the project: `cp <orchestrator>/tools/git-hooks/pre-commit.sh .git/hooks/pre-commit`.

</details>
