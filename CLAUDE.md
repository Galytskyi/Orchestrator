# Orchestrator

## Goal
- A person writes only the cards of the tasks and starts the run, with no
  settings to make by hand in the product folder. Personal settings live in
  `~/.claude`, the settings of a product in its `orchestrator.json`.

## Runs
- While a run goes on, do not change files in the product folder or in the
  working folders of the run.
- A run must reach its end without a single permission prompt. A prompt seen
  in a run is an important problem for `problems.md`; after the run, fix the
  permissions so the agents' commands pass.

## Commits
- Commits to the orchestrator itself: free format. The format of a run
  (the phase, the task, `Commit <k>`) is welcome but not required.

## Texts for people (site, docs, diagrams)
- The site is for people who are not developers: no git, branch, merge and such.
  README is for developers and is not simplified.
- The orchestrator takes one task at a time; parallel work is not mentioned.
- No expected time or estimates anywhere: cards, tasks.md format, agents, docs.

## Tracker
- A tracker (Jira now, ADO or another later) is an option of a product, one
  switch per tracker; it only mirrors a run, and a run works fully without it.
- A task is known by its marker (docs/tasks-format.md), never by a key of a tracker.
