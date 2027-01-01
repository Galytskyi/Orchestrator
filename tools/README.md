# The orchestrator

The orchestrator carries out the plan of a product by agents: it takes the
plan (phases and task cards), gives each task to a developer agent in its
own branch and working folder, has the tester check it, merges it, and goes
on to the end, through the checkpoints. What it gives back is the code in
the git repository of the product, the status file and the report of the
run. It is not a part of any product: it comes into the session of a
product as a plugin of Claude Code.

| Folder | What it holds |
|---|---|
| `.claude-plugin/plugin.json` | The manifest of the plugin `orchestrator` |
| `skills/run-tasks/` | The skill of the orchestrator: `/run-tasks`, or "выполни все задачи из tasks.md" |
| `agents/` | The agents of a run: `developer`, `tester`, `reviewer`, `card-checker`, `task-finder`; in a session they are `orchestrator:<name>` |
| `hooks/hooks.json`, `hooks/run_guard.py` | The hooks of a run: the status file is never edited by hand, the session does not end while work is left, the tester stops only with a complete verdict, the events of the agents; tests in `hooks/tests/` |
| `tools/` | The scripts below; tests in `tools/tests/` |

## A run

The session opens in the main folder of the product, with the plugin for
that session only (nothing is installed):

```sh
claude --plugin-dir <orchestrator> --add-dir <plan> --permission-mode bypassPermissions "/orchestrator:run-tasks"
```

Without a window, one session for each phase:

```sh
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/run_tasks.py
```

`run_tasks.py` is started from the main folder of the product and gives
each session `--plugin-dir` and `--add-dir` itself. From Git Bash a prompt
that starts with `/` is turned into a Windows path: start `claude -p
"/run-tasks"` by hand with `MSYS_NO_PATHCONV=1`; the script starts it from
Python and is not touched by that.

## The settings of the product

What is particular to a product is in `orchestrator.json` at the root of
its repository, tracked in git; `tools/product.py` reads it, and
`python <orchestrator>/tools/product.py` prints what the scripts read. A
relative path starts from the main folder of the product; `results` is a
path inside the plan. A field that is missing or empty takes its default.

| Field | What it holds | Default |
|---|---|---|
| `product` | the name of the product, for the texts | the name of the folder |
| `plan` | the planning folder: `docs/tasks/` with `tasks.md` and `phase-<N>.md`; `status.json` in `docs/results/`; the reports of the runs and their `problems.md` in `docs/results/<run>/` | required |
| `results` | the folder of the reports of the runs inside the plan | `docs/results` |
| `status_server` | the bare git repository that keeps the status file | the remote `origin` of the plan |
| `temp` | the temporary folder: the clone of the status server, the working folders of the tasks, the notes on the code | `TASKS_TEMP_DIR`, which wins over the field |
| `check_commands` | the check commands of a phase whose description has no block "Команды проверки" | none: such a phase fails its check |
| `files_without_build` | `fnmatch` patterns of the files whose change needs no build | `["*.md"]` |
| `build_commands` | a regular expression: the commands of the agents that the report counts as the build and the tests | the usual tool chains (`DEFAULT_BUILD_COMMANDS` of `product.py`) |
| `notes` | the note of the product for each agent of the run, `{"developer": <path>, "tester": ..., "reviewer": ..., "card-checker": ...}`: how the product is built and tested, its rules, what a run on this machine cannot check | no notes |

The switches of a run (`TASKS_TEST_EACH_TASK`, `TASKS_USE_JIRA` and the others below)
stay in `.claude/settings.local.json` of the product, section `env`: they
belong to one machine. `TASKS_PRODUCT_DIR` names the main folder of the
product when a script runs elsewhere.

The run branch is the current branch of the product; the status server has
a branch of the same name, which the planning folder follows. The clone of
the server for a run is `<temp>/status/<run>`; the report of a run is
committed there and pushed, and the plan gets it with `git pull --ff-only`.

## The scripts

Scripts that agents call when they carry out the tasks of a phase. They use
Python and only its standard library. Run them without the bytecode cache,
so that no `__pycache__` folder appears in the repository.

| Script | What it does |
|---|---|
| `status.py` | The status file of the tasks: which task can start, who took it, where and when, the lease of a task renewed by its movement (hung and stuck tasks), acceptance only with the tester log, the problems file in the clone (blocked tasks and other problems of the run), the times of the run |
| `jira.py` | The Jira mirror of `status.py`: repeats the moves of the tasks in Jira and opens, changes and closes the issues of the plan (`status.py jira`); `status.py` loads it only with `TASKS_USE_JIRA=on` |
| `check_phase.py` | Passes only when every task of a phase is done and checked by the tester |
| `check_build.py` | Builds and tests a folder with the check commands of a phase (`run`), for the merge of a task in mode `task` and of the fixes of a checkpoint, and builds no tree of files a second time: the tree of a branch checked already (`--same-as`), a tree in the file of checked trees (`--checked`), or one that differs from a checked tree only in documents and page files; builds the base, then the branch with its tasks one by one in the order they were merged, and names the first task after which the check fails (`find`) |
| `wait_agent.py` | The wait of the orchestrator for its agents: looks every 10 seconds at the journals of the agents it is given (and at a report or verdict file) and returns as soon as one of them ended, at most after 4 minutes 30 seconds; only looks, changes nothing |
| `run_tasks.py` | A run without a window: a new session of the orchestrator (`claude -p "/run-tasks"`) for each phase, one after another, while the status file shows the phases moving |
| `run_report.py` | The report of a run: where the time and the tokens of each phase, task and agent went, in `phases.md`, `agents.md` and `tokens.md` of the planning repository; made from the status history, the events of the run and the journals of the agents, after every phase and at the end |

The status file lives in the planning repository; its copy on a bare git
repository in a local folder is the one that counts. It keeps every task
under the hash of the text of the task: at the start of a run the agent
`task-finder` finds the marker and the lines of each task in `tasks.md`,
and `status.py index` checks them and keeps them with the hashes; a task
whose text did not change keeps its status after a restart, a changed one
is a new task, and the old entry stays as stale. A key of a tracker is
never read from `tasks.md`. The commands that change it work on their own clone of that
repository:

```sh
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/status.py --repo <clone> index --check
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/status.py --repo <clone> index --from <answer of task-finder>.json --commit
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/status.py --repo <clone> card "PBI 234"
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/status.py --repo <clone> next --phase 1
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/status.py --repo <clone> claim 1.2 --owner developer-1 --workspace task/1.2 --logs out/runs/<run>
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/check_phase.py --server --repo <clone> 1
```

In mode `task` the tester builds and tests a task in its own branch, and
`check_build.py` checks the merge into the target before it is committed;
when the target has not moved, the merge gives the tree of the task branch,
and `--same-as task/<id>-<name>` takes it as checked with no second build.
In mode `phase` the merge of a task is not built, only checked for a
conflict: the check of the
phase builds the branch once, and `find` names the task when it fails. Its check commands are the block "Команды проверки" (check
commands) of `phase-<N>.md`, or of the nearest earlier phase:

```sh
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/check_build.py --plan <clone> run --phase 1 --folder <folder>
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/check_build.py --plan <clone> find --phase 1 --branch main-phase-1 --base main --worktree <temp>/wt/<run>/search
```

One tree of files is checked once. With `--checked <file>` (the run keeps
it as `out/runs/<run>/checked-trees.txt`) every tree that passes is added
to the file, as `<tree> <key of the commands> <how>`, and a tree that is
there already is not built again. A tree that differs from the checked
tree of `--base` (by default `HEAD`, the target of a merge) only in files
that need no build (`files_without_build` of the settings of the product,
by default `*.md`) needs no build either. A folder with a change that is not committed, or with a new
file that is not added, is checked in full and not remembered; a broken
line of the file is skipped, so it can only make a check run:

```sh
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/check_build.py --plan <clone> run --phase 1 --folder <slot> --checked out/runs/<run>/checked-trees.txt --base <target>
```

`next` gives at most two tasks at once whose cards share no file. The
paragraph "Shared documents" of `tasks.md` ("Общие документы" in the
planning documents; a paragraph of its own, not an item of a list) names
the documents that almost every task changes, each in its own section,
such as `CHANGELOG.md`, `README.md` and `docs/`. The cards name them in
their files, but they do not keep two tasks apart; without the paragraph
every common file does. A merge conflict only in them is no failure:
`shared` tells whether the files of a conflict are all shared documents,
and `release` without `--failed` returns the task with its reason and no
attempt counted; its developer rebases the branch and resolves only these
files:

```sh
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/status.py --repo <clone> shared CHANGELOG.md docs/ui.md
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/status.py --repo <clone> release 4.4 --owner orchestrator --reason "conflict in shared documents with main-phase-4: CHANGELOG.md"
```

`problem` adds lines about a task to the problems file; `--text` may be
given several times, and all the lines go in one commit:

```sh
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/status.py --repo <clone> problem K4 --text "first finding" --text "second finding" --later
```

A task moves `todo` → `in_progress` (`claim`) → `test` (`test`, handed in)
→ `done` (`done`, only with a tester log whose last line is
`Verdict: done`, or that has `Verdict <id>: done` in the log of the check
of a whole phase and no `Verdict: done` without an id); the
tester sends it back with `reject`, and the second failed attempt blocks it.
`done` and the hook that stops the tester read the log with one function,
`read_tester_log` of `status.py`: the hook does not let the tester stop
before its log is complete (the build, the reason and the verdict, of each
card in the log of a phase) and writes what it read next to the log, as
`<log without .md>.verdict.json`; the orchestrator takes the verdict from
that file.
`to-test` lists the tasks that wait for the tester. Every claim is a take
with a number of its own, which `claim` prints (`claimed 1.2 for
orchestrator, take 3`): it names the report and the logs of that take. A
task that comes back with no failed attempt keeps its attempt, but its
next claim is a new take, so no take writes over the logs of another.

A task in progress fails by its movement, never by the clock. `renew`
looks at the signs: the files and the commits of its working folder (the
`--workspace` of the claim) and the new steps of the journal of its agent
(`--journal`). A task that moves keeps its lease however long it works;
nothing new for `HUNG_MINUTES` — it is hung, and the next changing command
returns it to `todo` as a failed attempt; the same error `STUCK_REPEATS`
times among the last `STUCK_WINDOW` steps of the journal — it is stuck, and
`renew` blocks it with that error. A claim with `--logs <folder>` names
the report of the developer of the take, `<id>-<take>-developer.md` there; once
that report is there (written after the claim), the developer is done, and
the task is never hung while the orchestrator merges and checks it:
`renew` answers `back`, and `test` or `release` take it from there. The
limits are at the top of `status.py`:

```sh
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/status.py --repo <clone> renew 1.2 --owner orchestrator --journal <journal of the agent>
```

Between two renews the orchestrator waits with `wait_agent.py`, not with
`sleep`: the notice that an agent finished reaches the orchestrator only
after its current call ends, so a long `sleep` wastes the rest of it. The
script returns as soon as an agent ends (the last turn of its journal is a
final answer) or the given file is there, and at most after 4 minutes 30
seconds, so the cache of the conversation (5 minutes) is kept:

```sh
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/wait_agent.py <agent id> [<agent id> ...] --file <logs>1.2-1-developer.md
```

The switch `TASKS_TEST_EACH_TASK` says when the tester checks the work (without the switch, `off`
when the tasks run by phases, `on` otherwise): `on`, the mode `task`, right after each task is handed in; `off`, the mode
`phase`, all the tasks of a phase before its checkpoint, while the next tasks of the phase start on top
of the work in the test. The developer hands a task in without a build
and without tests: in mode `task` the tester builds each task, in mode
`phase` the phase once. The
first claim of a phase writes its mode to the status file, and the mode
cannot change until the phase is finished or reset. With
`TASKS_RUN_BY_PHASES=off` only `on` works: `off` is taken as `on`.

The switch `TASKS_RUN_BY_PHASES` says where accepted work goes: `on`, into a
branch of its phase, which reaches the run branch only when the phase is
checked; `off`, straight into the run branch, and a plan with phases runs
as a plain list of tasks: no review after each phase, one review card
`K-end` at the end over every task that no checkpoint card covers. Without
it the cards decide: `on` when they hold at least one phase. `branch <id>` prints the branch the
work of a task is merged into, for example `main-phase-1` or `main`.

A tracker is optional: it only mirrors the run, and the run works fully
without it. One switch turns on each tracker; now there is only Jira, whose
code lives in `jira.py`, loaded only when its switch is on. With every
tracker off, no task has a key and no tracker is named anywhere: not in the
commits, not in `problems.md`, not in the report. With a tracker on, the
keys of its issues live only in the status file, and a commit of a run
starts with the key of its task.

The switch `TASKS_USE_JIRA` turns on the Jira mirror. The status file stays the
one source of truth; Jira only repeats it. With `TASKS_USE_JIRA=on`, after each
pushed change the script moves the issue of every moved task, the one that
`jira --apply` opened for it, through the Jira Cloud REST API (`jira.py`): a claim to
"In Progress", a hand-in to "Test", `done` to "Done", a reject or a release
back to "In Progress", a reset to "To Do". A blocked task goes to "Blocked"
when its issue has a transition there, or else gets the flag "Impediment";
in both cases the reason goes into a comment. The first claim of a task
gives an issue whose description is empty the whole text of its task, by
its lines in tasks.md, as plain paragraphs; a description written in Jira
stays. An issue that `jira --apply` opens gets that text at once. Every move but a reset adds a short comment:
taken by whom and which attempt, handed in for the test, the reason of a
return to the queue (a reject by the tester, a release, a hang), and at
`done` the minutes from the first claim, the attempts and the commits of
the task: those in its working folder whose message starts with its key,
made since the first claim. A task without a key is left alone. `TASKS_JIRA_URL` gives the address, `TASKS_JIRA_AUTH_FILE` a file outside
git with the account email on the first line and the API token on the
second, `TASKS_JIRA_STATUSES` other names of the statuses. A failure of Jira
never stops the run: the status change stays, a warning goes to the error
output and a minor finding to the problems file. The tests,
`tools/tests/test_jira.py`, use a fake Jira on this machine.

Every comment starts with the marker of its task. With `TASKS_JIRA_KEY`, the
key of a project such as `PRJ`, the command `jira` shows what Jira lacks to
repeat the plan and changes nothing: the issues to open for the tasks and
phases that have none, in which status, and the issues to change or close.
It first checks the access: the account, the project and the rights to
create, edit, move and comment issues. `jira --apply` does it: a phase is
an epic, a task an issue of type Task under it, named "<marker> <title>"
and described by the text of the task; each goes straight to the status
it has now, and its key is kept in the status file, in the entry of the
task or the phase, so tasks.md needs no key; a key written in tasks.md is
not read. Later changes of the plan:
a task whose text changed and whose marker stayed keeps its issue, which
gets the new text and goes back to work with a comment; when the issue
cannot take the new text, it is closed with a comment and the task gets a
new issue. A task or a phase gone from the plan has its issue closed with a
comment, never deleted; a task moved to another phase moves under the issue of that
phase. What Jira did is written to the git folder of the clone after every
action, so that issues opened before a push that failed are kept by the
next `jira`, not opened again. `key <id>` prints the key of a task, empty
when it has none.

Where the work is built and whose results decide that a task is done are
two separate settings. `TASKS_BUILD_LOCAL` (`on` by default) and
`TASKS_BUILD_GITHUB` (`off` by default; needs `TASKS_USE_GITHUB=on`) turn the
builds on; `TASKS_TEST_RESULTS_FROM` (`local` by default) lists the places whose
results count. For now only the defaults work: GitHub is not connected
yet, so any other value stops the script before it reads or changes
anything (no place building, a listed place that does not build, or
`TASKS_BUILD_GITHUB=on` without `TASKS_USE_GITHUB=on`). A place that builds but
is not listed will give a hint once GitHub is connected; nothing does it
now.

The time and the tokens of a run are kept without anybody writing them.
During a run the hooks of `hooks/run_guard.py` add the start and
the end of every agent to `out/runs/<run>/events.jsonl`, one line of JSON
each, with the task of its job (the lines `Task:`, `Tasks:` and `Phase:`
that the orchestrator puts first) and the path of its journal;
`check_build.py` with `--log` adds the start, the end and the exit code of
each check to `events.jsonl` in the folder of the log. `run_report.py`
reads them with the status commits and `problems.md` of the clone, the
cards (`read_cards` of `status.py`), the merges of the phases on the run
branch, the logs of the merges and the journals of the agents and of
every session of the orchestrator, and writes the report into
`docs/results/<run>/` of the clone; `--commit` commits it and
pushes it to the server. The time of an agent is split by its journal:
the model, the build and the tests, the mechanical checks, other
commands, waiting. The column "Tokens, ≈" weighs the kinds of tokens by
`WEIGHTS` at the top of the script (output ×5, writing to the cache ×1.25,
new input ×1, reading from the cache ×0.05); each file of the report
explains it with the first task of the run. Times are local. A run of an
older version had no events: `--session <folder of the session>` reads
it from the files the assistant keeps next to the journals, only to
compare with an old report:

```sh
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/run_report.py --repo <clone> --phase 1 --commit
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/run_report.py --repo <clone> --run main --session <folder of the session> --out <folder>
```

A run without a window goes one phase to a session, so that no
conversation of the orchestrator grows over the whole run.
`run_tasks.py` clones the status server into
`<temp>/status/<run>` (`TASKS_TEMP_DIR` from the section `env` of
`.claude/settings.local.json`, or `temp` of `orchestrator.json`; the server
is `status_server`, or the remote `origin` of the plan), adds the tasks of the cards (`status.py init --all --commit`),
and takes the first phase that `status.py phases` does not show as
`finished`. For it, it starts `claude -p "/run-tasks" --plugin-dir
<orchestrator> --add-dir <plan> --permission-mode bypassPermissions
--output-format stream-json --verbose` in the folder of the product,
with `TASKS_SESSION_PHASE=<phase>` and
`CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS` of two hours: a session without a
window waits for its agents after its last turn only that long. The
variables of a running session of the assistant (names that start with
`CLAUDE`) are not passed on. The skill then works on that phase only, and
the stop hook holds the session while a task of the phase can be taken,
is in progress or in the test, or the phase is finished but its branch is
not merged; the tasks of other phases do not hold it. After the session
the script reads the phases again: a finished phase gives the next one; an
open phase whose status file moved is started again, a failed session
once more, at most `MAX_SESSIONS_OF_A_PHASE` sessions; a phase that is
`waiting` (blocked), or did not move, ends the run. Every session is a
line of `out/runs/<run>/sessions.jsonl` (phase, number, session id, start,
end, the cost the assistant estimates, exit code, the last line of the
answer: `Phase <P>: closed` or `Phase <P>: not closed: <why>`), its output
is `session-<P>-<k>.jsonl` there; the script ends with a table by phase.
The script changes no status itself, so after Ctrl+C or a failure it is
simply started again: the next session goes on from `status.json`.

```sh
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/status.py --repo <clone> phases
PYTHONDONTWRITEBYTECODE=1 python <orchestrator>/tools/run_tasks.py
```

The tests build their own bare repositories in the temporary folder of the
system; the tests of `run_tasks.py` start a stand-in of the assistant,
never the assistant itself:

```sh
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tools/tests -v
```

With pytest, also without its cache:

```sh
PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider tools/tests
```

The tests of the hooks, from the root of the orchestrator:

```sh
python -B -m unittest discover -s hooks/tests
```
