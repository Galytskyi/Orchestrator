# The orchestrator page: a mockup

**Temporary.** This folder holds a mockup of the page where a person sets up the orchestrator and starts it.
It was made before the orchestrator itself moved into this folder, to see which settings the orchestrator
needs and how a person who has never seen it reads them. Nothing here starts the agents.

| File | What it is |
|---|---|
| `new-run.html` | the page: the plan, the code and results folders, how the work goes, build and tests, Jira; it shows the settings file it would write and draws the plan |
| `serve.py` | a small local server that lets the page look at the disk |
| `languages/` | translations of the page, one file per language |

## Why `serve.py`

A browser does not let a page read the disk by a path that a person types. `serve.py` runs next to the browser,
on `127.0.0.1` only, and answers the page: whether a folder exists, which files of a plan it holds, the text of
those files, the tasks of the plan read by the scripts of the orchestrator (`tools/status.py`), and it creates a folder
when the person asks. Python, standard library only, on Windows
and on Linux.

```bash
python serve.py              # then open http://127.0.0.1:8765/
python serve.py --port 9000
```

It runs while you use the page and stops with Ctrl+C. Opened as a file, without the server, the page still opens,
but it only sees whether the chosen folder holds `tasks.md`: the tasks and the plan are shown through the server.

## When this goes away

When the orchestrator has moved into this folder and gets its real page:

- `serve.py` is replaced by the server of the orchestrator, which also writes the settings file, starts the work
  after the person confirms it, and gives the page the statuses of the tasks while they change;
- `new-run.html` is replaced by the real page, built from this mockup.

Until then both files are a mockup aid and nothing else depends on them.

## Languages

The page is written in English. Each file in `languages/` adds one language: a map from an English text of the page
to its translation, and a text missing there stays in English. The language is picked next to the theme switch
and remembered; `?lang=uk` in the address picks it too. For now only the main texts are translated: the header,
the section titles, the questions and labels of the fields, the buttons and the film. The long explanations and
the pictures stay in English while the texts of the mockup still change.

Before the real page goes to production:

- every text of the page is translated;
- a check before a commit stops it when a text was added or changed in English but not in every other language.
