<p align="center">
  <a href="https://galytskyi.github.io/Orchestrator/site/#top"><img src="assets/banner.svg" alt="Orchestrator for Claude Code: a plan of tasks in, a working product out" width="100%"></a>
</p>

<p align="center">
  <a href="https://galytskyi.github.io/Orchestrator/site/">Home Page</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#proof">Proof: a real project</a> ·
  <a href="#watch-a-real-run">Watch a real run</a> ·
  <a href="#get-started">Get started</a>
</p>

<p align="center">
  <b>Describe the software you want, and a team of Claude Code agents builds it.</b><br>
  You write a plan as task cards (what to do, when it is done), grouped into phases if you want.<br>
  The agents write the code, test it, review it and merge it.<br>
  Any software: a service, a web app, a tool.
</p>

<p align="center">
  <img src="assets/badges.svg" alt="Badges">
</p>

---

<a id="how-it-works"></a>
## How it works

<p align="center">
  <a href="https://galytskyi.github.io/Orchestrator/site/#how-it-works"><img src="assets/how-it-works-v2.svg" alt="Your idea is written as task cards, which can be grouped into phases; the cards go into the orchestrator and its team of agents; working software, passed tests, reviewed code and a report of the run come out; developer, tester, reviewer and guard rails work below it" width="100%"></a>
</p>

## How it goes

1. **You write the plan** as task cards: what to do. Many tasks can be grouped into phases.
2. **The agents build your project**, task by task: a developer agent writes the code, a tester agent checks that it works,
   a reviewer agent reads the code, and its important findings are fixed.
   The whole process starts with one command, and the work goes on to the end without a person in the loop.
3. **You get working software** and a report of the work: where the time and the tokens went.

<a id="get-started"></a>
## Get started

1. **Write the plan.** Describe your plan as task cards ([how to write tasks and phases](docs/tasks-format.md)). Or ask an AI
   assistant to write the task cards for you, following these rules ([how to write tasks and phases](docs/tasks-format.md)).

   ```
   your-project/
   └── tasks.md          ← your plan as task cards
   ```

2. **Run** in the folder of your project:

   ```
   claude --permission-mode bypassPermissions "/orchestrator:run-tasks"
   ```

   For the command to work, put the folder of the orchestrator (it is a plugin) into `~/.claude/skills/orchestrator/`
   once: Claude Code finds it there by itself. If it is somewhere else, add it to the command: `--plugin-dir <orchestrator>`.

   If the work was interrupted, run the same command again, and it goes on from where it stopped. At the end, read the
   report of the run.

Needs Claude Code, Git and Python. The agents and the rules are written for the example product: to build another one, adapt them
and the check commands.

**Full guide → [docs/getting-started.md](docs/getting-started.md)** ·
**How it works inside → [docs/inside.md](docs/inside.md)**

<a id="proof"></a>
## Proof: a real project built with it

**EV Charging Lab** simulates a network of electric-vehicle charging stations: a central C++ service, a program for each station,
a web page with a live table, event log and map, where stations are started and stopped, and an MCP endpoint, through which Claude
manages the same stations from a conversation. The orchestrator built it phase by phase, from the cards, without a person in the loop; the tester checked each phase as a whole
([two test modes](docs/inside.md#two-test-modes)).
The product itself, its parts and how to build and run it: [the README of the development repository](../ev-charging-lab/README.md).

<!-- run-totals:begin -->
<p align="center">
  <b>5</b> phases · <b>32</b> tasks · <b>9 h 33 min</b> of work · <b>459</b> tests in the product · <b>≈ 38.8 M</b> tokens
</p>
<!-- run-totals:end -->

<!-- run-table:begin -->
<table width="100%">
<tr><th align="left" width="22%">Name</th><th align="left" width="43%">What it gave</th><th align="right" width="9%">Tasks</th><th align="right" width="13%">Time</th><th align="right" width="13%">Tokens ≈</th></tr>
<tr><td><b>Phase 1. Service skeleton</b></td><td>the service starts and answers <code>GET /health</code></td><td align="right">8</td><td align="right">1 h 33 min</td><td align="right">5.8 M</td></tr>
<tr><td colspan="5"><details><summary>Tasks of phase 1</summary>
<table width="100%">
<tr><th align="left" width="22%">Task</th><th align="left" width="52%"></th><th align="right" width="13%">Time</th><th align="right" width="13%">Tokens ≈</th></tr>
<tr><td>Task 1.2</td><td>CMake project and presets</td><td align="right">10 min</td><td align="right">0.5 M</td></tr>
<tr><td>Task 1.3</td><td>Skill build</td><td align="right">4 min</td><td align="right">0.1 M</td></tr>
<tr><td>Task 1.4</td><td>Mechanical checks and commit hooks</td><td align="right">14 min</td><td align="right">0.7 M</td></tr>
<tr><td>Task 1.5</td><td>UTF-8 text at Windows boundaries</td><td align="right">7 min</td><td align="right">0.4 M</td></tr>
<tr><td>Task 1.6</td><td>Settings and --check-config</td><td align="right">6 min</td><td align="right">0.2 M</td></tr>
<tr><td>Task 1.7</td><td>HTTP server and GET /health</td><td align="right">13 min</td><td align="right">0.8 M</td></tr>
<tr><td>Task 1.8</td><td>Empty page at /ui/</td><td align="right">10 min</td><td align="right">0.5 M</td></tr>
<tr><td>Task 1.9</td><td>Skill run</td><td align="right">10 min</td><td align="right">0.4 M</td></tr>
<tr><td></td><td>Check of the whole phase</td><td align="right">9 min</td><td align="right">—</td></tr>
<tr><td>Task K1</td><td>Checkpoint: review, fixes, check</td><td align="right">19 min</td><td align="right">—</td></tr>
</table>
</details></td></tr>
<tr><td><b>Phase 2. One station</b></td><td>a station connects over OCPP 1.6 and reports that it is alive</td><td align="right">7</td><td align="right">3 h 15 min</td><td align="right">13.3 M</td></tr>
<tr><td colspan="5"><details><summary>Tasks of phase 2</summary>
<table width="100%">
<tr><th align="left" width="22%">Task</th><th align="left" width="52%"></th><th align="right" width="13%">Time</th><th align="right" width="13%">Tokens ≈</th></tr>
<tr><td>Task 2.2</td><td>OCPP expert agent</td><td align="right">5 min</td><td align="right">0.2 M</td></tr>
<tr><td>Task 2.3</td><td>Station profiles</td><td align="right">24 min</td><td align="right">1.4 M</td></tr>
<tr><td>Task 2.4</td><td>OCPP 1.6J messages</td><td align="right">23 min</td><td align="right">1.4 M</td></tr>
<tr><td>Task 2.5</td><td>Station connection and states</td><td align="right">23 min</td><td align="right">1.7 M</td></tr>
<tr><td>Task 2.6</td><td>Station program ev-station-sim</td><td align="right">23 min</td><td align="right">1.6 M</td></tr>
<tr><td>Task 2.7</td><td>Process runtime and starting a station</td><td align="right">25 min</td><td align="right">1.9 M</td></tr>
<tr><td>Task 2.8</td><td>Container runtime and station image</td><td align="right">23 min</td><td align="right">1.5 M</td></tr>
<tr><td></td><td>Check of the whole phase</td><td align="right">2 min</td><td align="right">—</td></tr>
<tr><td>Task K2</td><td>Checkpoint: review, fixes, check</td><td align="right">34 min</td><td align="right">—</td></tr>
</table>
</details></td></tr>
<tr><td><b>Phase 3. Station control</b></td><td>stations are started and stopped from the page</td><td align="right">6</td><td align="right">2 h 00 min</td><td align="right">7.8 M</td></tr>
<tr><td colspan="5"><details><summary>Tasks of phase 3</summary>
<table width="100%">
<tr><th align="left" width="22%">Task</th><th align="left" width="52%"></th><th align="right" width="13%">Time</th><th align="right" width="13%">Tokens ≈</th></tr>
<tr><td>Task 3.2</td><td>Start a station with location and limits</td><td align="right">20 min</td><td align="right">1.3 M</td></tr>
<tr><td>Task 3.3</td><td>Stop a station</td><td align="right">18 min</td><td align="right">1.3 M</td></tr>
<tr><td>Task 3.4</td><td>Page frame and developer console</td><td align="right">9 min</td><td align="right">0.4 M</td></tr>
<tr><td>Task 3.5</td><td>Administrator screen: table, start, stop</td><td align="right">6 min</td><td align="right">0.3 M</td></tr>
<tr><td>Task 3.6</td><td>Point on the map</td><td align="right">9 min</td><td align="right">0.4 M</td></tr>
<tr><td>Task 3.7</td><td>Skills station-up and station-down</td><td align="right">6 min</td><td align="right">0.2 M</td></tr>
<tr><td></td><td>Check of the whole phase</td><td align="right">—</td><td align="right">—</td></tr>
<tr><td>Task K3</td><td>Checkpoint: review, fixes, check</td><td align="right">28 min</td><td align="right">—</td></tr>
</table>
</details></td></tr>
<tr><td><b>Phase 4. State</b></td><td>table, event log and map update by themselves</td><td align="right">7</td><td align="right">1 h 23 min</td><td align="right">6.7 M</td></tr>
<tr><td colspan="5"><details><summary>Tasks of phase 4</summary>
<table width="100%">
<tr><th align="left" width="22%">Task</th><th align="left" width="52%"></th><th align="right" width="13%">Time</th><th align="right" width="13%">Tokens ≈</th></tr>
<tr><td>Task 4.2</td><td>Frontend reviewer agent</td><td align="right">4 min</td><td align="right">0.1 M</td></tr>
<tr><td>Task 4.3</td><td>Station event log</td><td align="right">11 min</td><td align="right">0.7 M</td></tr>
<tr><td>Task 4.4</td><td>Live refresh on the page</td><td align="right">11 min</td><td align="right">0.4 M</td></tr>
<tr><td>Task 4.5</td><td>Operator screen</td><td align="right">9 min</td><td align="right">0.4 M</td></tr>
<tr><td>Task 4.6</td><td>Driver map</td><td align="right">9 min</td><td align="right">0.6 M</td></tr>
<tr><td>Task 4.7</td><td>Languages API</td><td align="right">17 min</td><td align="right">0.8 M</td></tr>
<tr><td>Task 4.8</td><td>Languages on the page</td><td align="right">13 min</td><td align="right">0.8 M</td></tr>
<tr><td></td><td>Check of the whole phase</td><td align="right">9 min</td><td align="right">—</td></tr>
<tr><td>Task K4</td><td>Checkpoint: review, fixes, check</td><td align="right">24 min</td><td align="right">—</td></tr>
</table>
</details></td></tr>
<tr><td><b>Phase 5. MCP server</b></td><td>Claude manages the stations through MCP</td><td align="right">4</td><td align="right">1 h 17 min</td><td align="right">5.2 M</td></tr>
<tr><td colspan="5"><details><summary>Tasks of phase 5</summary>
<table width="100%">
<tr><th align="left" width="22%">Task</th><th align="left" width="52%"></th><th align="right" width="13%">Time</th><th align="right" width="13%">Tokens ≈</th></tr>
<tr><td>Task 5.2</td><td>MCP transport at POST /mcp</td><td align="right">16 min</td><td align="right">1.1 M</td></tr>
<tr><td>Task 5.3</td><td>Read tools</td><td align="right">15 min</td><td align="right">1.0 M</td></tr>
<tr><td>Task 5.4</td><td>Start and stop tools</td><td align="right">8 min</td><td align="right">0.5 M</td></tr>
<tr><td>Task 5.5</td><td>MCP client connected to the service</td><td align="right">3 min</td><td align="right">0.1 M</td></tr>
<tr><td></td><td>Check of the whole phase</td><td align="right">8 min</td><td align="right">—</td></tr>
<tr><td>Task K5</td><td>Checkpoint: review, fixes, check</td><td align="right">23 min</td><td align="right">—</td></tr>
</table>
</details></td></tr>
</table>

<sub>Tasks that came back from the check of their phase: 2.3, 3.2, 3.6. No checkpoint came back from its final check.
How the tokens are counted, the time of each agent and the full reports: [How it works inside](docs/inside.md#the-numbers-of-the-run).</sub>
<!-- run-table:end -->

<a id="watch-a-real-run"></a>
### Watch a real run

<p align="center">
  <a href="https://galytskyi.github.io/Orchestrator/site/#watch-a-real-run"><img src="assets/run-replay.svg" alt="Replay of a real run: task cards move across the columns, branches grow and merge" width="100%"></a>
</p>

<p align="center"><sub>The run that built EV Charging Lab, rebuilt from the history of its task statuses and sped up.</sub></p>

## Inside

For developers, in short; the details are in [How it works inside](docs/inside.md).

| Agent | Model | What it does |
|---|---|---|
| orchestrator | | a Claude Code skill; does no task itself: hands out tasks, has them checked, merges them |
| developer | Opus | one task in its own branch and working folder: code, commits, a report; no build, no tests |
| tester | Sonnet | builds, runs, checks "Done when"; only its verdict can mark a task done |
| reviewer | Opus | once per phase, or once for the run without phases: reads the commits, lists important and minor findings |
| card checker | Sonnet | reads the task cards against the code and earlier runs before the work starts |

**Branches.** Every task gets a branch of its own. With phases, every phase gets a branch of its own too, and reaches the run branch
only after its checkpoint: a review, the fixes and a full test. Every merge of a task is built and tested before it is committed; when the whole phase is checked at its end, the phase is built once.

<p align="center">
  <a href="https://galytskyi.github.io/Orchestrator/site/#branches"><img src="assets/branches.svg" alt="Branches of a run: the run branch, a branch per phase, a branch per task, a checkpoint before each phase is merged" width="100%"></a>
</p>

**Guard rails.** The rules are code, not memory. Hooks stop the agents from changing a status by hand, from editing the plan or
the run's own files during a run, and from skipping the secret check of git; the orchestrator cannot end its session while a task
can still be taken, and the tester cannot stop before its verdict is complete. Failed attempts up to the limit,
`TASKS_ATTEMPTS_PER_TASK` (2 when it is not set), block a task, and the run goes on with the tasks that do not depend on it.

Claude Code tools used: skills, subagents, hooks, CLAUDE.md, MCP and headless sessions.
