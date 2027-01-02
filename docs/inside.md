# How it works inside

[← Back to the README](../README.md) · [Getting started](getting-started.md)

- [The orchestrator](#the-orchestrator)
- [Who does what](#who-does-what)
- [How tasks are read](#how-tasks-are-read)
- [Two test modes](#two-test-modes)
- [Branches](#branches)
- [What happens when something goes wrong](#what-happens-when-something-goes-wrong)
- [Guard rails](#guard-rails)
- [Claude Code tools by file](#claude-code-tools-by-file)
- [The scripts under the skill](#the-scripts-under-the-skill)
- [The numbers of the run](#the-numbers-of-the-run)

## The orchestrator

<p align="center">
  <img src="../assets/how-it-works.svg" alt="Plan and task cards go into the orchestrator; code, merged branches and run reports come out; developer, tester and reviewer agents work below it" width="100%">
</p>

- **In:** a plan split into phases (`phase-N.md`) and task cards (`tasks.md`), each with its files, dependencies and a "Done when".
- **The orchestrator** is a Claude Code skill. It does no task itself: it takes ready tasks from a status file and gives each to a
  developer agent in its own branch and worktree. In mode `task` a `tester` agent builds and checks the task first, and then it is
  merged; in mode `phase` the task is merged untested and unbuilt, and one `tester` builds and checks the whole phase when no
  task is left to take ([two test modes](#two-test-modes)).
- **The rules are code, not memory:** statuses change only through `<orchestrator>/tools/status.py`; hooks stop the agents
  from editing statuses or skipping git hooks, and the orchestrator from ending its session while work is left.
- **Out:** a branch with every task merged, a review at the end of each phase, a list of problems for later, and a report of where the time
  and the tokens went.

## Who does what

| Who | When | What it does |
|---|---|---|
| **task-finder** | at the start, when `tasks.md` or a phase description changed | finds the marker of each task and the lines where it starts and ends ([how tasks are read](#how-tasks-are-read)) |
| **orchestrator** (the skill) | the whole run | takes the next ready task from the status file, starts the agents, merges, changes a status only through `status.py` |
| **developer** | one for each task | writes the code of its task in a branch and worktree of its own, commits, writes a report |
| **Explore** | while a developer works | reads the code for the next task and gives a short note to its developer |
| **tester** | after each task (mode `task`) or once for the whole phase (mode `phase`); a full run at the checkpoint only when it has fixes: without them the last check closes it | builds, runs the tests, checks the "Done when" of each card, gives the verdict "done" or "not done" |
| **reviewer** | once a phase, at its checkpoint, when every task of the phase is done; without phases, once at the end | reads every commit of the phase, lists important and minor findings |
| **card-checker** | at the checkpoint, for the next phase | reads the cards of the next phase against the code and lists what is wrong in them |

The real run used mode `phase`; the schemes of both modes and of a run without phases are in
[two test modes](#two-test-modes).

## How tasks are read

A person writes the tasks as they like: cards with headings, a numbered list, items of a backlog. The orchestrator does
not guess the form by code. At the start, the agent `task-finder` reads `tasks.md` and the phase descriptions and
finds only two things for each task:

- its **marker**: the short code a person gives it, in any form, such as `1.4`, `PBI 234` or `PRJ-66`. Markers are
  unique; inside a run the marker is the name of the task in commands, commits, logs and the report;
- the **lines** where the task starts and ends.

If it cannot find them, or two tasks have one marker, the run does not start. Everything else stays text: the developer
and the tester read the task as written. A key of a tracker written in the task is only text as well and is never read:
when the product mirrors its tasks to a tracker (now Jira, `TASKS_USE_JIRA=on`), the orchestrator opens the issues itself
and keeps their keys in the status file. Without a tracker no task has a key, and nothing else depends on it.

`status.py index` takes the result of the agent and checks it once more without reading the meaning: the lines exist,
tasks do not overlap, markers differ. Then it computes the **hash** of each task: SHA-256 of its lines in one form,
the same on Windows and Linux: UTF-8 without a byte order mark, line ends `LF`, no spaces at the ends of lines, no blank
lines at the edges of the task. The status file keeps two maps:

- **hash → task**: the tasks of the status file, each under the hash of its text, with its marker, status, attempts and
  its key in the tracker when there is one;
- **marker → hash**: built when the file is read; people and dependencies name a task by its marker, the code finds it
  through this map.

On a restart the hash tells what changed:

| The text of a task | What happens |
|---|---|
| did not change | the same hash: the task keeps its status |
| changed | a new hash: a new task in `todo`; the developer starts with "Done when" and either finishes what is missing, or sees that the work is there and changes nothing |
| is gone | the old entry is not deleted: it moves to the stale tasks of the file, as history |

When `tasks.md` and the phase descriptions did not change since the last start (the hash of all of them is in the
status file), the agent is not called at all. The folder of the tasks does not change while a run goes; to change a
task, stop the run, edit and start again.

**Phases have a hash too.** A phase has no status of its own: it is finished when its checkpoint is done. A phase
without a checkpoint card gets one from the orchestrator, a review card (`K<N>`, `K-<marker>`; `K-end` for the tasks
without a phase) that depends on all the tasks of the phase; a phase finished before it had one is finished when all
its tasks are done. A task of a phase starts only when every phase before it in `tasks.md` is finished. The hash of a phase is SHA-256 of its description (`phase-<marker>.md`, in the
same form as a task) and of the sorted hashes of its tasks. When a phase is finished, the status file notes its hash
under `phases`, a flat map next to the tasks: marker of the phase → the hash it was checked with, and whether it is
checked. Each task keeps its phase in a field `phase`; nothing is nested.

| After the check of a phase, a person changed | What happens on a restart |
|---|---|
| nothing | the same hash: the phase stays finished |
| its description, a task of it, or the list of its tasks | the phase is open again: a changed task is new by its own hash, the checkpoint goes back to `todo` and checks the whole phase once more against what it says now; the tasks that did not change keep their status |

A phase marker has any form, as a task marker: `1`, `MVP`, `R2`. A task whose text, marker and file name no phase stays
without a phase; it never joins a phase of a person and waits for no phase. The tasks without a phase are reviewed
once, at their end (`K-end`).

## Two test modes

`TASKS_TEST_EACH_TASK` in `.claude/settings.local.json` sets when the tester works: `on` is the mode `task`, `off` the mode
`phase`. The first claim of a phase writes the mode to the status file, and the mode does not change in the middle of the phase.
With `TASKS_RUN_BY_PHASES=off` the plan runs as a list of tasks, with one review at the end, and only `on` works.

<p align="center">
  <img src="../assets/run-by-phases-off.svg" alt="A run without phases: the tasks one by one, each in its own branch, built and tested, merged into the run branch; one review at the end" width="100%">
</p>

Without the switch the mode is `phase` when the phases get branches of their own, and `task` otherwise.

**`task`**: a tester after each task. The developer makes the task in one commit or more, with no build and no tests; the tester
builds it and runs the tests in the same branch. A task is merged only after its verdict "done". At the checkpoint, when the
reviewer finds nothing important, the check of the last task closes it, with no second full run.

<p align="center">
  <img src="../assets/run-each-task.svg" alt="Mode task: for each task a branch, the developer writes and commits, the tester builds and tests, the task is merged; at the end of a phase the reviewer, the fixes if needed, and the merge of the phase into the run branch" width="100%">
</p>

**`phase`**: the developer hands each task in without a build and without tests. The tasks of a phase are merged into the phase
branch one by one, untested and with no build, only a check for a conflict, and wait in "test"; the tasks that depend on them can start at once. When no task is left to take, one tester builds
the whole phase branch once and checks every card in one log. A task with "not done" goes back to its developer, and the next round checks it again; a task rejected as many
times as `TASKS_ATTEMPTS_PER_TASK` allows (2 when it is not set) is blocked. When the build of the whole branch fails, `check_build.py find` looks for the task that broke it: it builds the phase
with its tasks one by one, in the order they were merged, first with task 1 only, then with tasks 1 and 2, and so on; the first
task after which the build fails, while it passed before, goes back, the others wait with no attempt spent. In the
first phase nothing builds before its first task, so the search goes on until the build passes once. Usually nothing breaks, and the phase is built
once. After the tester, the reviewer reads the phase at its checkpoint.

<p align="center">
  <img src="../assets/run-phase-end.svg" alt="Mode phase: each task is merged into the phase branch with only a check for a conflict; at the end one tester builds the phase once and checks every card, then the reviewer, the fixes if needed, and the merge of the phase into the run branch" width="100%">
</p>

The check of a phase round by round, and the search for the task that broke the build:

<p align="center">
  <img src="../assets/run-find.svg" alt="The check of a phase: the tester builds the phase once; when it fails, the orchestrator builds the phase with its tasks one by one and finds the task that broke it; that task goes back to its developer, the others wait" width="100%">
</p>

The run in the README used `phase` in all five phases: the status file of the run records `phase` as the mode of phases 1 to 5,
and the logs of the run hold one tester log per phase, `check-phase-<N>-1-tester.md`, and no tester log of a single task.

## Branches

Every task gets a branch of its own, every phase gets a branch of its own, and nothing reaches the run branch before its phase passes its
checkpoint.

<p align="center">
  <img src="../assets/run-branches.svg" alt="Branches of a run: main, the branch of phase N from it, a branch for each task from the branch of the phase; after the checkpoint the branch of the phase is merged into main" width="100%">
</p>

The run branch is the branch the session starts on, `main` in the scheme and in the run of the README. Fixes of a review go to
`task/KN-fixes` and are merged into the phase branch the same way. A merge is always `--no-ff`, so each task shows in the history as
one merge commit.

<p align="center">
  <img src="../assets/branches.svg" alt="Branches of a run: the run branch, a branch per phase, a branch per task, a checkpoint before each phase is merged" width="100%">
</p>

## What happens when something goes wrong

- **Failed attempts up to the limit** (`TASKS_ATTEMPTS_PER_TASK`, 2 when it is not set) make a task `blocked`; its reason goes to
  `problems.md`, and the run goes on with the tasks that do not depend on it.
- **A hung developer** is found by its movement, not by the clock: no new files, commits or journal steps for 20 minutes
  (`HUNG_MINUTES`), and the task goes back to `todo` with one failed attempt. The same error again and again (`STUCK_REPEATS`) blocks it.
- **A conflict only in shared documents** (`README.md`, `CHANGELOG.md`, `docs/` …) costs no attempt: the task is rebased onto the
  merged work and handed in again.
- **A broken phase build**: `check_build.py find` builds the phase with its tasks one by one, in the order they were merged, and names
  the task that broke it ([the scheme](#two-test-modes)).
- **A break of the session**: the same start command goes on from `status.json`; the tasks that were in progress go back to
  `todo` with no failed attempt, however long the break was (`status.py resume`); after a compaction of the context a hook
  gives the orchestrator its rules back.
- **A larger task than its card**: the developer hands in what it did and how to split the rest; the task is blocked for a person.

## Guard rails

Hooks in `<orchestrator>/hooks/hooks.json`, one script `<orchestrator>/hooks/run_guard.py`:

| Rule | Hook |
|---|---|
| `status.json` is never edited by hand or by a shell command: only `status.py` changes a status | PreToolUse |
| During a run, `tasks.md`, `phase-*.md` and `problems.md` are not edited: a phase is not declared finished in a document | PreToolUse |
| During a run, the files of the run itself (the skill, the agents, the hooks, the settings, `<orchestrator>`) are not changed in any worktree | PreToolUse |
| `git commit --no-verify` (also `-n`), `--no-verify` of merge and push, `git -c … commit` and `core.hooksPath` are denied: they skip the secret check | PreToolUse |
| `git push --force` and `git reset --hard` are denied during a run, when nobody is there to answer; out of a run they pass without a question | PreToolUse |
| The orchestrator cannot end its session while a task can still be taken; after three refusals with no change of the status file it gives way | Stop |
| After a compaction of the context the orchestrator gets its rules back | SessionStart |
| The tester cannot stop before its log holds a complete verdict; the hook writes the verdict next to the log | SubagentStop |
| The start and the end of every agent, with its task, go to the events of the run for the report | PostToolUse, SubagentStop |

Also: `settings.json` always denies `git push`, `git tag`, `git reset --hard`, `gh`, `ssh` and `scp`; `status.py done` refuses a task
without a tester log that ends with `Verdict: done`; the git pre-commit hook `tools/git-hooks/pre-commit.sh`
stops a commit with a secret; the commit-msg hook `tools/git-hooks/commit-msg.sh`
stops a commit whose message breaks the format, checked by `tools/check-commit-msg.sh`.

## Claude Code tools by file

| Claude Code feature | Where | What it does |
|---|---|---|
| **Skill** | `<orchestrator>/skills/run-tasks/SKILL.md` | the orchestrator: start, take tasks, check and merge, checkpoint, end |
| **Subagents** | developer: `<orchestrator>/agents/developer.md` (Opus) | one task in its own branch and worktree: code, commits, a report; no build, no tests |
| | `<orchestrator>/agents/tester.md` (Sonnet) | builds, runs, checks "Done when"; only its log can mark a task done |
| | `<orchestrator>/agents/reviewer.md` (Opus) | once per phase, reads the commits of the phase, lists important and minor findings |
| | `<orchestrator>/agents/task-finder.md` (Sonnet) | at the start: the marker and the lines of each task in `tasks.md` |
| | `<orchestrator>/agents/card-checker.md` (Sonnet) | reads the cards of the next phase against the code and earlier runs |
| | built-in `Explore` | reads the code for the next task while a developer works |
| **Hooks** | `<orchestrator>/hooks/run_guard.py`, `.claude/hooks/format-cpp.sh` | the guard rails; clang-format after every C++ edit |
| **CLAUDE.md** | `CLAUDE.md` → `AGENTS.md`, `.claude/rules/` | build, tests and code rules; rules loaded by the kind of file |
| **MCP** | `POST /mcp` of the product, `mcp/README.md` | built by the run in phase 5: Claude lists, starts and stops stations |
| **Headless** | `<orchestrator>/tools/wait_agent.py` | the wait for the agents: returns as soon as one of them ends, at most after 4 minutes 30 seconds |
| `<orchestrator>/tools/run_tasks.py` | `claude -p` session for each phase |

The run also gave the product Claude Code tools of its own, on `main`: skills `build`, `run`, `station-up`, `station-down` and
agents `ocpp-expert`, `frontend-reviewer`.

## The scripts under the skill

| Script | What it does |
|---|---|
| `<orchestrator>/tools/status.py` | the status file: `index`, `init`, `next`, `claim`, `renew`, `test`, `done`, `reject`, `block`, `problem`, `times` …; every change is a commit pushed to the status server |
| `<orchestrator>/tools/check_build.py` | `run`: build and test a merge before it is committed; `find`: the task whose merge broke the phase |
| `<orchestrator>/tools/check_phase.py` | a phase is finished only when every task is done with a tester log |
| `<orchestrator>/tools/run_report.py` | `phases.md`, `agents.md`, `tokens.md`: time and tokens of each phase, task and agent |
| `<orchestrator>/tools/run_tasks.py` | a run without a window, one session per phase |

## The numbers of the run

<!-- run-agents:begin -->
Time of the agents, hours:minutes from their journals:

| Phase | Developers | Tester | Reviewer |
|---|---:|---:|---:|
| 1 | 1:15 | 0:11 | 0:07 |
| 2 | 2:32 | 0:18 | 0:11 |
| 3 | 1:12 | 0:24 | 0:08 |
| 4 | 1:09 | 0:15 | 0:09 |
| 5 | 0:45 | 0:15 | 0:08 |

The column adds up the time of all the developers of the phase.

<a id="tokens"></a>
**Tokens ≈** are all the tokens of the Claude Code journals converted to plain input: written by the model ×5, written to the
cache ×1.25, new input ×1, read from the cache ×0.05 (≈ 330 M tokens before the conversion).
<!-- run-agents:end -->

The full reports of the run, `phases.md`, `agents.md` and `tokens.md`, are kept in the repository of the product.
