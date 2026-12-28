"""The languages of the showcase page and its pictures, shared by the scripts.

English is the source: every text of the page site/index.html and of the
pictures in assets/ is written in English, and that English text is the key
of its translation. Each other language is one file, site/languages/<code>.js:

    i18nAdd("uk", "Українська", {
      "English text": "translation",
      ...
    });

The page loads the file with <script src>; the scripts here read the same file:
the object inside i18nAdd(...) is strict JSON (double quotes, no comma after
the last pair, no comments inside), so json.loads() reads it as it is. A text
missing from a dictionary, or translated as an empty string, stays English.

A text may hold places for values, "{n}" or "{name}": "Phase {n}. {name}".
The translation keeps the same places, in any order.

README.md and the other Markdown pages (docs/) stay English.

    python tools/showcase/languages.py keys   write language-keys.txt: every English text
                                         the page and the pictures translate
"""

import html
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
DICTIONARIES = ROOT / "site" / "languages"
KEYS_FILE = HERE / "language-keys.txt"
PAGE = ROOT / "site" / "index.html"

# Words of the units in the numbers: "2 h 27 min", "6.6 M".
UNITS = ("h", "min", "M")

# Every text asked for, in the order of the first ask: the list of keys.
USED = {}


def read(path):
    return Path(path).read_text(encoding="utf-8")


def write(path, text):
    Path(path).write_text(text, encoding="utf-8", newline="\n")


# ---------- dictionaries ----------

ADD = re.compile(r'^i18nAdd\(\s*"([a-z]{2,3})"\s*,\s*("(?:[^"\\]|\\.)*")\s*,\s*(\{.*\})\s*\);\s*$', re.M | re.S)


def unique_pairs(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError(f"the text {key!r} is translated twice")
        seen[key] = value
    return seen


def load(code):
    """(name of the language, {English: translation}) from site/languages/<code>.js."""
    path = DICTIONARIES / f"{code}.js"
    name = path.relative_to(ROOT).as_posix()
    text = "\n".join(line for line in read(path).splitlines() if not line.startswith("//"))
    match = ADD.search(text)
    if not match or match.group(1) != code:
        raise SystemExit(f'{name}: not one i18nAdd("{code}", "<name>", {{...}});')
    try:
        return json.loads(match.group(2)), json.loads(match.group(3), object_pairs_hook=unique_pairs)
    except ValueError as error:
        raise SystemExit(f"{name}: the texts are not strict JSON: {error}")


def languages():
    """[(code, name)] of every dictionary in site/languages/, English not included."""
    codes = sorted(p.stem for p in DICTIONARIES.glob("*.js") if p.stem != "languages")
    return [(code, load(code)[0]) for code in codes]


class Texts:
    """The texts of one language: texts("English", n=5) gives the translation."""

    def __init__(self, code="en"):
        self.code = code
        self.texts = {} if code == "en" else load(code)[1]

    def __call__(self, english, **values):
        USED.setdefault(english, None)
        text = self.texts.get(english) or english
        for name, value in values.items():
            text = text.replace("{" + name + "}", str(value))
        return text

    def units(self, text):
        """The units of a number in this language: '2 h 27 min', '6.6 M'."""
        return " ".join(self(word) if word in UNITS else word for word in text.split(" "))


# ---------- the list of keys ----------

def page_keys():
    """The English texts marked on the page: data-i18n (with the texts of its
    data-arg-* values), data-i18n-html, data-i18n-attr and the labels of the
    table cells (data-label)."""
    text = re.sub(r"<!--.*?-->|<script\b.*?</script>", "", read(PAGE), flags=re.S)
    keys = []

    def norm(s):
        return re.sub(r"\s+", " ", s).strip()

    for tag in re.finditer(r"<(\w+)([^<>]*)>", text):
        name, attrs = tag.group(1), tag.group(2) + " "
        found = dict((k, html.unescape(v)) for k, v in re.findall(r'([\w-]+)="([^"]*)"', attrs))
        if found.get("data-i18n"):
            keys.append(found["data-i18n"])
            # the values put into its places are translated too: a phase name, not a number
            keys += [v for k, v in found.items() if k.startswith("data-arg-") and re.search("[a-z]", v)]
        elif re.search(r"\sdata-i18n\s", attrs):
            inner = re.match(rf"([^<]*)</{name}>", text[tag.end():])
            if not inner:
                raise SystemExit(f"site/index.html: <{name} data-i18n> holds tags; use data-i18n-html")
            keys.append(norm(html.unescape(inner.group(1))))
        if re.search(r"\sdata-i18n-html\s", attrs):
            keys.append(norm(re.match(rf"(.*?)</{name}>", text[tag.end():], re.S).group(1)))
        for attr in found.get("data-i18n-attr", "").split():
            keys.append(found[attr])
        if "data-label" in found:
            keys.append(found["data-label"])
    return keys


def used_keys():
    """Every English text a person sees on the page and in the pictures."""
    import make_svgs
    import replay

    USED.clear()
    for key in page_keys():
        USED.setdefault(key, None)
    make_svgs.render(Texts("en"))
    # The runs kept from before (run-replay-data-<date>.json) keep their
    # words, so their pictures are drawn again in every language.
    for older in sorted(HERE.glob("run-replay-data-*.json")):
        replay.render(replay.prepare(data=older), Texts("en"))
    replay.render(replay.prepare(), Texts("en"))
    for key in USED:
        if "\n" in key or not key.strip():
            raise SystemExit(f"a key must be one line of text: {key!r}")
    return list(USED)


def keys():
    found = used_keys()
    write(KEYS_FILE, "".join(key + "\n" for key in found))
    print(f"{len(found)} keys in {KEYS_FILE.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:] != ["keys"]:
        raise SystemExit(__doc__)
    keys()
