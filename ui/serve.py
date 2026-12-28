"""Serve the orchestrator page on this machine and let it look at the disk.

A browser does not let a page read the disk by a path that a person types.
This small server runs next to the browser and answers the page for it:
whether a folder exists and which files it holds, the text of the plan files
in it, and it creates a folder when the person asks. It listens on 127.0.0.1
only and uses the Python standard library only, on
Windows and on Linux alike.

    python serve.py              # then open http://127.0.0.1:8765/
    python serve.py --port 9000

The page asks:

    GET  /                          the page itself
    GET  /api/folder?path=<dir>     does the folder exist, which files are in it
    GET  /api/plan?path=<dir>       the same, plus the text of the plan files, the tasks
                                    as the orchestrator reads them, and the folders
                                    of the project that the plan folder suggests
    GET  /api/browse?path=<dir>     the folders in it, to choose one; no path: the drives
    GET  /api/results?path=<dir>    the same as /api/folder, plus the text of the report files
    POST /api/folder/create         {"path": "<dir>"}: create the folder

Nothing here starts the agents.
"""

import argparse
import json
import os
import re
import string
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs, urlparse

PAGE = Path(__file__).with_name("new-run.html")
# The scripts of the orchestrator, next to this folder: the tasks of a plan
# are read by the same code that the orchestrator reads them with.
TOOLS = Path(__file__).resolve().parent.parent / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
try:
    import status  # noqa: E402
except ImportError:          # the page was copied without the scripts
    status = None
HOST = "127.0.0.1"
DEFAULT_PORT = 8765

# The files of a plan folder whose text the page reads; other files are only
# listed by name.
PLAN_FILE = re.compile(r"^(tasks\.md|status\.json|problems\.md|phase-[^/\\]+\.md)$")
REPORT_FILE = re.compile(r"^(agents|phases|summary|tokens)\.md$")
MAX_FILE_BYTES = 2 * 1024 * 1024

# A request that changes the disk must carry this header. A page of another
# site cannot add a header of its own to a request here without the consent
# of this server, which it never gives, so such a page cannot create folders.
GUARD_HEADER = "X-Orchestrator-Page"


def describe_folder(path):
    """Whether the folder exists, and the names of the files right in it."""
    folder = Path(path)
    if not folder.exists():
        return {"path": str(folder), "exists": False}
    if not folder.is_dir():
        return {"path": str(folder), "exists": True, "isDir": False}
    entries = list(folder.iterdir())
    return {
        "path": str(folder),
        "exists": True,
        "isDir": True,
        "empty": not entries,
        "files": sorted(entry.name for entry in entries if entry.is_file()),
    }


def read_files(path, wanted):
    """The folder as describe_folder gives it, plus the text of the files whose names match wanted."""
    info = describe_folder(path)
    if info.get("isDir"):
        info["texts"] = {}
        for name in info["files"]:
            file = Path(path, name)
            if wanted.match(name) and file.stat().st_size <= MAX_FILE_BYTES:
                info["texts"][name] = file.read_text(encoding="utf-8", errors="replace")
    return info


def read_plan(path):
    """A plan folder: tasks.md, the phase files, status.json, problems.md.
    The status file of the folder docs/tasks lives with the reports, in
    docs/results/status.json; it is read from there, under its name. With
    them: the tasks as the orchestrator reads them (read_tasks), and the
    folders of the project that the plan folder suggests (suggest)."""
    folder = Path(path)
    inner = folder / "docs" / "tasks"
    if not (folder / "tasks.md").is_file() and (inner / "tasks.md").is_file():
        info = read_plan(inner)      # the folder of the project: its plan is in docs/tasks
        info["planFolder"] = str(inner)
        return info
    info = read_files(path, PLAN_FILE)
    status_file = folder.parent / "results" / "status.json"
    if (info.get("isDir") and folder.name == "tasks" and folder.parent.name == "docs"
            and "status.json" not in info["texts"] and status_file.is_file()
            and status_file.stat().st_size <= MAX_FILE_BYTES):
        info["texts"]["status.json"] = status_file.read_text(encoding="utf-8", errors="replace")
        info["files"] = sorted({*info["files"], "status.json"})
    info["suggest"] = suggest(folder)
    if info.get("isDir") and "tasks.md" in info["files"]:
        info["plan"] = read_tasks(folder)
    return info


# ---- The folders of the project ---------------------------------------------
#
# The plan is in the folder of the project, or in its docs/tasks. The code
# goes into the folder of the project, the reports into its docs/results,
# in a folder named after the branch, and the working copies into its tmp.

def project_of(folder):
    """The folder of the project of a plan folder."""
    folder = Path(folder)
    if folder.name.lower() == "tasks" and folder.parent.name.lower() == "docs":
        return folder.parent.parent
    return folder


def current_branch(project):
    """The branch the repository of the project is on; main when the project
    is not a repository of its own yet or is on no branch."""
    if not (Path(project) / ".git").exists():
        return "main"
    try:
        done = subprocess.run(["git", "-C", str(project), "symbolic-ref", "--quiet", "--short", "HEAD"],
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return "main"
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else "main"


def suggest(folder):
    """The folders of the form that follow from the plan folder."""
    project = project_of(folder)
    return {
        "project": str(project),
        "code": str(project),
        "results": str(project / "docs" / "results"),
        "temp": str(project / "tmp"),
        "branch": current_branch(project),
    }


# ---- The tasks of a plan, as the orchestrator reads them ---------------------
#
# At its start the orchestrator has the agent task-finder find the tasks in
# the text, and keeps what it found, the index, in the status file. When
# that index is there and the files did not change since, the tasks are
# read by it. Otherwise this page finds the cards by their headings, as the
# format of the tasks writes them ("### Задача 1.4. Название", "### EVC-67:
# Title", "### Контрольная точка К1"), and the scripts of the orchestrator
# check them and read the rest: the phase, the dependencies, the review of
# each phase. A plan in another form is read only by the orchestrator.

TASK_WORDS = r"(?:Задача|Task|Контрольная\s+точка|Checkpoint)"
CARD_HEADING = re.compile(
    rf"^(?P<level>#{{2,6}})\s+(?:(?P<word>{TASK_WORDS})\s+)?"
    rf"(?P<marker>[^\s.:]\S*?(?:\s\d+)?)(?:\s*[.:](?:\s+(?P<title>.*?))?)?\s*$",
    re.IGNORECASE)
PHASE_HEADING = re.compile(r"^#{1,6}\s+(?:Фаза|Phase|Этап|Stage)\s+(?P<id>[^\s.:]+)\s*[.:]?\s*(?P<title>.*?)\s*$",
                           re.IGNORECASE)
ANY_HEADING = re.compile(r"^(#{1,6})\s")
RULE = re.compile(r"^---+\s*$")
TASK_LABELS = re.compile(r"(?:Готово,?\s+когда|Done\s+when|Что\s+сделать|What\s+to\s+do)", re.IGNORECASE)


def card_heading(line):
    """The heading of a card in the line, or None: a marker with a word
    before it ("Задача", "Task") or a title after it, not a phase."""
    heading = CARD_HEADING.match(line)
    if not heading or PHASE_HEADING.match(line) or not (heading.group("word") or heading.group("title") is not None):
        return None
    return heading


def cards_by_headings(folder):
    """The cards of the files of the tasks found by their headings, as an
    index: the file, the marker and the first and last line of each."""
    entries, titles = [], {}
    for path in status.card_files(folder / "tasks.md"):
        if not path.is_file():
            continue
        lines = status.file_lines(path)
        for number, line in enumerate(lines):
            heading = card_heading(line)
            if not heading:
                continue
            word, title = heading.group("word"), heading.group("title")
            level = len(heading.group("level"))
            end = number + 1
            while end < len(lines):
                other = ANY_HEADING.match(lines[end])
                if RULE.match(lines[end]) or (other and (len(other.group(1)) <= level or card_heading(lines[end]))):
                    break
                end += 1
            while end > number + 1 and not lines[end - 1].strip():
                end -= 1
            if not word and not TASK_LABELS.search("\n".join(lines[number:end])):
                continue                      # a section with a number, not a task
            marker = heading.group("marker")
            if status.is_task_id(marker.translate(status.CYRILLIC_LOOKALIKES)):
                marker = marker.translate(status.CYRILLIC_LOOKALIKES)
            entries.append({"file": path.name, "marker": marker, "start": number + 1, "end": end})
            titles[marker] = (title or "").strip().strip("*_`").strip()
    return entries, titles


def phase_titles(folder):
    """The name of each phase: the first heading of phase-N.md, else the
    heading of the phase in tasks.md."""
    titles = {}
    for path in status.card_files(folder / "tasks.md"):
        if not path.is_file():
            continue
        for line in status.file_lines(path):
            heading = PHASE_HEADING.match(line)
            if heading and heading.group("title"):
                own = path.name == f"phase-{heading.group('id')}.md"
                if own or heading.group("id") not in titles:
                    titles[heading.group("id")] = heading.group("title")
    return titles


def stored_index(folder):
    """The index the orchestrator kept for this folder, when the files of
    the tasks did not change since: in docs/results/status.json, or next to
    the tasks in the older layout."""
    tasks_file = folder / "tasks.md"
    for path in (status.status_of_tasks(folder), folder / status.STATUS_NAME):
        try:
            index = json.loads(path.read_text(encoding="utf-8")).get("index")
        except (OSError, ValueError, AttributeError):
            continue
        if index and status.index_fresh(tasks_file, index):
            return index
    return None


def read_tasks(folder):
    """The tasks of the plan: {"tasks": [{"id", "title", "phase", "deps",
    "checkpoint", "review"}], "phases": [...], "hasPhases", "phaseTitles",
    "source": "index" or "headings"}, or {"problem": why they could not be
    read here}."""
    if status is None:
        return {"problem": "the scripts of the orchestrator are not next to this page"}
    folder = Path(folder)
    tasks_file = folder / "tasks.md"
    try:
        index, source = stored_index(folder), "index"
        entries, titles = cards_by_headings(folder)
        if index is None:
            if not entries:
                return {"problem": "no task cards with headings were found"}
            index, source = status.check_index(tasks_file, entries), "headings"
        cards = status.read_cards(tasks_file, index=index)
    except status.StatusError as error:
        return {"problem": str(error)}
    except (OSError, ValueError) as error:
        return {"problem": str(error)}
    tasks = [{
        "id": card["id"],
        "title": titles.get(card["id"]) or "",
        "phase": status.phase_of_card(card),
        "deps": card["deps"],
        "checkpoint": status.is_checkpoint(card["id"]),
        "review": status.is_review(card),
    } for card in cards]
    phases = status.phases_of_cards(cards)
    return {"tasks": tasks, "phases": phases, "hasPhases": any(phase != status.NO_PHASE for phase in phases),
            "phaseTitles": phase_titles(folder), "source": source}


def read_results(path):
    """A folder of the work report: agents.md, phases.md or summary.md, tokens.md."""
    return read_files(path, REPORT_FILE)


def roots():
    """Where choosing a folder starts: the drives on Windows, / elsewhere."""
    if os.name == "nt":
        return [f"{letter}:\\" for letter in string.ascii_uppercase if os.path.exists(f"{letter}:\\")]
    return ["/"]


def browse(path):
    """What a folder holds, to choose one the way a file manager shows it:
    its folders first, each marked when it holds a plan (tasks.md), then its
    files, with the time each was changed and the size of each file."""
    if not path:
        folders = [{"name": root, "path": root, "hasPlan": False, "modified": None} for root in roots()]
        return {"path": "", "parent": None, "folders": folders, "files": [], "hasPlan": False}
    folder = Path(path)
    if not folder.is_dir():
        return {"error": f"{folder} is not a folder"}
    folders, files = [], []
    for entry in sorted(folder.iterdir(), key=lambda e: e.name.lower()):
        try:
            if entry.name.startswith("."):
                continue
            stat = entry.stat()
            if entry.is_dir():
                folders.append({"name": entry.name, "path": str(entry), "modified": stat.st_mtime,
                                "hasPlan": (entry / "tasks.md").is_file()})
            else:
                files.append({"name": entry.name, "modified": stat.st_mtime, "size": stat.st_size})
        except OSError:          # what this user may not open is left out
            continue
    parent = "" if folder.parent == folder else str(folder.parent)
    return {"path": str(folder), "parent": parent, "folders": folders, "files": files,
            "hasPlan": (folder / "tasks.md").is_file()}

class ThreadingServer(ThreadingMixIn, HTTPServer):
    """One thread per request. Written out here because ThreadingHTTPServer
    appeared only in Python 3.7, and RHEL 8 has Python 3.6."""

    daemon_threads = True


class PageHandler(BaseHTTPRequestHandler):
    """Answers the page; every path it gets must be absolute."""

    def do_GET(self):
        if not self.from_this_machine():
            return
        url = urlparse(self.path)
        if url.path in ("/", "/new-run.html"):
            return self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        language = re.fullmatch(r"/languages/([a-z]{2})\.js", url.path)
        if language:
            texts = PAGE.with_name("languages") / (language.group(1) + ".js")
            if texts.is_file():
                return self.send(200, texts.read_bytes(), "text/javascript; charset=utf-8")
            return self.send_json({"error": "no such language"}, 404)
        if url.path == "/run-schemes.js":
            return self.send(200, PAGE.with_name("run-schemes.js").read_bytes(), "text/javascript; charset=utf-8")
        if url.path not in ("/api/folder", "/api/plan", "/api/browse", "/api/results"):
            return self.send_json({"error": "not found"}, 404)
        path = parse_qs(url.query).get("path", [""])[0].strip()
        if url.path == "/api/browse":
            try:
                return self.send_json(browse(path) if not path or Path(path).is_absolute()
                                      else {"error": "the path must be absolute"})
            except OSError as error:
                return self.send_json({"error": str(error)}, 500)
        if not Path(path).is_absolute():
            return self.send_json({"error": "the path must be absolute, for example D:\\Projects\\my-project"}, 400)
        try:
            read = {"/api/folder": describe_folder, "/api/plan": read_plan, "/api/results": read_results}
            info = read[url.path](path)
        except OSError as error:
            return self.send_json({"error": str(error)}, 500)
        self.send_json(info)

    def do_POST(self):
        if not self.from_this_machine():
            return
        if self.headers.get(GUARD_HEADER) != "1":
            return self.send_json({"error": "only the orchestrator page may change the disk"}, 403)
        if urlparse(self.path).path != "/api/folder/create":
            return self.send_json({"error": "not found"}, 404)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self.send_json({"error": "the body must be JSON"}, 400)
        path = str(body.get("path", "")).strip()
        if not Path(path).is_absolute():
            return self.send_json({"error": "the path must be absolute"}, 400)
        try:
            Path(path).mkdir(parents=True, exist_ok=True)
        except OSError as error:
            return self.send_json({"error": str(error)}, 500)
        self.send_json(describe_folder(path))

    def from_this_machine(self):
        """Refuse a request that names another host, so that a site whose name
        points to 127.0.0.1 cannot reach the disk through this server."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        if host in (HOST, "localhost"):
            return True
        self.send_json({"error": "open the page as http://127.0.0.1"}, 403)
        return False

    def send_json(self, data, status=200):
        self.send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def send(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description="Serve the orchestrator page on this machine.")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port to listen on (default {DEFAULT_PORT})")
    port = parser.parse_args().port
    server = ThreadingServer((HOST, port), PageHandler)
    print(f"The orchestrator page: http://{HOST}:{port}/   (Ctrl+C stops the server)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
