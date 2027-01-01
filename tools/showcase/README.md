# tools

The scripts that draw the SVG pictures of the showcase and write its numbers, of its
`README.md`, of `docs/inside.md` and of the page `site/index.html`, into
`assets/`, so the pictures are rebuilt from code and not edited by hand.
Python, standard library only.

| Script | What it does |
|---|---|
| `make_svgs.py` | The banner, the badges, the two pictures of how the orchestrator works and the picture of the branches; stops with a list when a text leaves its box |
| `replay.py` | The animated replay of the run that built the product, `run-replay.svg`, from the history of the run kept in `run-replay-data.json` |
| `make_table.py` | The numbers of the run — totals, the table of the phases with the time of each task, the time of the agents — in `README.md`, `site/index.html` and `docs/inside.md`, from the report of the run `docs/results/night/` of a product and the titles of its cards. A tool run by hand with `--product <folder>`; no commit depends on it. Written for `ev-charging-lab`: for another product its phases (`PHASES`), the count of tests (`TESTS`), the name of the report (`REPORT_NAME`) and the pattern of the cards change; `--check` exits 1 when the numbers are out of date |
| `languages.py` | Reads the dictionaries `site/languages/<code>.js` for the other scripts; `keys` writes `language-keys.txt`, the list of every English text of the page and the pictures |
| `check_languages.py` | Exits 1 with a list when a language is behind English: a new or changed English text, a text missing from a dictionary or no longer used, a picture out of date; the numbers of the run are not checked |

From the root of the orchestrator:

```sh
PYTHONDONTWRITEBYTECODE=1 python tools/showcase/make_svgs.py
PYTHONDONTWRITEBYTECODE=1 python tools/showcase/replay.py
PYTHONDONTWRITEBYTECODE=1 python tools/showcase/make_table.py --product <folder of the product>
PYTHONDONTWRITEBYTECODE=1 python tools/showcase/languages.py keys
PYTHONDONTWRITEBYTECODE=1 python tools/showcase/check_languages.py
```

`make_svgs.py` and `replay.py` draw English and every language of `site/languages/`.

`replay.py --status-repo <status server> --dev-repo <development repository>`
reads the history again from git, the status commits of the run and its
merges, and writes the data file and the picture. The data file keeps the
bounds of its run too: the run of 24.12.2026 is kept in
`run-replay-data-2026-12-24.json` and drawn again with
`replay.py --data tools/showcase/run-replay-data-2026-12-24.json`.

## Languages

The page `site/index.html` and the pictures are shown in English, German,
Spanish, French, Italian, Polish, Portuguese, Turkish and Ukrainian;
`README.md` and the other Markdown pages stay English. Each language other than English is one dictionary, `site/languages/<code>.js`: the English text as the key, its
translation as the value. The object inside `i18nAdd(...)` is strict JSON
(double quotes, no comma after the last pair, no comments inside it), so the
page loads it with `<script src>` and the scripts here read the same file. A
text missing from a dictionary stays English. `language-keys.txt` lists every
English text of the page and the pictures, one per line.

The page picks the language from its address (`index.html?lang=uk`), else the
last one chosen in the list of its top bar; its pictures come from
`assets/<code>/`, drawn from the same dictionary.

To add a language:

1. Write `site/languages/<code>.js` like the others: `i18nAdd("<code>", "<name of the language in it>", { ... });`.
2. Add `<script src="languages/<code>.js"></script>` to the head of `site/index.html`.
3. Translate the texts of `language-keys.txt` into it, then run the scripts above.

When an English text of the page or of a picture changes, translate the new
text into every dictionary and run `python tools/showcase/languages.py keys`.

`check_languages.py` is run before any publication of the showcase. The git hook of
this repository runs it by itself on every commit that touches the showcase
or `README.md`, after the check for secrets. Install it once after every
clone, from the root of this repository:

```sh
cp tools/git-hooks/pre-commit.sh .git/hooks/pre-commit
```
