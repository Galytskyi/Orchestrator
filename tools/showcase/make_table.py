"""Write the numbers of the run into the showcase from the report of the run.

One source, the report of the run in docs/results/night/ (phases.md, agents.md,
tokens.md), its status file docs/results/status.json and the cards in
docs/tasks/tasks.md for the English titles of the tasks, all in the folder
of the product the run built, gives the numbers in three places:

    README.md               the line of totals and the table of the phases
    site/index.html         the same totals, table and note on the page
    docs/inside.md          the time of the agents and the count of tokens

The page carries the English words and, beside them, the keys they come
from (data-i18n), so the page translates its table itself with the
dictionaries of site/languages/. README.md and the other Markdown pages stay
English.

Each place is a block between two marks, <!-- run-NAME:begin --> and
<!-- run-NAME:end -->; only the text between them is written, the rest of
the file stays as it is.

A tool to run by hand when the showcase gets the numbers of a run; no commit
and no check depends on it. It needs the folder of the product whose run the
showcase tells about, given every time:

    python tools/showcase/make_table.py --product <folder>          write the blocks
    python tools/showcase/make_table.py --product <folder> --check  exit 1 if a block is out of date

The words of the showcase (the English names of the phases, what each phase
gave) live here, in PHASES; every number comes from the report.

Written for one product, the charging network `ev-charging-lab` and its night
run. For another product these parts change: PHASES (its phases), TESTS (the
count of its tests), the folder of the report (REPORT_NAME) and the pattern
of its cards in `task_titles` (headings "### Задача 1.2." with a line
"*Фаза 1 · <title> · ...*").
"""

import argparse
import html
import json
import re
import sys
from pathlib import Path

import languages

ROOT = Path(__file__).resolve().parent.parent.parent
# The name of the run whose report is read, `docs/results/<name>/` of the product.
REPORT_NAME = "night"
# The files of the product, set by use_product() from --product.
REPORT = STATUS = CARDS = None


def use_product(folder):
    """Read the report, the status file and the cards of this product."""
    global REPORT, STATUS, CARDS
    product = Path(folder).resolve()
    REPORT = product / "docs" / "results" / REPORT_NAME
    STATUS = product / "docs" / "results" / "status.json"
    CARDS = product / "docs" / "tasks" / "tasks.md"
    if not REPORT.is_dir():
        raise SystemExit(f"{product} has no report of the run {REPORT_NAME}: {REPORT}")

# The words of each phase on the showcase, shorter than in the report.
PHASES = {
    1: ("Service skeleton", "the service starts and answers `GET /health`"),
    2: ("One station", "a station connects over OCPP 1.6 and reports that it is alive"),
    3: ("Station control", "stations are started and stopped from the page"),
    4: ("State", "table, event log and map update by themselves"),
    5: ("MCP server", "Claude manages the stations through MCP"),
}

# Not in the report of the run: the tester of the last checkpoint counted
# them (out/runs/night/K5-1-tester.md of the product).
TESTS = 459


def read(path):
    return path.read_text(encoding="utf-8")


def tokens_en(text):
    """'≈537 k' -> '0.5 M', '≈19.1 M' -> '19.1 M'."""
    text = text.strip().strip("*").lstrip("≈").strip()
    number, unit = text.split()
    number = float(number)
    if unit == "k":
        number /= 1000
    elif unit != "M":
        raise ValueError(f"not a count of tokens: {text!r}")
    return f"{number:.1f} M"


def section(text, phase):
    match = re.search(rf"^## Phase {phase}\..*?(?=^## |\Z)", text, re.M | re.S)
    if not match:
        raise SystemExit(f"phases.md has no section of phase {phase}")
    return match.group(0)


def task_titles():
    """English title of each task from the line under its card heading."""
    titles = {}
    pattern = r"^### Задача (\d\.\d)\..*?\n\n\*Фаза \d · ([^·*]+?)\s*[·*]"
    for match in re.finditer(pattern, read(CARDS), re.M | re.S):
        titles[match.group(1)] = match.group(2).strip()
    return titles


def returns():
    """Tasks the check of their phase sent back, and checkpoints sent back
    by their final check: the failed attempts of the status file."""
    data = json.loads(read(STATUS))
    tasks = data["tasks"].values() if isinstance(data["tasks"], dict) else data["tasks"]
    back = sorted((t["id"] for t in tasks if t["attempts"]), key=lambda t: [int(n) for n in t.split(".")]
                  if not t.startswith("K") else [99, int(t[1:])])
    return [t for t in back if not t.startswith("K")], [t for t in back if t.startswith("K")]


def collect():
    phases_md = read(REPORT / "phases.md")
    agents_md = read(REPORT / "agents.md")
    tokens_md = read(REPORT / "tokens.md")
    titles = task_titles()

    summary = {}
    for line in re.findall(r"^\| Phase (\d)\. [^|]+ \| (\d+) \| ([^|]+) \| [^|]+ \|$", phases_md, re.M):
        summary[int(line[0])] = (int(line[1]), line[2].strip())
    phase_tokens = dict(re.findall(r"^\| (\d) \| (≈[^|]+) \| [^|]+ \| [^|]+ \| [^|]+ \| [^|]+ \| [^|]+ \|$",
                                   tokens_md, re.M))

    agents = {}
    for phase, who, total in re.findall(r"^\| (\d) \| (developers|tester|reviewer) \| ([\d:]+) \|", agents_md, re.M):
        agents.setdefault(int(phase), {})[who] = total

    phases = []
    for number, (name, gave) in PHASES.items():
        count, duration = summary[number]
        text = section(phases_md, number)
        tasks = re.findall(r"^\| (\d\.\d) \| ([^|]+?) \| ([^|]+?) \|", text, re.M)
        tasks.sort(key=lambda task: int(task[0].split(".")[1]))
        rows = [(task, titles[task], took, tokens_en(used)) for task, took, used in tasks]
        check = re.search(r"^\| Check of the whole phase by the tester \| ([^|]+?) \|", text, re.M).group(1)
        point = re.search(r"^\| Checkpoint (K\d) \(review, fixes, check\) \| ([^;|]+)", text, re.M)
        rows.append(("", "Check of the whole phase", check, "—"))
        rows.append((point.group(1), "Checkpoint: review, fixes, check", point.group(2).strip(), "—"))
        if len(tasks) != count:
            raise SystemExit(f"phase {number}: {count} tasks in the summary, {len(tasks)} in its section")
        phases.append({
            "number": number, "name": name, "gave": gave, "count": count,
            "time": duration, "tokens": tokens_en(phase_tokens[str(number)]),
            "rows": rows, "agents": [agents[number][who] for who in ("developers", "tester", "reviewer")],
        })

    work = re.search(r"^The work went from .*?: (\d+ h \d+ min);", phases_md, re.M).group(1)
    total = re.search(r"^\| \*\*Total\*\* \| ([^|]+) \| ([^|]+) \|", tokens_md, re.M)
    tasks_back, points_back = returns()
    return {
        "phases": phases,
        "tasks": sum(phase["count"] for phase in phases),
        "work": work,
        "tokens": tokens_en(total.group(1)).replace(".0 M", " M"),
        "raw": tokens_en("≈" + total.group(2).strip()).split(".")[0] + " M",
        "tasks_back": tasks_back,
        "points_back": points_back,
    }


def cell(text):
    text = html.escape(text, quote=False)
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", text)


def attr(text):
    return html.escape(text, quote=True)


def units_html(text):
    """'2 h 27 min' with each unit marked for the page to translate."""
    return " ".join(f"<span data-i18n>{word}</span>" if word in languages.UNITS else word
                    for word in text.split(" "))


def readme_totals(run):
    """The line of totals of README.md."""
    return (
        '<p align="center">\n'
        f'  <b>{len(run["phases"])}</b> phases · <b>{run["tasks"]}</b> tasks · <b>{run["work"]}</b> of work · '
        f'<b>{TESTS}</b> tests in the product · <b>≈ {run["tokens"]}</b> tokens\n'
        "</p>"
    )


def readme_table(run):
    """The table of the phases of README.md."""
    out = [
        '<table width="100%">',
        '<tr><th align="left" width="22%">Name</th><th align="left" width="43%">What it gave</th>'
        '<th align="right" width="9%">Tasks</th><th align="right" width="13%">Time</th>'
        '<th align="right" width="13%">Tokens ≈</th></tr>',
    ]
    for phase in run["phases"]:
        time = phase["time"]
        out.append(
            f'<tr><td><b>Phase {phase["number"]}. {phase["name"]}</b></td><td>{cell(phase["gave"])}</td>'
            f'<td align="right">{phase["count"]}</td><td align="right">{time}</td>'
            f'<td align="right">{phase["tokens"]}</td></tr>'
        )
        out.append(f'<tr><td colspan="5"><details><summary>Tasks of phase {phase["number"]}</summary>')
        out.append('<table width="100%">')
        out.append(
            '<tr><th align="left" width="22%">Task</th><th align="left" width="52%"></th>'
            '<th align="right" width="13%">Time</th><th align="right" width="13%">Tokens ≈</th></tr>'
        )
        for task, title, took, used in phase["rows"]:
            name = f"Task {task}" if task else ""
            out.append(
                f'<tr><td>{name}</td><td>{cell(title)}</td><td align="right">{took}</td>'
                f'<td align="right">{used}</td></tr>'
            )
        out.append("</table>")
        out.append("</details></td></tr>")
    out.append("</table>")
    out.append("")
    tasks, points = returns_text(run)
    out.append(
        f"<sub>{tasks[1]} {points[1]}\n"
        "How the tokens are counted, the time of each agent and the full reports: "
        "[How it works inside](docs/inside.md#the-numbers-of-the-run).</sub>"
    )
    return "\n".join(out)


def returns_text(run):
    """The two sentences on what came back: (key, English, values) each."""
    if run["tasks_back"]:
        values = {"list": ", ".join(run["tasks_back"])}
        key = "Tasks that came back from the check of their phase: {list}."
    else:
        values, key = {}, "No task came back from the check of its phase."
    tasks = (key, key.format(**values), values)
    if run["points_back"]:
        values = {"list": ", ".join(run["points_back"])}
        key = "Checkpoints that came back from their final check: {list}."
    else:
        values, key = {}, "No checkpoint came back from its final check."
    return tasks, (key, key.format(**values), values)


def page_stats(run):
    stats = [
        (len(run["phases"]), "phases"), (run["tasks"], "tasks"), (units_html(run["work"]), "of work"),
        (TESTS, "tests in the product"), (f'≈ {units_html(run["tokens"])}', "tokens"),
    ]
    lines = ['      <div class="stats">']
    lines += [f'        <div class="stat"><span class="stat-num">{value}</span>'
              f'<span class="stat-label" data-i18n>{label}</span></div>'
              for value, label in stats]
    lines.append("      </div>")
    return "\n".join(lines)


def page_text(key, english, **values):
    """A cell of the page: the key and the values it is made from, for the
    page to translate, and the English text itself."""
    args = "".join(f' data-arg-{name}="{attr(str(value))}"' for name, value in values.items())
    return f'<span data-i18n="{attr(key)}"{args}>{english}</span>'


def page_rows(run):
    out = []
    for phase in run["phases"]:
        time = units_html(phase["time"])
        name = page_text("Phase {n}. {name}", f'Phase {phase["number"]}. {phase["name"]}',
                         n=phase["number"], name=phase["name"])
        out.append("          <tbody>")
        out.append(
            '            <tr class="phase-row"><td><label><input type="checkbox" class="phase-open">'
            f'{name}</label></td><td data-i18n="{attr(phase["gave"])}">{cell(phase["gave"])}</td>'
            f'<td class="num" data-label="Tasks">{phase["count"]}</td>'
            f'<td class="num" data-label="Time">{time}</td>'
            f'<td class="num" data-label="Tokens ≈">{units_html(phase["tokens"])}</td></tr>'
        )
        for task, title, took, used in phase["rows"]:
            used = "" if used == "—" else units_html(used)
            name = page_text("Task {id}", f"Task {task}", id=task) if task else ""
            out.append(
                f'            <tr class="task-row"><td>{name}</td><td data-i18n="{attr(title)}">{cell(title)}</td>'
                f'<td class="num" data-label="Tasks"></td><td class="num" data-label="Time">{units_html(took)}</td>'
                f'<td class="num" data-label="Tokens ≈">{used}</td></tr>'
            )
        out.append("          </tbody>")
    return "\n".join(out)


def page_note(run):
    sentences = " ".join(page_text(key, english, **values) if values else f"<span data-i18n>{english}</span>"
                         for key, english, values in returns_text(run))
    return (
        f'      <p class="note">{sentences} <span data-i18n>How the '
        "tokens are counted, the time of each agent and the full reports:</span> "
        '<a href="https://github.com/Galytskyi/Orchestrator/blob/main/docs/inside.md#the-numbers-of-the-run" data-i18n>How it works inside</a>.</p>'
    )


def inside_agents(run):
    out = [
        "Time of the agents, hours:minutes from their journals:",
        "",
        "| Phase | Developers | Tester | Reviewer |",
        "|---|---:|---:|---:|",
    ]
    out += [f'| {phase["number"]} | ' + " | ".join(phase["agents"]) + " |" for phase in run["phases"]]
    out += [
        "",
        "The column adds up the time of all the developers of the phase.",
        "",
        '<a id="tokens"></a>',
        "**Tokens ≈** are all the tokens of the Claude Code journals converted to plain input: written by the model ×5, "
        "written to the",
        f'cache ×1.25, new input ×1, read from the cache ×0.05 (≈ {run["raw"]} tokens before the conversion).',
    ]
    return "\n".join(out)


def blocks(run):
    """{file: {name of a block: its text}}."""
    return {
        ROOT / "README.md": {"run-totals": readme_totals(run), "run-table": readme_table(run)},
        ROOT / "site" / "index.html": {
            "run-stats": page_stats(run), "run-rows": page_rows(run), "run-note": page_note(run),
        },
        ROOT / "docs" / "inside.md": {"run-agents": inside_agents(run)},
    }


def fill(text, name, body, path):
    pattern = re.compile(rf"(<!-- {name}:begin -->\n).*?(\n[ \t]*<!-- {name}:end -->)", re.S)
    if not pattern.search(text):
        raise SystemExit(f"{path.relative_to(ROOT)} has no marks <!-- {name}:begin/end -->")
    return pattern.sub(lambda match: match.group(1) + body + match.group(2), text, count=1)


def main():
    parser = argparse.ArgumentParser(description="Write the numbers of a run into the showcase.")
    parser.add_argument("--product", required=True, help="the folder of the product whose run the showcase shows")
    parser.add_argument("--check", action="store_true", help="only say whether a block is out of date")
    arguments = parser.parse_args()
    check = arguments.check
    use_product(arguments.product)
    run = collect()
    stale = []
    for path, parts in blocks(run).items():
        before = read(path)
        after = before
        for name, body in parts.items():
            after = fill(after, name, body, path)
        if after != before:
            stale.append(path.relative_to(ROOT).as_posix())
            if not check:
                path.write_text(after, encoding="utf-8", newline="\n")
    if check and stale:
        print(f"Out of date with {REPORT}:", ", ".join(stale))
        print("Run: python tools/showcase/make_table.py --product <folder>")
        return 1
    print(("Out of date: " if check else "Written: ") + (", ".join(stale) if stale else "nothing to change"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
