"""Checks that the languages of the showcase page and its pictures have not
fallen behind English. Run from anywhere:

    python tools/showcase/check_languages.py      exit 1 with a list, 0 when all is fine

What is checked:

  - every English text a person sees on the page site/index.html and in the
    pictures of assets/ is in tools/showcase/language-keys.txt, the list the
    translators work from. A text that is not there is new or changed: it is
    named with every language whose dictionary still lacks it. A text of the
    list that is no longer used is named too;
  - every dictionary site/languages/<code>.js that has texts translates every text
    of the page and the pictures, and holds no text that is no longer used.
    A dictionary with no texts at all is a language not started yet: it is
    named, not counted as an error, and it shows English;
  - each dictionary is loaded by site/index.html;
  - the generated parts are current: the blocks of make_table.py and the
    pictures of make_svgs.py and replay.py in assets/ and assets/<code>/,
    and no translated text of a picture leaves its box.

Nothing is written: the pictures are drawn in memory and compared.
"""

import sys

import languages
import make_svgs
import make_table
import replay

ROOT = languages.ROOT
KEYS = languages.KEYS_FILE.relative_to(ROOT).as_posix()


def rel(path):
    return path.relative_to(ROOT).as_posix()


class Report:
    def __init__(self):
        self.groups = []

    def add(self, problems, hint):
        if problems:
            self.groups.append((problems, hint))

    def print(self):
        for problems, hint in self.groups:
            for line in problems:
                print("  " + line)
            print("  -> " + hint)
            print()


def check_texts(report):
    used = languages.used_keys()
    listed = languages.read(languages.KEYS_FILE).splitlines() if languages.KEYS_FILE.exists() else []
    langs = {code: languages.load(code)[1] for code, _ in languages.languages()}
    page = languages.read(languages.PAGE)

    new = [key for key in used if key not in listed]
    report.add([f"new or changed, missing in {', '.join(c for c, t in langs.items() if not t.get(key)) or 'none'}: "
                f"{key}" for key in new],
               f"translate the text into site/languages/<code>.js of each language named, "
               f"then record it in the list: python tools/showcase/languages.py keys")
    report.add([f"in {KEYS} but no longer used: {key}" for key in listed if key not in used],
               "remove its line from each dictionary, then run: python tools/showcase/languages.py keys")

    not_started, missing, stale = [], [], []
    for code, texts in langs.items():
        if not texts:
            not_started.append(code)
            continue
        missing += [f"site/languages/{code}.js: missing: {key}" for key in used
                    if key not in new and not texts.get(key)]
        stale += [f"site/languages/{code}.js: no longer used: {key}" for key in texts if key not in used]
    if not_started:
        print("Not started yet, shown in English: " + ", ".join(not_started))
        print()
    report.add(missing, "translate each text into its dictionary (the English text is the key)")
    report.add(stale, "the English text changed or went away: translate the new one, then remove the old line")
    report.add([f"site/languages/{code}.js is not loaded by site/index.html" for code in langs
                if f'<script src="languages/{code}.js"></script>' not in page],
               'add <script src="languages/<code>.js"></script> to the head of site/index.html')


def check_generated(report):
    run = make_table.collect()
    stale = []
    for path, parts in make_table.blocks(run).items():
        before = languages.read(path)
        after = before
        for name, body in parts.items():
            after = make_table.fill(after, name, body, path)
        if after != before:
            stale.append(f"{rel(path)}: the numbers of the run are out of date")
    report.add(stale, "run: python tools/showcase/make_table.py")

    pictures, wide = [], []
    the_run = replay.prepare()
    for code in ["en"] + [code for code, _ in languages.languages()]:
        make_svgs.problems.clear()
        texts = languages.Texts(code)
        drawn = make_svgs.render(texts)
        wide += make_svgs.problems
        drawn["run-replay.svg"] = replay.render(the_run, texts)
        for name, svg in drawn.items():
            path = ROOT / "assets" / (name if code == "en" else f"{code}/{name}")
            if not path.exists() or languages.read(path) != svg:
                pictures.append(f"{rel(path)}: not what the scripts draw now")
    report.add(wide, "shorten the translation so that it fits its box (the English text shows how long it may be)")
    report.add(pictures, "run: python tools/showcase/make_svgs.py and python tools/showcase/replay.py")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    if args:
        raise SystemExit(__doc__)
    report = Report()
    check_texts(report)
    check_generated(report)
    if report.groups:
        print("The languages of the showcase are behind English:")
        print()
        report.print()
        return 1
    print("The languages of the showcase are up to date.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
