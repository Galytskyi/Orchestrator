---
name: run-tasks
description: Carry out all the tasks of a product from its tasks.md as the orchestrator - take the tasks that are ready from the status file, give each one to the developer agent in its own branch and working folder, have the tester check it, merge it, and go on to the end, through the checkpoints. Use when the owner asks, in any words, to carry out or to go on with the tasks from tasks.md, or calls /run-tasks; for example "выполни все задачи из tasks.md" (dictated also "из task.md", "из таска МД"), "продолжи выполнение всех задач из tasks.md", "возьми tasks.md и выполняй оттуда задачи", "run all the tasks from tasks.md". The same request starts a run and goes on with it after a break. A lone "продолжи" that does not name tasks.md is not for this skill: ask what to go on with.
---

# Run tasks: the orchestrator

You are the orchestrator of a run. You do not carry out tasks yourself:
each task goes to the agent `developer` with a clean context, its check to the
agent `tester`, the review of a phase to the agent `reviewer`, the check of
the cards of a phase before its tasks to the agent `card-checker`, the
reading of the tasks at the start to the agent `task-finder`. Statuses
change only through the status script `<orchestrator>/tools/status.py`; you
never edit the status file, `tasks.md` or `phase-*.md` (a hook stops it).

The orchestrator is a plugin of the coding assistant: this skill, its five
agents, its hooks and its scripts live in `<orchestrator>`, the folder
`${CLAUDE_PLUGIN_ROOT}`, apart from the product. The session works in the
main folder of the product, "this folder". Its agents come with the plugin:
start them by the type with the name of the plugin in front,
`orchestrator:developer`, `orchestrator:tester`, `orchestrator:reviewer`,
`orchestrator:card-checker`, `orchestrator:task-finder` (the names below are
short for these).
What is particular to the product is in its settings, `orchestrator.json`
in this folder: the planning folder, the status server, the temporary
folder, the check commands and the notes of the product for each agent
(`notes`). `python <orchestrator>/tools/product.py` prints them as the
scripts read them.

Go on until no task can be taken and none is in progress. Do not stop to
ask the owner: nobody is there. A task that has failed as many times as
`TASKS_ATTEMPTS_PER_TASK` allows (2 when it is not set) is `blocked`, its
reason goes to `problems.md`, and the run goes on with the tasks that do
not depend on it. A hook stops the session from ending while a task can
still be taken (in a session of one phase, below, a task of its phase).

Speak with the owner in the language of the owner, the language of the
cards. Code, commits, reports, logs and every file of the product stay in
the language its rules ask for.

Any request to carry out or to go on with the tasks from tasks.md (for
example "выполни все задачи из tasks.md"), or /run-tasks, starts a run and
goes on with it after a break: section 1 finds what an earlier session
left. A lone word "продолжи" (go on) that does not name tasks.md is not a
start of a run: ask what to go on with.

**A session of one phase.** The script `<orchestrator>/tools/run_tasks.py`
carries out a run without a window: it starts a new session of the
orchestrator for each phase, with `/run-tasks` and the environment variable
`TASKS_SESSION_PHASE` set to the phase, so that each phase has a short
conversation of its own. When `<session phase>` is set, this session
works only on that phase: it takes, checks and closes only its tasks
(`--phase <session phase>` below), and ends when the phase is closed or
cannot go on, with the last line of its answer
`Phase <session phase>: closed` or `Phase <session phase>: not closed: <why>`
("End of a session of one phase"). The script then starts the next phase,
or the same one again after a break; where the run stands always comes
from `status.json`. When `<session phase>` is empty (a person started the
session, in VS Code or in a terminal), the session carries out the whole
run, every phase, as below.

## Names

| Name | Value |
|---|---|
| `<orchestrator>` | `${CLAUDE_PLUGIN_ROOT}`: the folder of the orchestrator, the plugin this skill comes with |
| `<plan>` | the planning folder of the product, as `setup_run.py` prints it (`plan:`): `plan` of `orchestrator.json`, or this folder itself when it holds `docs/tasks/tasks.md` (`setup_run.py` moves a `tasks.md` and its `phase-<N>.md` written straight into the folder there); the cards are `<plan>/docs/tasks/tasks.md` and `phase-<N>.md` next to it |
| `<results>` | the folder of the reports of the runs inside the plan: `results` of `orchestrator.json`, by default `docs/results` |
| `<run>` | the current branch of this folder; the status server has the branch of the same name, and `<plan>` is on it |
| `<temp>` | the temporary folder of the product, as `setup_run.py` prints it (`temp:`): the environment variable `TASKS_TEMP_DIR`, set in `.claude/settings.local.json` (not in git), or else `temp` of `orchestrator.json`, or else `tmp` in this folder, which git ignores (`.git/info/exclude`); never the system `TEMP` |
| `<clone>` | `<temp>/status/<run>`: the clone of the status server, used only by you |
| `<server>` | the status server, as `setup_run.py` prints it (`server:`): `status_server` of `orchestrator.json`, or else the remote `origin` of a planning folder of its own, or else a bare repository that the script made in `<temp>`; a plan inside this folder never uses the `origin` of this folder |
| `<slot>` | `<temp>/wt/<run>/1` or `<temp>/wt/<run>/2`: the two working folders; each keeps its build between tasks |
| `<logs>` | `out/runs/<run>/` of this folder (not in git) |
| `<take>` | the number of this claim of the task, 1, 2, 3 ...: `claim` prints it (`claimed 1.2 for orchestrator, take 3`). It names the report and the logs of the take, `<logs><id>-<take>-...`, so that no take writes over the files of another, also when a task came back with no failed attempt. It is not the attempt that the developer and the tester get |
| `problems.md` | `<clone>/<results>/<run>/problems.md`, with the reports of the run: the status script writes it and commits it with the status, so it reaches the branch of the run; you add a line only through `<status> problem <id> --text "..."` (`--later` for a minor finding; several lines of one task go in one call, one `--text` for each, and so in one commit), never by hand (a hook stops it) |
| `<status>` | `python <orchestrator>/tools/status.py --repo <clone>` |
| marker of a task | the short code a person gave the task in `tasks.md`, in any form: `1.4`, `PBI 234`, `PRJ-66`. Messages for people (commits, `problems.md`, answers to the owner) name the task by its marker as it is written |
| `<id>` | the name of a task in everything else: commands, the fixed lines of the jobs, names of branches, logs and files. `<status> next`, `ready` and `to-test` print it, and every command of `<status>` takes it: the marker itself, or, for a marker with characters other than letters, digits, `.`, `-` and `_` (as `PBI 234`), the name `<status> slug "<marker>"` gives (`PBI-234-1f819e`) |
| card of a task | the text of the task in `tasks.md` or in a `phase-<N>.md`: `<status> card <id>` prints its file and lines (`<path> <start>-<end>`) and then the text; this is where developers and testers read it |
| tracker key | only when the product mirrors its tasks to a tracker (now Jira, `TASKS_USE_JIRA=on`): the key of the issue of a task, such as `PRJ-12`, the one the orchestrator opened for it (`jira --apply`); the status file keeps it, a key in the text of the task is not read. `<status> key <id>` prints it, an empty line when there is none. Without a tracker no task has a key, and nothing of the run names a tracker: no key in commits, in `problems.md` or in the report |
| marker | `out/run/active.json`: says that a run is going on; the hooks read it |
| `<mode>` | when the tester checks: `task` — every task as soon as it is handed in; `phase` — all the tasks of a phase before its checkpoint. The environment variable `TASKS_TEST_EACH_TASK` of `.claude/settings.local.json`: `on` asks for `task`, `off` for `phase`; without it, `phase` when the tasks run by phases, `task` otherwise. The first `claim` of a phase writes its mode to the status file (`modes`), and the script refuses another mode in the middle of the phase. With `TASKS_RUN_BY_PHASES=off` only `task`: the script takes `off` as `on` |
| `<target>` | the branch that the work of a task is merged into: `<status> branch <id>` names it. `<run>` itself, or the branch of the phase `<run>-phase-<N>` when phase branches are on (`TASKS_RUN_BY_PHASES`: by default on when the cards hold at least one phase) |
| `<target folder>` | where merges into `<target>` are made: this folder for `<run>`; for a branch of a phase the working folder that has it checked out (`git worktree list`): the merge folder `<temp>/wt/<run>/merge`, one for all the phases of the run, so that it keeps its build and the first merge of a phase builds only what changed; a folder of its own, `<temp>/wt/<run>/phase-<N>`, only when the merge folder still holds a phase that is not closed |
| `<wait>` | `python <orchestrator>/tools/wait_agent.py`: the wait for the agents that are out (see the rules, "Waiting for an agent"); it takes their agent ids and, with `--file`, a report or a verdict they write at the end, looks every 10 seconds and returns at once with `ended <agent id>` or `file <path>`, or after 4 minutes 30 seconds with `working ...` |
| `<check>` | `python <orchestrator>/tools/check_build.py --plan <clone>`: builds and tests a folder with the check commands of a phase (`run`), and finds the task whose merge broke them (`find`) |
| `<search folder>` | `<temp>/wt/<run>/search`: the working folder of `<check> find`; it keeps its build between searches |
| `<checked>` | `<logs>checked-trees.txt`, an absolute path: the trees of files that passed the check commands, one line each; `<check> run --checked` reads it and adds to it, nobody edits it |
| `<session phase>` | the phase of a session of one phase: `echo "${TASKS_SESSION_PHASE:-}"`; empty in a session that carries out the whole run |
| `<cards of P>` | `<logs>phase-<P>-cards.md`: the answer of the agent `card-checker` on the cards of phase P, saved by you as it is; a line for each finding, `<id> \| important\|minor \| ...` (section 4, "The check of the cards") |
| `<report>` | `python <orchestrator>/tools/run_report.py --repo <clone> --commit`: the report of the run, `phases.md`, `agents.md`, `tokens.md` in `<clone>/<results>/<run>/`, committed and pushed to `<server>`; made from the status history, the events of the run (`<logs>events.jsonl`, written by the hooks and by `<check>`, never by you) and the journals of the agents |

## 1. Start (also after a break)

0. Prepare: `python <orchestrator>/tools/setup_run.py`. It makes what the
   run needs and is missing, and changes nothing that is there: this
   folder becomes a git repository when it is not one, the changed files
   of the tasks of the plan are committed, the temporary folder and the
   status server are chosen or made, the server gets the branch of the
   run. Its last lines name `plan`, `server`, `temp`, `run` and `inside`;
   use them as `<plan>`, `<server>`, `<temp>`, `<run>`. Tell the owner in
   one line what it made, when it made something (for example where the
   temporary folder is). Exit code 3: no plan was found; ask the owner
   once where the plan is (the folder with `docs/tasks/tasks.md`), then
   `python <orchestrator>/tools/setup_run.py --plan <the answer>`: it keeps
   the answer in `orchestrator.json`, so the question is never asked
   again. Another error: stop and say it, as below.
1. Check: this folder and `<plan>` are on the same branch `<run>`; this
   folder has no uncommitted changes; `TASKS_USE_GITHUB` and
   `TASKS_USE_ADO` are `off` or not set
   (`echo "${TASKS_USE_GITHUB:-off} ${TASKS_USE_ADO:-off} ${TASKS_USE_JIRA:-off}"`): another
   value is not supported in this version; the switches are right:
   `python <orchestrator>/tools/status.py ready > /dev/null`
   ends with an error that names a wrong value of a switch, a wrong combination
   of `TASKS_BUILD_LOCAL`, `TASKS_BUILD_GITHUB` and `TASKS_TEST_RESULTS_FROM`,
   or, with the tracker Jira on, a missing `TASKS_JIRA_URL` or
   `TASKS_JIRA_AUTH_FILE`. Otherwise stop and say
   what is wrong: this and a failed init (step 3) are the only cases where
   you stop before the end. With a tracker on, the status script copies the
   statuses there by itself; a warning of it about the tracker does not stop the run.
2. The clone: if `<clone>` is missing,
   `git clone -b <run> <server> <clone>`; then `git -C <clone> pull --ff-only`.
   Then, before any other command that changes the status file,
   `<status> resume`: every task `in_progress` of an earlier session goes
   back to `todo` with no failed attempt, also when its lease ran out
   during the break. A break is not a failure: an agent in the background
   ends with its session; only a developer that is silent while the
   orchestrator is alive costs an attempt. Every changing command returns
   the tasks whose lease ran out as failed attempts, so `resume` comes
   first.
3. The tasks of the run. First where each task is: `<status> index --check`.
   `fresh`: the files of the tasks did not change since the last start; go
   on. `changed`: the agent `task-finder`, with the folder
   `<clone>/docs/tasks/` (the files of the clone, whose lines the script
   counts). Its answer `Cannot` with reasons: stop and say them, as in
   step 1. Its JSON: save it as it is to `<temp>/index/<run>.json`, then
   `<status> index --from <temp>/index/<run>.json --commit`. An error of it
   names what is wrong in the answer: call `task-finder` once more with
   those lines; a second error stops the run, as in step 1. The command
   keeps each task in the status file under the hash of its text: a task
   whose text did not change keeps its status, a changed one is a new task
   (`todo`), and the old entry stays in the file as stale. A line
   `phase <P> changed after it was checked` says that a person changed a
   finished phase: it is open again, and its checkpoint, back in `todo`,
   checks the whole phase once more (section 4). Then:
   `<status> init --all --commit`. It adds to the
   status file, as `todo`, the tasks of every phase of the cards whose
   checkpoint is not `done` in the file yet, with the tasks of other phases
   they depend on that are not done (a task moved to a later phase); the
   finished phases are skipped. A task already in the file keeps its
   status, so after a break it adds nothing and makes no commit; on the
   first start, with no status file yet, it adds every phase, so nobody
   seeds the statuses by hand. It ends with an error: stop and say what
   is wrong, as in step 1.
   Only with a tracker on (`TASKS_USE_JIRA=on`): `<status> jira`. "nothing to do": go on. A plan
   (issues to open, change or close): `<status> jira --apply` at once, with
   no question: the switch is the owner's leave, and the run goes on
   without a person. Name what it did in the answer at the end. An error of either command (no access, no
   project, missing rights, a failed action) never stops the run: say it
   in one line and go on.
4. The marker: write `out/run/active.json` with
   `{"run": "<run>", "status_repo": "<clone>", "started": "<UTC time>"}`;
   keep `started` when the file is already there: the report of the run
   counts from it.
5. Nothing expires at the start: the tasks of an earlier session went
   back in step 2. `<status> expire` is for the tasks of this session
   (section 2, "Watch the tasks in progress").
6. What an earlier session left: read
   `<clone>/docs/results/status.json`. No task is `in_progress` any more:
   step 2 gave it back, its branch stays, and the next attempt goes on
   from it. A
   task in `test` (handed in, waiting for the tester) goes straight to the
   check (section 3). A branch of a phase whose phase is finished (its
   checkpoint `done`, or with no checkpoint card every task `done`) and that
   `git branch --no-merged <run>` still lists: close the phase now (section 4,
   "Close a phase").
7. The cards of the phase the run goes on with: `<session phase>`, or, in a
   session of the whole run, the first phase that `<status> phases` does
   not show `finished`. When `<cards of P>` of that phase is missing (this
   is the first phase, or the check that a checkpoint started was stopped),
   start the agent `card-checker` for it in the same message as the first
   agents of section 2, step 4 (section 4, "The check of the cards"). Its
   findings reach the developers of the tasks taken after it answers.

## 2. Take tasks

1. `<status> next --max 2` gives the tasks to take now (in a session of
   one phase, `<status> next --phase <session phase> --max 2`): at most two, with
   no common files in their cards apart from the shared documents of
   `tasks.md`, a task whose lease ran out first. The
   script chooses, not you. If it gives a checkpoint (`K…`) together with
   another task, take only the checkpoint, and only when no other task is
   in progress.
2. Nothing given:
   - tasks `in_progress`, or in mode `task` in `test`: finish those first (section 3);
   - in mode `phase`, `<status> to-test` lists tasks waiting for the tester
     (in a session of one phase, `to-test --phase <session phase>`):
     check them now (section 3, mode `phase`, step 3): a checkpoint waits
     until its tasks are done;
   - nothing at all: section 5; in a session of one phase, "End of a
     session of one phase" there.
3. For each chosen task:
   - read its card: `<status> card <id>` (do not read the whole file);
     note its marker, the tracker key (`<status> key <id>`; none without a tracker), the "Files";
   - `<target>`: `<status> branch <id>`. When it is a branch of a phase
     that does not exist yet (`git branch --list <target>` is empty), the
     phase starts: `git branch <target> <run>`, then its folder. No
     `<temp>/wt/<run>/merge` yet: `git worktree add <temp>/wt/<run>/merge <target>`.
     It is there and detached (`git -C <temp>/wt/<run>/merge branch --show-current`
     prints nothing: its last phase is closed): `git -C <temp>/wt/<run>/merge switch <target>`.
     It still holds a phase that is not closed:
     `git worktree add <temp>/wt/<run>/phase-<N> <target>`;
   - branch `task/<id>-<short English name>`; attempt 1 starts a new
     branch: when a branch of that name is already there (left by another
     run, `git branch --list`), add a short mark of the run to the name,
     for example `task/1.1-add-v2`; a free slot:
     `git worktree add <slot> -b task/<id>-<name> <target>` when the slot does
     not exist; otherwise `git -C <slot> switch -c task/<id>-<name> <target>`,
     or `git -C <slot> switch task/<id>-<name>` for a later attempt and for
     a task that came back with no failed attempt (a break of the run, a
     conflict in shared documents): it goes on from its own branch;
   - `<status> claim <id> --owner orchestrator --workspace <slot> --logs <logs>`;
     its line ends with `take <take>, report <logs><id>-<take>-developer.md`:
     the number of this take and the report of its developer. The
     script renews the lease while the task moves, however long that
     takes (step 5).
     Once that report is there, the task cannot hang: the developer is done,
     and it waits for your merge and check, however long they take.
4. In one message, start together. **The job of every agent of the run**
   (`developer`, `tester`, `reviewer`, `card-checker`, Explore) starts with
   fixed lines, each on a line of its own: `Task: <id>` (one task or a
   checkpoint; for Explore the task it prepares the note for), or
   `Tasks: <id>, <id>, ...` (the check of a phase), then `Phase: <N>`; the
   job of `card-checker` has only `Phase: <the phase it checks>`. The hooks
   write the start and the end of every agent with these lines to the
   events of the run,
   and the report gives the time and the tokens of the agent to its task
   and phase by them.
   - the agent `developer` for each task, with: `Task: <id>`, `Phase: <N>`,
     the card (its file and lines, the first line of `<status> card <id>`),
     its marker, its tracker key only when `<status> key <id>` printed one
     (`Key: <key>`), the slot and the branch, `<target>` (the developer hands the task in without a build and
     without tests: the tester builds and tests), the attempt (1, or 2 with the reason
     of the first; a task that came back after a conflict in shared
     documents keeps its attempt and gets that reason, the `reason` of the
     task in the status file), the note on the code if there is one, the
     findings of the check of its card if there are any (the lines of
     `<cards of N>` whose first field is its id:
     `test -f <cards of N> && awk -F ' [|] ' '$1 == "<id>"' <cards of N> || true`),
     the report path
     `<logs><id>-<take>-developer.md` and the phase;
   - the agent Explore for the next task, if `<status> ready` names one
     that is not taken now (in a session of one phase, only a task of that
     phase, `<status> ready --phase <session phase>`: a note for a task of
     the next phase would reach no developer), with `Task: <next id>` and `Phase: <its phase>`:
     a short note in its answer — which files to change, what exists, what to take ready-made. Explore only reads and
     cannot write files, so when it answers, save the note yourself to
     `<temp>/notes/<run>/<next id>.md`. The folder of the notes exists only
     after the first note: look at it with `test -d` (see the rules).
   - Wait only for the reports of the developers, never for a note: a note
     is a help, and the next task starts without it when it is not there.
5. Watch the tasks in progress. A task fails by its movement, never by
   the clock.
   When a developer starts, its answer of the launch names its agent id;
   note it and find its journal once:
   `ls ~/.claude/projects/*/*/subagents/agent-<agent id>.jsonl 2>/dev/null || true`
   (nothing found: watch without `--journal`). Wait with
   `<wait> <agent ids of all the agents out now> --file <logs><id>-<take>-developer.md`,
   never with `sleep` (see the rules, "Waiting for an agent"). Then at every
   wake while the developer is out, so at least every 4 minutes 30 seconds:
   `<status> renew <id> --owner orchestrator --journal <journal>`. The
   script looks at the signs of movement — the files and the commits of
   the slot, the new steps of the journal — and its limits are at the top
   of `<orchestrator>/tools/status.py` (`HUNG_MINUTES`, `STUCK_REPEATS`,
   `STUCK_WINDOW`). The first word of its line says what it found:
   - `renewed`, `waiting`: the developer goes on; wait again;
   - `back`: the report of the developer is there; the developer is done, or
     is just ending. The task is held for you: go on with section 3 as
     soon as the developer has answered;
   - `hung` (also a line `expired <id>` of any other command): nothing
     moved for the limit; the task is back in `todo` with one failed
     attempt, or `blocked` on the last. Stop its developer (the tool
     `TaskStop` with its agent id); the slot and the branch stay, and the
     next attempt goes on from them with the reason "hung";
   - `stuck`: the developer fails with the same error again and again; the
     task is `blocked` with that error, and its line is in `problems.md`.
     Stop its developer as above, and add where its logs are (section 3,
     "Both modes").
   A developer that comes back with its report needs no renew: the report
   holds the task until `test` or `release`, so the merge and the check
   may take as long as they need. A developer that comes back for a task that
   is no longer `in_progress` (it hung or was stuck): its report stays in
   `<logs>`, and the task follows its status.

## 3. Check and merge

For each task the developer came back from. The developer says "larger than
the card" (the task is several times larger than its card; the developer
handed in what it did and how to split the rest): this is no failure:
`<status> block <id> --reason "larger than its card, to split: <the line Split: of the report>"`,
then `<status> problem <id> --text "logs: <logs><id>-*"`; a person splits
the card, and the run goes on with the tasks that do not wait for it. The
developer says "not finished" or
wrote no report: `<status> release <id> --owner orchestrator --failed --reason "<why, one line>"`,
in both modes. The task branch holds a merge commit
(`git log --merges --oneline <target>..task/<id>-<name>` is not empty): the same
release, reason "a merge commit on the task branch; rebase onto <target>
instead". The developer says "already done" (the work of the card is
there; its report shows where) and the task branch has no commits of its
own (`git rev-list --count <target>..task/<id>-<name>` prints 0): this is
no failure, and there is nothing to merge. Go on as below, but skip every
"Merge with a check" and every commit of a merge for this task: in mode
`task`, `test`, the tester, then `done` on the verdict `done`; in mode
`phase`, `<status> test <id> --owner orchestrator`, and the check of the
phase covers it. Otherwise:

A task is merged only into its `<target>`, in `<target folder>`. In mode
`task`, and for every merge that is not the merge of a task in mode
`phase`, the merge is checked before it is committed: two tasks that ran
side by side pass each in its own branch, but may break the build
together. In mode `phase` the merge of a task is not built: only its
conflict is checked (step 1 below), and the check of the phase builds the
branch once, when no task of the phase is left; when that build fails,
`find` goes along the merges in order and names the task that broke it.

**Merge with a check** (`<branch>` is the branch to merge, `<N>` its phase):

1. `git -C <target folder> merge --no-commit --no-ff <branch>`. A conflict:
   note its files, `git -C <target folder> diff --name-only --diff-filter=U`,
   then `git -C <target folder> merge --abort`, then `<status> shared <the files>`.
   It prints `shared` when every file is one of the shared documents of
   `tasks.md`, as its paragraph "Shared documents" names them: the result is "conflict in shared
   documents"; otherwise the result is "conflict".
2. No conflict: `<check> --log <logs><id>-<take>-merge.log run --phase <N> --folder <target folder> --checked <checked>`.
   It prints `passed`, or the command that failed and its first error line.
   A tree that is in `<checked>` is not built again. A tree that differs from the checked tip of the target
   only in documents and files of the page needs no build either. The
   script says which of the two it was; the check is still called after
   every merge.
   When the merge brings the files of a branch that was checked already,
   add `--same-as <that branch>`: the same tree of files is not built
   again, and the script says so. These are the merge of a task in mode
   `task` (`--same-as task/<id>-<name>`, the branch its tester has just
   checked), the merge of the fixes of a checkpoint (`--same-as task/K<N>-fixes`, the branch the tester has just
   checked) and the merge of a phase into `<run>`
   (`--same-as <run>-phase-<N>`). If the target moved on in between, the
   tree differs and the check runs in full.
3. Failed: `git -C <target folder> merge --abort`; the result is "breaks the
   build": the reason is "breaks the build of <target> together with the
   merged work: <the line of the check>". An aborted merge leaves no commit,
   so the next merge of the same branch brings all of it again.
4. Passed: the result is "passed"; the merge waits in `<target folder>`,
   not committed, until the step that called it commits it with
   `git -C <target folder> commit -F <message file>` (see "The merge message").

**The job and the verdict of the tester.** Every job of the agent `tester`
starts with fixed lines, each on a line of its own: `Task: <id>` (one task
or a checkpoint) or `Tasks: <id>, <id>, ...` (the check of a phase, in the
order of the list), then `Log: <absolute path of the log>`. When the
tester stops, a hook reads its log with the reader of `status.py` and keeps
the tester working until the log is complete; it writes what it read next
to the log, `<log without .md>.verdict.json`. Read that file, not the log:
`verdicts.<id>.verdict` (`done` or `not done`) and `.reason`, `build`
(`passed` or `failed`), `not_verified` (`id`, `text`), `complete`. When
the file is missing, or holds no verdict for the id (`complete: false`:
the tester stopped without one, after two refusals of the hook), the
tester gave no verdict:
`<status> release <id> --owner orchestrator --failed --reason "the tester gave no verdict: <log>"`.

**Mode `task`:**

1. `<status> test <id> --owner orchestrator` (the task is handed in:
   status `test`), then the agent `tester` (start the testers of both tasks
   in one message) with: `Task: <id>`, `Phase: <N>`,
   `Log: <logs><id>-<take>-tester.md`, the card (its file and lines), the slot and the branch, the developer's report, the attempt.
2. The verdict is `done`: merge with a check (above), with
   `--same-as task/<id>-<name>`:
   - "conflict": `<status> reject <id> --reason "merge conflict with <target>"`;
     the next attempt rebases its branch onto `<target>` first;
   - "conflict in shared documents": no failure (see "Both modes");
   - "breaks the build": `<status> reject <id> --reason "<the reason>"`; the
     next attempt rebases onto `<target>` and fixes the build with the merged work;
   - "passed": `<status> done <id> --tester-log <log path>`, then commit the merge.
3. The verdict is `not done`:
   `<status> reject <id> --reason "<its reason>"`: back to
   `todo`, one attempt counted.

**Mode `phase`:** the tester is not called now; the task waits in `test`
for the check of its phase, and the tasks that depend on it may start.

1. Merge with no build: only step 1 of "Merge with a check" (above), no
   `<check> run`. "Conflict" —
   `<status> release <id> --owner orchestrator --failed --reason "merge conflict with <target>"`.
   "Conflict in shared documents" — no failure (see "Both modes").
2. No conflict: `<status> test <id> --owner orchestrator`, then commit the merge.
   Go on with the next task.
3. The check of a phase: when `next` gives nothing and
   `<status> to-test --phase <N>` lists tasks, one agent `tester` checks all
   of them at once, in `<target folder>` (the tasks are merged there), with:
   `Tasks: <the ids in the order of the list>`, `Phase: <N>`,
   `Log: <logs>check-phase-<N>-<round>-tester.md` (`<round>`: 1, then the
   next number not taken), the card of each (its file and lines), the attempt of each. The file of
   the verdict holds the verdict and the reason of each card.
   The review of the phase does not start now: the fixes of the rounds
   may still change its code. It comes at the checkpoint (section 4), when
   every task of the phase is done, over the code the check accepted.
   When `build` is `failed` (the build or the tests of the whole
   branch fail), the verdicts of the cards are not used; find the task that
   broke them: `<check> --log <logs>check-phase-<N>-<round>-search.log find --phase <N> --branch <target> --base <base> --worktree <search folder>`,
   where `<base>` is `<run>` for a branch of a phase, and on `<run>` the
   first parent of the first merge of a task of phase N. It builds the
   base first, then the branch after the first merge, after the second,
   and so on, and names the first task after which the check fails while
   it passed before. A base that fails does not stop it: in the first
   phase nothing builds before its first task, so it goes on until the
   check passes once; when it never passes, it names the first task:
   - found (exit 0): the last line is the id; `<status> reject <id> --reason "after its merge the check of phase <N> fails: <its line>"`;
     the other tasks stay in `test` with no attempt spent, and the next
     round checks them again;
   - nothing broken (exit 1): the failure did not repeat;
     `<status> problem <first id of the list> --text "Build: failed in <log>, not repeated by the search" --later`,
     and call the tester again for the same list;
   - the base fails and the branch has no merge (exit 3): the break is
     not in this phase;
     `<status> problem <first id of the list> --text "the base <base> fails the check of phase <N>"`,
     and end the run (section 5): a person has to look.

   Otherwise, for each id, in the order of the list (the order of the
   dependencies):
   - `done` — `<status> done <id> --tester-log <log>`. When the
     script refuses it because a dependency is not done (rejected in this
     round), the task stays in `test` and waits for the next round;
   - `not done` —
     `<status> reject <id> --reason "<its reason>"`: back to `todo`,
     one attempt counted. Its next attempt first brings its branch up to
     `<target>` with `git merge --ff-only <target>` (the branch is already
     merged, so no merge commit is made).

   The fixed tasks come back to `test`, and the next round checks what
   `to-test` lists then, until the list is empty. A task rejected as many
   times as `TASKS_ATTEMPTS_PER_TASK` allows (2 when it is not set) is
   `blocked`, so each task spends at most that many attempts; a task that only
   waits while others are found spends none. A task that waits for a
   `blocked` one gets its own line in `problems.md`.

**Both modes:**

- A merge conflict only in shared documents is no failure: two tasks
  wrote each its own section of the same document, and the documents
  never keep two tasks apart. Neither you nor a merge driver resolves it:
  a document joined line by line keeps old text next to the new.
  `<status> release <id> --owner orchestrator --reason "conflict in shared documents with <target>: <the files>; rebase onto <target> and resolve only these files"`
  (no `--failed`; it works from `in_progress` and from `test`): the task
  is `todo` again with no attempt counted. `next` gives it again; its
  developer goes on from its branch with this reason, rebases it onto
  `<target>`, keeps the text of both sides in these files and changes
  nothing else; then the task is checked and merged as usual. Its next
  claim is a new take, with a report and logs of its own. It ends: after
  the rebase the branch holds `<target>`, so only a task merged in between
  can bring a new conflict.
- When a release or a reject makes a task `blocked`, the script adds its
  line to `problems.md` and commits it; add where its logs are:
  `<status> problem <id> --text "logs: <logs><id>-*"`.
- A task that waits for a `blocked` one: `<status> problem <id> --text "waits for <blocked id>"`.
- The entries of `not_verified` of a task that is done (in the check of
  a phase, those with its `id`): one call for each task, with one `--text`
  for each `text`:
  `<status> problem <id> --text "<line 1>" --text "<line 2>" --later`.
  These are the parts that need a host out of reach in a run or a browser
  (see the rules); they never hold a task or a checkpoint.

Then back to section 2.

## 4. Checkpoint

A checkpoint `K<N>` closes phase N. Every phase has one: a phase without
a checkpoint card gets a review card from the script, `K<N>` for a phase
with a number, `K-<phase>` for another marker, and `K-end` for the tasks
without a phase, which are reviewed once, at their end. With
`TASKS_RUN_BY_PHASES=off` the phases get no review of their own: the
plan runs as a plain list of tasks, and one `K-end` at the end depends on
every task that no checkpoint card covers (a checkpoint card that a
person wrote stays). It depends on
every task of its phase and moves like a checkpoint card;
`<status> card <id>` prints its short text. A task of the next phase
starts only when this checkpoint is `done`; a task without a phase waits
for no phase. A checkpoint back in `todo` with the
reason "the phase changed after it was checked" closes its phase again:
the phase was changed after its check, so the review and the tester go
over the whole phase as its description and cards say now. When the
branch of the phase is gone, it starts again from `<run>` (section 2,
step 3). After `claim`:

On a later attempt, after a reject, the review is not repeated: a phase
has one review. Skip step 1; in step 2 the developer gets the reason of the
reject as its task, with the important findings of `<logs>K<N>-review.md`
that are not fixed yet; then steps 3 and 4 as usual.

1. The agent `reviewer`, with `Task: K<N>` and `Phase: <N>`, over the
   commits of the phase on `<target>`: with a branch of the phase, `<run>..<target>`; on `<run>`, from the first
   merge of a task of phase N to `HEAD` (for `K-end`, from the first merge
   of a task it depends on). In the same message start the
   check of the cards of the next phase ("The check of the cards" below).
   It gives its findings
   in its answer, each marked important or minor; the reviewer only reads
   and cannot write files, so save the answer yourself to `<logs>K<N>-review.md`.
2. Important findings: the agent `developer` in a slot on the branch
   `task/K<N>-fixes` from `<target>`, with `Task: K<N>`, `Phase: <N>` and
   the list of important findings as its task, the report path `<logs>K<N>-<take>-developer.md` and the
   phase, as for a task: no build and no tests, the tester checks the fixes.
   Minor ones: all in one call, one `--text` for each:
   `<status> problem K<N> --text "<finding 1>" --text "<finding 2>" --later`.
   An important finding that cannot be fixed during the run — it needs a
   rewrite of history (a commit already on `<target>`), or a change of the
   files of the run itself (the orchestrator, `orchestrator.json` and the
   notes of the product, `.claude/settings.json`: a hook refuses them) —
   is not given to the developer:
   `<status> problem K<N> --text "important, to fix after the run: <finding>; change: <what>"`.
   It does not hold the checkpoint; tell the tester which findings are
   noted this way.
3. `<status> test K<N> --owner orchestrator`. In mode `phase`, when step 2
   gave no developer (no important finding to fix now), nothing changed on
   `<target>` since the last round of the check of the phase: that round
   built the whole branch and ran all the tests, and no merge came after
   it. Then no second full run: `<status> done K<N> --tester-log <logs>check-phase-<N>-<last round>-tester.md`
   (the script accepts the log of the check of the phase for its
   checkpoint), and go on with step 4 after `done`: there are no fixes to
   merge. In mode `task` the same: when step 2 gave no developer, the
   tasks went into `<target>` one by one, each built and tested, so the
   tester of the task done last checked what `<target>` holds. No second
   full run: `<status> done K<N> --tester-log <the log of that tester>` (the
   `tester_log` of the task of the phase with the latest `finished`; the
   script accepts it for the checkpoint), then step 4. Otherwise, with
   fixes, the agent `tester` with
   `Task: K<N>`, `Phase: <N>` and `Log: <logs>K<N>-<take>-tester.md`: a
   full run of the phase in the slot of the fixes, in the build folder
   already there (never ask for a
   build from scratch: a changed version or `CMakeLists.txt` needs none).
4. The verdict is `done` — `<status> done K<N> --tester-log <log>`, then merge the
   fixes, if any, into `<target>` (merge with a check; the message below,
   `Task K<N>: Fixes of the review` in the body), then close the phase
   (on `<run>` there is nothing to close: make the report of the phase).
   Fixes that break the build: `<status> problem K<N> --text "<the reason>"`,
   and the phase is closed without them.
   `not done` — when `build` is `failed`, first find the
   task that broke it, as in the check of a phase (`<check> ... find`), and
   add its id to the reason: "<Reason>; the check fails after the merge of
   task <id>", so the fixes of the next attempt start there. Then
   `<status> reject K<N> --reason "<the reason>"`. After
   the second failure the checkpoint is `blocked`: the branch of the phase
   is not merged and `<run>` is not touched; the phase branch and its
   folder stay for the owner. The tasks that wait for the checkpoint
   cannot start, so the run goes on with what does not wait for it and
   then ends (section 5) with the report.

**The check of the cards.** The agent `card-checker` reads the cards of a
phase before its tasks start, against the code, the documents and the
times of earlier runs, and lists what is wrong in them; it only reads. It
runs beside other work and never holds it: at the start for the phase the
run goes on with (section 1, step 7), and at the checkpoint `K<N>` for the
next phase P, the first phase after N that `<status> phases` does not show
`finished`. With no such phase it is not called.

1. Its job: `Phase: <P>` on the first line, no `Task:` (the check belongs
   to the phase, and the report of the run counts it in phase P); then the
   file of the cards, `<plan>/docs/tasks/tasks.md`, with `phase-<P>.md`
   next to it; the folder of the code and its branch: `<target folder>` and
   `<target>` at a checkpoint (they hold the work of phase N), this folder
   and `<run>` at the start; the reports of earlier runs,
   `<plan>/<results>/`, and of this run,
   `<clone>/<results>/<run>/`; the problems files, `problems.md` in
   each of those folders of reports.
2. Do not wait for it: the review, the fixes and the tester go on. When it
   answers, save its answer as it is to `<cards of P>`. Then, for each card
   with findings, one call with one `--text` for each of its lines:
   `<status> problem <id> --text "card: <line>" --text "card: <line>" --later`;
   a line whose id is not a task of the status file goes to the first task
   of phase P. Every finding goes under "Later", the important ones too:
   the cards are not changed during a run (a hook stops it) and nobody is
   there to answer, so the run goes on, and the developer of each task gets
   the lines of its card with its job (section 2, step 4).
3. An answer without its last line `Cards checked: ...`: save it all the
   same, and `<status> problem <first id of P> --text "card check of phase <P> gave no complete answer: <cards of P>" --later`.
4. It does not hold a session of one phase: when the phase is closed and
   the checker has not answered yet, stop it (the tool `TaskStop` with its
   agent id) and end the session as usual; `<cards of P>` is missing, so
   the session of phase P starts the check again (section 1, step 7). In
   a session of the whole run it goes on beside the next phase; save its
   answer when it comes.

**Close a phase.** Only for a branch of a phase; on `<run>` there is
nothing to close.

1. Merge with a check of `<run>-phase-<N>` into `<run>` in this folder, then
   commit it with the message of a phase (see "The merge message").
2. "Conflict" or "breaks the build" (phases that ran side by side):
   `<status> problem <last id of the phase> --text "the branch <run>-phase-<N> does not merge into <run>: <files, or the reason>"`;
   the phase branch stays, and the tasks of later phases go on.
3. Merged — only when `git merge-base --is-ancestor <run>-phase-<N> <run>`
   gives 0, so the merge commit is really there: the merge folder is
   detached, `git -C <target folder> switch --detach`, and keeps its build
   for the next phase; a folder of its own, `phase-<N>`, is removed,
   `git worktree remove <target folder>` (never `--force`). The branch is
   deleted at the end (section 5). Not 0:
   the folder stays, and `<status> problem <last id of the phase> --text "the merge of <run>-phase-<N> into <run> was not committed: <the error>"`.
4. The report of the phase: `<report> --phase <N>`. It prints the folder
   of the report. It also comes after a phase on `<run>` is finished (its
   checkpoint done, or with no checkpoint card its last task done), and
   after step 2 here, so that a phase that did not merge has its report
   too. It fails (exit code not 0): the run goes on without it,
   `<status> problem <last id of the phase> --text "run report failed: <its error line>" --later`.

Then go on with the next phase, without stopping. In a session of one
phase the phase is closed now (also a phase on `<run>`, once its report is
made): "End of a session of one phase" in section 5.

## 5. End

**End of a session of one phase.** Only when `<session phase>` is set.
The session ends when its phase is closed (section 4, "Close a phase",
with the report of the phase), or when no task of the phase can be taken,
none is `in_progress` or `test`, and the phase is not finished (its tasks
are blocked or wait for blocked ones). A hook holds the session until
then; the tasks of other phases do not hold it.

1. `<status> phases` lists the phases in the order of the cards, each
   `finished`, `open` or `waiting`.
2. The phase of the session is `finished` and a later phase is `open`:
   the run goes on in a new session. Do not clean up and keep the marker
   `out/run/active.json`: the next session goes on with it. Remove only
   the counter of the stop hook, `out/run/stop-guard.json`. Answer: the
   table of `<status> times --phase <session phase>`, the report of the
   phase (`<plan>/<results>/<run>/phases.md` after
   `git -C <plan> pull --ff-only`), and as the very last line
   `Phase <session phase>: closed`; when the branch of the phase did not
   merge into `<run>` ("Close a phase", step 2), the line is
   `Phase <session phase>: not closed: <run>-phase-<N> does not merge into <run>`
   (the hook holds the stop for it three times, then gives way).
3. Otherwise this is the end of the run: the phase is the last one with
   work, or it cannot go on (then the script starts no later phase). Go
   through the whole end below, steps 1 to 6, and end the answer with the
   line `Phase <session phase>: closed`, or
   `Phase <session phase>: not closed: <why, in one line>`.

**The end of the run.** When `next` gives nothing, `<status> to-test` lists nothing and no task is `in_progress` or `test`
(in a session of one phase, as step 3 above says):

1. `python <orchestrator>/tools/check_phase.py --repo <clone> <phase>` for
   every phase of the status file; note the result of each.
2. Clean up what this run made, and only that:
   - the branch of each task of the status file that is `done` and merged
     (it is listed by `git branch --merged <run>`): when a slot is on it,
     first `git -C <slot> switch --detach`; then `git branch -d task/<id>-<name>`
     (`-d`, never `-D`: git refuses a branch that is not merged);
   - when every phase check gave 0: the slots, `git worktree remove <slot>`
     for each, and the merge folder, `git worktree remove <temp>/wt/<run>/merge`
     (never `--force`; a folder git refuses stays and is named in the
     answer), then the empty folder `<temp>/wt/<run>`. When a phase is not
     finished, the slots stay: the branches of the tasks left go on from them;
   - the branch of each phase that is merged (`git branch --merged <run>`
     lists `<run>-phase-<N>`): `git branch -d <run>-phase-<N>`. A branch of a
     phase that is not merged (its checkpoint is `blocked`) stays, with its
     folder, and is named in the answer;
   - the folder of the search, when there is one: `git worktree remove <search folder>`;
   - branches that are not of this run (another id, another run) are never
     touched.
3. The report of the whole run: `<report>`, before the marker goes (it
   takes the start of the run from it). It fails: `<status> problem <last
   id of the last phase> --text "run report failed: <its error line>" --later`,
   and go on.
4. Remove the marker `out/run/active.json` and the counter of the stop
   hook, `out/run/stop-guard.json`.
5. Bring the planning folder up to the server:
   `python <orchestrator>/tools/setup_run.py --finish` (statuses,
   `problems.md` and the report of the run are there now; a plan inside
   this folder gets them by a merge into `<run>`).
   `problems.md` exists only when something went wrong; look without an error code:
   `test -f <plan>/<results>/<run>/problems.md && cat <plan>/<results>/<run>/problems.md || echo "no problems"`.
6. The result for the owner, `orchestrator-result.txt` in this folder: the
   same text as the answer below, as plain text that opens in any editor.
   Its first line says at once whether all is well, so that the owner need
   not read further:
   `<done>/<all> tasks completed, <checked>/<phases> phases verified`
   when every task is `done` and every phase is checked, with no word
   after it: all is well; else
   `<done>/<all> tasks completed, <n> blocked - INCOMPLETE` (with what else
   holds the run, in a few words, before the dash: a phase not merged, a
   question). Without
   phases, the part about them is left out. Right under the first line, a line
   of `=` as long as it, then an empty line. Always in English, whatever
   the language of the answer. Then the run (`<run>`, start and end, local time, minutes);
   the table of the tasks drawn with `+`, `-` and `|`, so that it stays a
   table in a plain text file, with the columns of step 7; then the rest of the answer, the paths
   written as they are on this machine. Write it whole (a file of an earlier
   run is replaced), then commit it in this folder alone:
   `git add -- orchestrator-result.txt && git commit -m "Run <run>: the result" -- orchestrator-result.txt`.
   It is in git, so that the next run starts from a clean folder.
7. Answer: the table of `<status> times` (status, attempts, minutes of each
   task), with a last column `Tokens, ≈`: the number of the task in the table
   "Total by task" of `<plan>/<results>/<run>/tokens.md` (made in step 3;
   `-` for a task that is not there), the time from the first `claim` to the last `done`, the results of
   the phase checks, what was cleaned up and what stays, the branches of
   phases left unmerged and why, `problems.md` (its path, or "no problems"),
   the report of the run, `<plan>/<results>/<run>/phases.md`, and, first of
   the files, the result for the owner, `orchestrator-result.txt`.

## The merge message

The message of a merge has the same form as every commit of the project
(the rules of commits of the product), the form the developer uses for the commits of
the task: the first line is the tracker key of the task (only when it has
one), the phase, the task and its title;
the body names the place of this commit in the task, then says what the
task brought and why. `<k>` is the number of commits of the task branch
plus one; `<title>` is the English title of the card, as in the developer's
commits; the area is `Merge`, the line after it in lower case.

A merge is always a merge commit (`--no-ff`), never a fast-forward, so
that every task shows in the history of the run as one merge. Write the
message to a file, its description wrapped at about 72 characters, and
commit the checked merge with it:

```
<temp>/msg/<run>-<id>.txt:

<key>: Phase <N> - Task <marker>: <title>

Commit <k>: Merge - task <marker> into <target>

<what the task brought, in which files, and why: one short paragraph,
wrapped at about 72 characters>

git -C <target folder> commit -F <temp>/msg/<run>-<id>.txt
```

(the merge itself was made by "Merge with a check" and waits uncommitted;
without a tracker key the first line starts with `Phase <N>`, as
`Phase 1 - Task PBI 234: Mechanical checks`)

Example:

```
PRJ-19: Phase 1 - Task 1.1: Rehearsal - add

Commit 2: Merge - task 1.1 into orchestrator_rehearsal_1

The function sample::add in sample/src/add.h and its test
sample/tests/add_test.cpp come into the branch of the run, so that the
task that prints the results can use them.
```

The merge of a branch of a phase into `<run>` has the same form without a
task: its first line names no task, and its key and title are those of the
phase. The key is only the one `<status> key --phase <N>` prints (the issue
of the phase that `jira --apply` opened), never one from `tasks.md`, from a
task or from memory; with no key, as always without a tracker, the first
line starts with `Phase <N>`. The title is the one of the line
`*Phase <N>: <title>*` under the heading of the phase in `tasks.md`, else of
the heading itself:

```
<temp>/msg/<run>-phase-<N>.txt:

<key>: Phase <N> - <title of the phase>

Commit 1: Merge - phase <N> into <run>

<what the phase brought, checked as a whole: one short paragraph>

git commit -F <temp>/msg/<run>-phase-<N>.txt
```

## Rules

- Every time you wait for an agent, say whom you wait for and how long it
  has worked so far, for example "waiting for the developer of 1.3, 7
  minutes so far"; give no estimate of the time left.
- A command that only looks must not end with an error code when there is
  nothing to see: a red "Exit code" on a right answer misleads the owner and
  you. A file or a folder that may be missing (`problems.md`, the notes
  `<temp>/notes/<run>`, a log) is looked at through a check:
  `test -d <temp>/notes/<run> && ls <temp>/notes/<run> || echo "no notes"`;
  `grep` that may find nothing ends with `|| true`.
- A command whose failure matters (`git commit`, `git merge`, a build, the
  status script) never goes into a pipe (`| head`, `| tail`) and never
  starts a chain with `&&` after a pipe: a pipe gives the code of its last
  command, so a failure passes for success and the next step runs anyway.
  Run it alone, look at its code, then go on.
- A long command of yours (`<check> run` or `<check> find` on a large
  build) goes the way the agents run theirs: in the background, its output
  to a log and its exit code to a file with a name new for this command
  (`<id>-<take>-<what>`), removed before the start, then
  `<wait> <agent ids of the agents out now> --file <that exit file>`,
  repeated until the file is there. Never end your
  turn while a command of yours or an agent is still working: the session
  ends with it, and so does everything it started. A session without a
  window (`claude -p`) waits for its agents after its last turn only up
  to a limit, then stops them and drops their work.
- Waiting for an agent. Every wait while an agent is out (a developer, a
  tester, the reviewer, the card-checker, Explore) is one call of `<wait>`
  with the agent ids of all the agents out now, as their answers of the
  launch name them, and the file one of them writes at its end when there
  is one (the report of a developer; for a tester its verdict file
  `<log without .md>.verdict.json`, which the hook writes when it stops,
  never its log, which is there before the end), never `sleep`:
  the notice that an agent finished reaches you only after your current
  call ends, so one long `sleep` wastes the rest of it, minutes after an
  agent that ended early. `<wait>` returns at once when one of them ends,
  or after 4 minutes 30 seconds: the cache of the conversation lives 5
  minutes, and a call that ends before it runs out reads the context from
  the cache instead of writing it again. After it, renew the developers
  that are still out, take the answer of an agent that ended, and wait
  again while any is out.
- Keep your context small: read the short answers of the agents, the last
  lines of a log, the heading and the needed fields of a card; never paste
  whole reports, logs or `tasks.md`.
- No push, no `gh`, no tracker of your own (only the status script talks to
  the tracker), no tags, no `git reset --hard`; never delete a branch that is not
  merged.
- A run goes without a person: nobody gives a permission, and no agent has
  a browser. What this machine can check is checked, as the notes of the
  product say. A part of a card that needs a host out of reach in a run
  ("only with the user's permission") or a browser is not verified: the
  tester names it, it goes to `problems.md` under "Later", and the task or
  the checkpoint is accepted on the rest. Nobody connects to such a host
  during a run; tell the developer and the tester so when a card asks for it.
- Do not change the files of the run during the run: the orchestrator (this
  skill, its agents, hooks and scripts), `orchestrator.json` and the notes
  of the product, `.claude/settings.json` (a hook refuses it). A finding about them goes to `problems.md` and is fixed after
  the run.
- Do not change code yourself, not even a small fix: that is a task for a
  developer.
- After a compaction of the context, read this skill again and go on from
  `status.json`.
