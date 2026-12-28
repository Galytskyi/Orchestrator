"""The Jira mirror of the status script: a side copy of the statuses in Jira.

Jira can show the statuses as a side copy; the status file stays the one
source of truth. A task is repeated in Jira once the command `jira` has
opened its issue and kept the key in the status file; a key written in the
text of a task is not read, and nothing else depends on the key. The
switch TASKS_USE_JIRA turns the mirror on:

    off  (the default; also when the switch is not set) Jira is not touched
    on   after every pushed change, the moved tasks are moved in Jira too,
         and a task taken into work is assigned to the owner of the
         account the script signs in with; the first claim gives an issue
         with an empty description the whole text of its task, and each
         move adds a short
         comment: taken, handed in for the test, the reason of a return,
         done with its time and commits. Needs TASKS_JIRA_URL, the address
         of Jira, and TASKS_JIRA_AUTH_FILE, a file outside git with two
         lines: the account email and the API token. TASKS_JIRA_STATUSES
         names the statuses of Jira for todo, in progress, test, done
         and blocked, separated by commas; by default
         "To Do,In Progress,Test,Done,Blocked". TASKS_JIRA_KEY names
         the project the command `jira` opens issues in

A failure of Jira only warns: the status change stays, and the problems
file gets a minor finding. "on" without the address or the account file
stops the script before it reads or changes anything.

The status script (status.py next to this module) loads the mirror only
with TASKS_USE_JIRA=on, through `jira_mirror()`, and calls it in three
places: `jira_settings` when it starts, `mirror_in_jira` after every pushed
change, and `command_jira` for the command `jira`. With the switch off this
module is not loaded at all.

The mirror reads the rules of the status file from the script that loaded
it, through `script`: the same script that runs, also when it runs as a
program or is loaded by a test.
"""

import base64
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# The status script that loaded this module, by its names; set by `bind`.
script = None


class Script:
    """The names of the status script, read when they are used, so that a
    name the script changes later is seen as well."""

    def __init__(self, names):
        self.__dict__ = names


def bind(names):
    """Read the rules of the status file from the script whose global names
    are `names`."""
    global script
    if script is None or script.__dict__ is not names:
        script = Script(names)


# The switch for the Jira mirror and its settings. "on" repeats every change
# of a status in Jira; "off", or no variable, leaves Jira alone. The file
# with the account lies outside git and holds two lines: the email of the
# account and its API token. The statuses of Jira are named in the order
# todo, in progress, test, done, blocked, separated by commas.
JIRA_URL_VARIABLE = "TASKS_JIRA_URL"
JIRA_AUTH_FILE_VARIABLE = "TASKS_JIRA_AUTH_FILE"
JIRA_STATUSES_VARIABLE = "TASKS_JIRA_STATUSES"
# The key of the Jira project the orchestrator opens issues in, such as
# "EVC", for the tasks and phases that have no issue yet (command `jira`).
JIRA_PROJECT_VARIABLE = "TASKS_JIRA_KEY"
# The types of the issues it opens: a phase is an epic, a task a task of it.
JIRA_TASK_TYPE = "Task"
JIRA_PHASE_TYPE = "Epic"
# The rights in the project that the command `jira` needs.
JIRA_PERMISSIONS = ("CREATE_ISSUES", "EDIT_ISSUES", "TRANSITION_ISSUES", "ADD_COMMENTS")
# Jira takes a summary of at most this many characters.
JIRA_SUMMARY_LENGTH = 255
JIRA_STATUS_KEYS = ("todo", "in_progress", "test", "done", "blocked")
DEFAULT_JIRA_STATUSES = ("To Do", "In Progress", "Test", "Done", "Blocked")

# Jira is a side copy, so a slow Jira must not hold the run for long.
JIRA_TIMEOUT_SECONDS = 10

# The field that marks an issue as stopped, found by its name, and the
# value that sets the mark.
JIRA_FLAG_FIELD = "Flagged"
JIRA_FLAG_VALUE = "Impediment"

# Plain http is allowed only to this machine, for a test server: the API
# token never travels unencrypted over the network.
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")

# ---------------------------------------------------------------------------
# The Jira mirror. The status file is the one source of truth; Jira only
# repeats it, as a side copy, so that people see the run on the board. Once
# a change is pushed, each task whose status it moved is moved in Jira too,
# through the REST API of Jira Cloud (version 3):
#
#     in_progress          -> "In Progress", and the issue is assigned to
#                             the owner of the account of the script, so
#                             that the board shows who does the work; on
#                             the first claim an issue with an empty
#                             description gets one from the card
#     test                 -> "Test"
#     done                 -> "Done"
#     todo, started before -> "In Progress": the work on the task goes on
#                             (a reject, a release, a lease that ran out)
#     todo, never started  -> "To Do": the task is back at the start (reset)
#     blocked              -> "Blocked" when the issue has a transition
#                             there; otherwise the status stays and the
#                             issue gets the flag "Impediment"; in both
#                             cases a comment with the reason
#     out of blocked       -> the flag is cleared when it is set, and the
#                             issue goes to the status of its new state
#
# Every move but a reset also adds a short comment: who took the task and
# which attempt it is, the hand-in for the test, the reason of a return to
# the queue (the verdict of the tester, a hang), and at the end how long the
# task took and its commits. So the issue tells the story of the task
# without the status file.
#
# The issue is the key of the task; a task without a key is left alone. An
# issue that is already in the status is not moved. A failure of Jira never
# stops the run: the status change stays, a warning goes to the error
# output and a minor finding to the problems file.


class JiraError(Exception):
    """Jira did not answer, or refused a request."""


class NoTransitionError(JiraError):
    """The issue has no transition to the status asked for."""


class JiraSettings:
    """Where Jira is, how to sign in and the names of its statuses.

    The API token lives only in the header of the requests; no message of
    the script ever holds it."""

    def __init__(self, url, email, token, statuses, project=None):
        self.url = url.rstrip("/")
        self.project = project or None
        credentials = f"{email}:{token}".encode("utf-8")
        self.authorization = "Basic " + base64.b64encode(credentials).decode("ascii")
        self.statuses = dict(zip(JIRA_STATUS_KEYS, statuses))
        # A request to this machine, to a test server, never goes through
        # a proxy that the system may have set.
        handlers = []
        if urllib.parse.urlsplit(self.url).hostname in LOOPBACK_HOSTS:
            handlers.append(urllib.request.ProxyHandler({}))
        self.opener = urllib.request.build_opener(*handlers)
        # The id of the field "Flagged", looked up on first use: False
        # until then, None when Jira has no such field.
        self.flag_field = False
        # The account id of the owner of the token, looked up on first use.
        self.account_id = None


def jira_settings(environment):
    """The settings of the Jira mirror, or None when it is off. "on" with a
    missing address or account file is a wrong call: the run must not start
    believing that Jira follows it."""
    value = environment.get(script.JIRA_SWITCH, "").strip()
    if not value or value.lower() == script.SWITCH_OFF:
        return None
    if value.lower() != script.SWITCH_ON:
        raise script.StatusError(script.EXIT_USAGE, f"{script.JIRA_SWITCH}={value}: allowed only {script.SWITCH_ON} or {script.SWITCH_OFF}")
    url = environment.get(JIRA_URL_VARIABLE, "").strip()
    if not url:
        raise script.StatusError(script.EXIT_USAGE, f"{script.JIRA_SWITCH}={script.SWITCH_ON} needs {JIRA_URL_VARIABLE}, the address of Jira")
    address = urllib.parse.urlsplit(url)
    secure = address.scheme == "https" or (address.scheme == "http" and address.hostname in LOOPBACK_HOSTS)
    if not (secure and address.hostname):
        raise script.StatusError(script.EXIT_USAGE, f"{JIRA_URL_VARIABLE}={url}: needs an https address")
    auth_file = environment.get(JIRA_AUTH_FILE_VARIABLE, "").strip()
    if not auth_file:
        raise script.StatusError(
            script.EXIT_USAGE, f"{script.JIRA_SWITCH}={script.SWITCH_ON} needs {JIRA_AUTH_FILE_VARIABLE}, the file with the Jira account"
        )
    try:
        text = Path(auth_file).read_text(encoding="utf-8-sig")
    except OSError:
        raise script.StatusError(script.EXIT_USAGE, f"{JIRA_AUTH_FILE_VARIABLE}: cannot read {auth_file}") from None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) != 2:
        raise script.StatusError(
            script.EXIT_USAGE, f"{JIRA_AUTH_FILE_VARIABLE}: {auth_file} needs two lines, the account email and the API token"
        )
    names = environment.get(JIRA_STATUSES_VARIABLE, "").strip()
    statuses = [name.strip() for name in names.split(",")] if names else list(DEFAULT_JIRA_STATUSES)
    if len(statuses) != len(DEFAULT_JIRA_STATUSES) or not all(statuses):
        raise script.StatusError(
            script.EXIT_USAGE,
            f"{JIRA_STATUSES_VARIABLE}={names}: needs five names, for todo, in progress, test, done and blocked, "
            f"such as {','.join(DEFAULT_JIRA_STATUSES)}",
        )
    return JiraSettings(url, lines[0], lines[1], statuses, environment.get(JIRA_PROJECT_VARIABLE, "").strip())


def jira_request(jira, method, path, body=None):
    """One request to the REST API of Jira; returns the answer read from
    JSON, or None for an empty answer."""
    headers = {"Authorization": jira.authorization, "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(jira.url + path, data=data, headers=headers, method=method)
    try:
        with jira.opener.open(request, timeout=JIRA_TIMEOUT_SECONDS) as response:
            text = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as error:
        raise JiraError(f"{method} {path}: HTTP {error.code}{jira_error_text(error)}") from None
    except (urllib.error.URLError, OSError) as error:
        raise JiraError(f"{method} {path}: {getattr(error, 'reason', error)}") from None
    if not text.strip():
        return None
    try:
        return json.loads(text)
    except ValueError:
        raise JiraError(f"{method} {path}: the answer is not JSON") from None


def jira_error_text(error):
    """The first message of an error answer of Jira, after a colon; empty
    when the answer holds none."""
    try:
        answer = json.loads(error.read().decode("utf-8", errors="replace"))
    except (OSError, ValueError):
        return ""
    if not isinstance(answer, dict):
        return ""
    messages = list(answer.get("errorMessages") or []) + list((answer.get("errors") or {}).values())
    return f": {messages[0]}" if messages else ""


def issue_path(key, tail=""):
    return f"/rest/api/3/issue/{urllib.parse.quote(key)}{tail}"


def move_issue(jira, key, target):
    """Move the issue to the status named `target` through the transition
    that leads there; an issue already in it stays."""
    issue = jira_request(jira, "GET", issue_path(key, "?fields=status"))
    current = issue["fields"]["status"]["name"]
    if current.casefold() == target.casefold():
        return
    transitions = jira_request(jira, "GET", issue_path(key, "/transitions"))["transitions"]
    chosen = next((item for item in transitions if item["to"]["name"].casefold() == target.casefold()), None)
    if chosen is None:
        raise NoTransitionError(f"{key}: no transition from {current} to {target}")
    jira_request(jira, "POST", issue_path(key, "/transitions"), {"transition": {"id": chosen["id"]}})


def flag_field(jira):
    """The id of the field "Flagged", or None when Jira has none."""
    if jira.flag_field is False:
        fields = jira_request(jira, "GET", "/rest/api/3/field")
        jira.flag_field = next((field["id"] for field in fields if field.get("name") == JIRA_FLAG_FIELD), None)
    return jira.flag_field


def set_flag(jira, key):
    """Set the flag "Impediment" of the issue, when Jira has the field."""
    field = flag_field(jira)
    if field is not None:
        jira_request(jira, "PUT", issue_path(key), {"fields": {field: [{"value": JIRA_FLAG_VALUE}]}})


def clear_flag(jira, key):
    """Clear the flag of the issue, when Jira has the field and the issue
    holds the flag."""
    field = flag_field(jira)
    if field is None:
        return
    issue = jira_request(jira, "GET", issue_path(key, f"?fields={urllib.parse.quote(field)}"))
    if issue["fields"].get(field):
        jira_request(jira, "PUT", issue_path(key), {"fields": {field: None}})


def assign_to_account_owner(jira, key):
    """Assign the issue to the owner of the account the script signs in
    with; an issue assigned to that owner already stays as it is."""
    if jira.account_id is None:
        jira.account_id = jira_request(jira, "GET", "/rest/api/3/myself")["accountId"]
    issue = jira_request(jira, "GET", issue_path(key, "?fields=assignee"))
    assignee = issue["fields"].get("assignee") or {}
    if assignee.get("accountId") != jira.account_id:
        jira_request(jira, "PUT", issue_path(key, "/assignee"), {"accountId": jira.account_id})


def jira_document(paragraphs):
    """A text for Jira in the Atlassian Document Format that the API of
    version 3 takes for a description and a comment: one paragraph of
    plain text for each list of lines, the lines kept apart by line breaks.
    No other formatting, so that any text of a card is accepted."""
    content = []
    for lines in paragraphs:
        nodes = []
        for line in lines:
            if nodes:
                nodes.append({"type": "hardBreak"})
            nodes.append({"type": "text", "text": line})
        content.append({"type": "paragraph", "content": nodes})
    return {"type": "doc", "version": 1, "content": content}


def holds_text(node):
    """True when a node of an Atlassian document, or any node inside it,
    holds text other than spaces."""
    if not isinstance(node, dict):
        return False
    if node.get("type") == "text" and str(node.get("text", "")).strip():
        return True
    return any(holds_text(child) for child in node.get("content") or [])


def add_comment(jira, key, text):
    """Add a comment of plain text to the issue."""
    jira_request(jira, "POST", issue_path(key, "/comment"), {"body": jira_document([[text]])})


def describe_from_card(jira, key, tasks_file, task_id):
    """Give the issue the whole text of its task as the description, when
    the description in Jira is empty. A description that a person wrote in
    Jira stays as it is."""
    try:
        paragraphs = script.paragraphs_of(script.card_lines(tasks_file, task_id))
    except (OSError, ValueError, script.StatusError):
        return
    if not paragraphs:
        return
    issue = jira_request(jira, "GET", issue_path(key, "?fields=description"))
    if holds_text(issue["fields"].get("description")):
        return
    jira_request(jira, "PUT", issue_path(key), {"fields": {"description": jira_document(paragraphs)}})


def first_claim(task):
    """True when the task was just taken for the first time: the first claim
    sets the start time to the time of the claim, and a later claim keeps
    the start time."""
    return task["status"] == "in_progress" and task["started"] == task["taken"]


# How many commits of a task the comment at its end names at most.
COMMITS_IN_COMMENT = 20


def task_commits(task):
    """The short hashes of the commits of a task, newest first: the commits
    in its working folder whose message has a line that starts with the key
    of the task, made since its first claim, without merges. Empty when the
    working folder is not a folder in git any more."""
    folder = task.get("workspace")
    if not folder or not task.get("started") or not Path(folder).is_dir():
        return []
    result = script.git(
        folder,
        "log",
        "--no-merges",
        f"--max-count={COMMITS_IN_COMMENT}",
        f"--since={task['started']}",
        f"--grep=^{task['key']}:",
        "--format=%h",
        check=False,
    )
    return result.stdout.split() if result.returncode == 0 else []


def move_comment(task, before, failed):
    """The comment on a move of a task to its status now from the status
    `before`; `failed` tells that the move counted a failed attempt. None
    for a reset, which only puts the issue back to the start."""
    status = task["status"]
    if status == "in_progress":
        return f"Taken into work by {task['owner']}, attempt {task['attempts'] + 1}."
    if status == "test":
        return f"Handed in for the test by {task['owner']}."
    if status == "done":
        parts = ["Done: accepted by the tester."]
        if task["started"] and task["finished"]:
            parts.append(f"It took {script.minutes_between(task['started'], task['finished'])} min from the first claim.")
        parts.append(f"Attempts: {task['attempts'] + 1}.")
        commits = task_commits(task)
        if commits:
            parts.append("Commits: " + ", ".join(commits) + ".")
        return " ".join(parts)
    if status == "todo" and task["started"]:
        reason = f": {task['reason']}" if task["reason"] else ""
        if not failed:
            return f"Back to the queue with no failed attempt{reason}."
        verdict = "Not accepted after the test" if before == "test" else "Back to the queue"
        return f"{verdict}{reason}. Failed attempts: {task['attempts']}."
    if status == "todo" and task["reason"]:
        return f"Back to the start: {task['reason']}."
    return None


def block_issue(jira, key, reason, marker):
    """Show a blocked task: the issue goes to the status "Blocked" when it
    has a transition there, or else gets the flag; then the reason goes
    into a comment, which starts with the marker of the task."""
    try:
        move_issue(jira, key, jira.statuses["blocked"])
    except NoTransitionError:
        set_flag(jira, key)
    add_comment(jira, key, f"{marker}: Blocked in the run: {reason}")


def mirror_move(jira, task, before, failed, tasks_file):
    """Repeat in Jira one move of a task, from the status `before` to its
    status now, by the table at the top of this section; `failed` tells
    that the move counted a failed attempt. The description of the issue
    comes from the card in `tasks_file` or in a phase description next to
    it."""
    key = task["key"]
    status = task["status"]
    if status == "blocked":
        block_issue(jira, key, task["reason"], task["id"])
        return
    if before == "blocked":
        clear_flag(jira, key)
    if status == "todo":
        target = jira.statuses["in_progress" if task["started"] else "todo"]
    else:
        target = jira.statuses[status]
    move_issue(jira, key, target)
    if status == "in_progress":
        assign_to_account_owner(jira, key)
        if first_claim(task):
            describe_from_card(jira, key, tasks_file, task["id"])
    comment = move_comment(task, before, failed)
    if comment:
        add_comment(jira, key, f"{task['id']}: {comment}")


def mirror_in_jira(jira, repo, problems_file, moves):
    """Repeat the moves of a pushed change in Jira. A failure warns on the
    error output and adds a minor finding to the problems file; it never
    undoes the change and never ends the command with an error."""
    for task, before, failed in moves:
        if not task.get("key"):
            continue
        try:
            mirror_move(jira, task, before, failed, repo / script.in_tasks_folder(repo, script.TASKS_FILE))
        except JiraError as error:
            warn_jira_failure(repo, problems_file, task, str(error))
        except (KeyError, TypeError):
            warn_jira_failure(repo, problems_file, task, "an answer of Jira of an unknown shape")
    data = script.load(repo)
    for phase in dict.fromkeys(task["phase"] for task, _, _ in moves):
        record = script.phase_records(data).get(phase) or {}
        if not record.get("key"):
            continue
        try:
            move_issue(jira, record["key"], phase_target(jira, data, phase))
        except (JiraError, KeyError, TypeError) as error:
            print(f"warning: phase {phase} ({record['key']}): Jira issue not updated: {error}", file=sys.stderr)


def warn_jira_failure(repo, problems_file, task, reason):
    """Tell that Jira does not show the status of a task: a warning on the
    error output and a minor finding in the problems file. A failure to
    write the finding is only a warning as well."""
    text = f"Jira issue not updated, the status file says {task['status']}: {reason}"
    print(f"warning: {script.task_label(task)}: {text}", file=sys.stderr)
    try:
        script.note_problem(repo, problems_file, task["id"], text, later=True)
    except script.StatusError as failure:
        print(f"warning: the problems file is not updated: {failure}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Issues of Jira opened by the orchestrator. Jira only repeats tasks.md and
# the status file. With TASKS_USE_JIRA=on and the key of a project
# (TASKS_JIRA_KEY), the command `jira` first shows, and changes nothing,
# what Jira lacks: an issue for each task and phase that has none, in the
# status it has now; a person agrees once, and `jira --apply` does it and
# keeps the keys in the status file, in the entries of the tasks and of the
# phases. Only the orchestrator opens issues: a key written in the text of
# a task is not read. Later changes of the plan are repeated the same way:
#
#     the text of a task changed, its marker stayed  the same issue: a new
#                         description, back to its status now, a comment
#     a task or a phase is gone from the plan  its issue is closed with a
#                         comment, never deleted
#     the text and the marker changed  the old issue is closed, a new one
#                         is opened
#     a task moved to another phase  its issue moves to the issue of the
#                         new phase
#     a phase changed after its check  its issue goes back to work, with a
#                         comment
#
# What a person changes in Jira itself is never read. Every comment starts
# with the marker of its task or phase.


def ticket_summary(lines, marker, fallback):
    """The summary of an issue: the marker and the title of the task or the
    phase, from the first line of its text without the signs of a heading
    and the words up to the marker; `fallback` when the text has none."""
    first = next((line.strip() for line in lines if line.strip()), "")
    first = first.lstrip("#").strip().strip("*").strip()
    found = script.marker_pattern(marker).search(first.translate(script.CYRILLIC_LOOKALIKES))
    title = first[found.end():].lstrip(" .:-\u2013\u2014").strip() if found else first
    summary = f"{marker} {title}".strip() if title else fallback
    return summary[:JIRA_SUMMARY_LENGTH]


def phase_target(jira, data, phase):
    """The status of the issue of a phase: done when it is checked, in
    progress when a task of it was started, else to do."""
    record = script.phase_records(data).get(phase) or {}
    if record.get("checked"):
        return jira.statuses["done"]
    tasks = [task for task in data["tasks"] if task["phase"] == phase]
    return jira.statuses["in_progress" if any(task["started"] for task in tasks) else "todo"]


def task_target(jira, task):
    """The status of the issue of a task, by the table of the mirror."""
    status = task["status"]
    if status == "todo":
        return jira.statuses["in_progress" if task["started"] else "todo"]
    return jira.statuses[status]


def jira_plan(data, cards, folder):
    """What Jira lacks to repeat the plan, as a list of actions, each a
    dictionary with "do": create-phase, create-task, update-task,
    relink-task, close-task, reopen-phase or close-phase; the others name
    the task or the phase. Reads Jira not at all."""
    actions = []
    by_hash = {card["hash"]: card for card in cards}
    phases = [phase for phase in script.phases_of_cards(cards) if phase != script.NO_PHASE]
    records = script.phase_records(data)
    for phase in phases:
        record = records.get(phase) or {}
        if not record.get("key"):
            path = script.phase_file(folder, phase)
            lines = script.file_lines(path) if path else []
            actions.append({"do": "create-phase", "phase": phase,
                            "summary": ticket_summary(lines, phase, f"Phase {phase}"), "lines": lines})
        elif record.get("reopened") and record.get("ticket_reopened") != record["reopened"]:
            actions.append({"do": "reopen-phase", "phase": phase, "key": record["key"]})
    for phase, record in records.items():
        if record.get("key") and phase not in phases and not record.get("ticket_closed"):
            actions.append({"do": "close-phase", "phase": phase, "key": record["key"]})
    used = {task["key"] for task in data["tasks"] if task.get("key")}
    for task in data["tasks"]:
        card = by_hash.get(task["hash"])
        if card is None or script.is_review(card):
            continue
        lines = script.file_lines(folder / card["file"])[card["start"] - 1 : card["end"]]
        if not task.get("key"):
            actions.append({"do": "create-task", "task": task["hash"], "marker": task["id"], "phase": task["phase"],
                            "summary": ticket_summary(lines, task["id"], task["id"]), "lines": lines})
            continue
        if task.get("ticket_hash") and task["ticket_hash"] != task["hash"]:
            actions.append({"do": "update-task", "task": task["hash"], "marker": task["id"], "key": task["key"],
                            "lines": lines})
        if task.get("ticket_phase") and task["ticket_phase"] != task["phase"] and task["phase"] != script.NO_PHASE:
            actions.append({"do": "relink-task", "task": task["hash"], "marker": task["id"], "key": task["key"],
                            "phase": task["phase"]})
    # A task gone from the plan: its issue is closed, unless a task of the
    # plan still has its key.
    for task in data.get(script.STALE_KEY) or []:
        if task.get("key") and task["key"] not in used and not task.get("ticket_closed"):
            actions.append({"do": "close-task", "task": task.get("hash"), "marker": task["id"], "key": task["key"]})
            used.add(task["key"])
    return actions


def plan_lines(jira, data, actions):
    """The plan as lines for a person: what is opened, in which status,
    what is changed and what is closed."""
    tasks = {task["hash"]: task for task in data["tasks"]}
    creates = [action for action in actions if action["do"].startswith("create")]
    lines = []
    if creates:
        counts = {}
        for action in creates:
            if action["do"] == "create-task":
                target = task_target(jira, tasks[action["task"]])
            else:
                target = phase_target(jira, data, action["phase"])
            counts[target] = counts.get(target, 0) + 1
        phases = sum(action["do"] == "create-phase" for action in creates)
        lines.append(f"open: {phases} issues of phases, {len(creates) - phases} issues of tasks; "
                     + ", ".join(f"{count} in {target}" for target, count in counts.items()))
    words = {
        "create-phase": lambda action: f"  open phase {action['phase']}: {action['summary']}",
        "create-task": lambda action: f"  open task {action['marker']}: {action['summary']} -> "
                                      f"{task_target(jira, tasks[action['task']])}",
        "update-task": lambda action: f"  update {action['key']} of task {action['marker']}: its text changed, "
                                      f"back to {task_target(jira, tasks[action['task']])}",
        "relink-task": lambda action: f"  move {action['key']} of task {action['marker']} to phase {action['phase']}",
        "close-task": lambda action: f"  close {action['key']} of task {action['marker']}: gone from the plan",
        "reopen-phase": lambda action: f"  back to work {action['key']} of phase {action['phase']}: "
                                       "it changed after its check",
        "close-phase": lambda action: f"  close {action['key']} of phase {action['phase']}: gone from the plan",
    }
    lines.extend(words[action["do"]](action) for action in actions)
    return lines


def check_jira_access(jira, needs_project):
    """What keeps the command `jira` from working, one line each: no
    answer, a token that Jira refuses, no project, missing rights. Empty
    when all is well."""
    try:
        jira_request(jira, "GET", "/rest/api/3/myself")
    except JiraError as error:
        return [f"Jira does not let the account in: {error}"]
    if not jira.project:
        return [f"{JIRA_PROJECT_VARIABLE} names no project, and issues must be opened"] if needs_project else []
    project = urllib.parse.quote(jira.project)
    try:
        jira_request(jira, "GET", f"/rest/api/3/project/{project}")
        answer = jira_request(
            jira, "GET", f"/rest/api/3/mypermissions?projectKey={project}&permissions={','.join(JIRA_PERMISSIONS)}"
        )
    except JiraError as error:
        return [f"project {jira.project}: {error}"]
    rights = (answer or {}).get("permissions") or {}
    missing = [name for name in JIRA_PERMISSIONS if not (rights.get(name) or {}).get("havePermission")]
    return [f"project {jira.project}: the account lacks the rights {', '.join(missing)}"] if missing else []


def open_issue(jira, summary, issue_type, lines, parent=None):
    """Open an issue in the project; returns its key."""
    fields = {"project": {"key": jira.project}, "summary": summary, "issuetype": {"name": issue_type}}
    paragraphs = script.paragraphs_of(lines)
    if paragraphs:
        fields["description"] = jira_document(paragraphs)
    if parent:
        fields["parent"] = {"key": parent}
    return jira_request(jira, "POST", "/rest/api/3/issue", {"fields": fields})["key"]


def put_in_status(jira, key, task, marker):
    """Bring a new or changed issue of a task to the status of the task."""
    if task["status"] == "blocked":
        block_issue(jira, key, task["reason"], marker)
    else:
        move_issue(jira, key, task_target(jira, task))


def carry_out(jira, data, actions, remember=None):
    """Do the actions in Jira; returns what each one gave, as (action, key
    or None) for those that worked, and the lines of those that failed.
    `remember` gets the list of what worked after every action, so that an
    issue opened is never lost, even when the status file cannot take it
    then."""
    remember = remember or (lambda done: None)
    tasks = {task["hash"]: task for task in data["tasks"]}
    phase_keys = {phase: record.get("key") for phase, record in script.phase_records(data).items()}
    done, failed = [], []
    for action in sorted(actions, key=lambda one: not one["do"].endswith("phase")):
        try:
            kind = action["do"]
            if kind == "create-phase":
                key = open_issue(jira, action["summary"], JIRA_PHASE_TYPE, action["lines"])
                phase_keys[action["phase"]] = key
                target = phase_target(jira, data, action["phase"])
                if target != jira.statuses["todo"]:
                    move_issue(jira, key, target)
                done.append((action, key))
            elif kind == "create-task":
                task = tasks[action["task"]]
                key = open_issue(jira, action["summary"], JIRA_TASK_TYPE, action["lines"], phase_keys.get(task["phase"]))
                put_in_status(jira, key, task, action["marker"])
                done.append((action, key))
            elif kind == "update-task":
                task = tasks[action["task"]]
                try:
                    jira_request(jira, "PUT", issue_path(action["key"]),
                                 {"fields": {"description": jira_document(script.paragraphs_of(action["lines"]))}})
                except JiraError as error:
                    # The same issue cannot take the new text: it is closed,
                    # and the task gets a new issue.
                    move_issue(jira, action["key"], jira.statuses["done"])
                    add_comment(jira, action["key"], f"{action['marker']}: the text of the task changed in the plan "
                                                     f"and this issue could not take it ({error}); it is closed, "
                                                     "and the task goes on in a new issue.")
                    key = open_issue(jira, ticket_summary(action["lines"], action["marker"], action["marker"]),
                                     JIRA_TASK_TYPE, action["lines"], phase_keys.get(task["phase"]))
                    put_in_status(jira, key, task, action["marker"])
                    done.append((dict(action, do="replace-task", old_key=action["key"]), key))
                    remember(done)
                    continue
                put_in_status(jira, action["key"], task, action["marker"])
                add_comment(jira, action["key"], f"{action['marker']}: the text of the task changed in the plan; "
                                                 "it is done again by the new text.")
                done.append((action, action["key"]))
            elif kind == "relink-task":
                parent = phase_keys.get(action["phase"])
                if parent:
                    jira_request(jira, "PUT", issue_path(action["key"]), {"fields": {"parent": {"key": parent}}})
                add_comment(jira, action["key"], f"{action['marker']}: moved to phase {action['phase']}.")
                done.append((action, action["key"]))
            elif kind in ("close-task", "close-phase"):
                move_issue(jira, action["key"], jira.statuses["done"])
                what = action.get("marker") or action["phase"]
                add_comment(jira, action["key"], f"{what}: gone from the plan; the issue is closed, not deleted.")
                done.append((action, action["key"]))
            elif kind == "reopen-phase":
                move_issue(jira, action["key"], phase_target(jira, data, action["phase"]))
                add_comment(jira, action["key"], f"{action['phase']}: the phase changed after its check; "
                                                 "it is checked again.")
                done.append((action, action["key"]))
            remember(done)
        except (JiraError, KeyError, TypeError) as error:
            what = action.get("marker") or action.get("phase")
            failed.append(f"{action['do']} {what}: {error}")
    return done, failed


# What Jira did that the status file does not hold yet: written next to
# the clone, in its git folder, after every action, and taken into the
# file by the next `jira` when the push of this one failed. So no issue is
# opened twice.
JIRA_PENDING_NAME = "orchestrator-jira-done.json"


def jira_pending_path(repo):
    found = script.git(repo, "rev-parse", "--absolute-git-dir", check=False).stdout.strip()
    return (Path(found) if found else Path(repo) / ".git") / JIRA_PENDING_NAME


def read_jira_pending(path):
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [(action, key) for action, key in entries] if isinstance(entries, list) else []


def write_jira_pending(path, done):
    path.write_text(json.dumps([[action, key] for action, key in done], ensure_ascii=False), encoding="utf-8")


def keep_tickets(data, done):
    """Write what Jira did into the status file: the keys of the new issues,
    the text and the phase each issue shows now, the closed ones."""
    moment = script.format_time(script.utc_now())
    tasks = {task["hash"]: task for task in data["tasks"]}
    stale = {task.get("hash"): task for task in data.get(script.STALE_KEY) or []}
    records = script.phase_records(data)
    for action, key in done:
        kind = action["do"]
        if kind in ("create-phase", "reopen-phase", "close-phase"):
            record = records.setdefault(action["phase"], {"hash": None, "checked": False, "key": None})
            record["key"] = key
            if kind == "reopen-phase":
                record["ticket_reopened"] = record.get("reopened")
            if kind == "close-phase":
                record["ticket_closed"] = moment
            continue
        if kind == "close-task":
            if action["task"] in stale:
                stale[action["task"]]["ticket_closed"] = moment
            continue
        task = tasks.get(action["task"])
        if task is None:
            continue
        task["key"] = key
        task["ticket_hash"] = task["hash"]
        task["ticket_phase"] = task["phase"] if task["phase"] != script.NO_PHASE else None


def command_jira(repo, arguments):
    """Show what Jira lacks to repeat the plan, and change nothing; with
    --apply, do it and keep the keys of the issues in the status file,
    through the server. Exit 1 when Jira cannot be used or an action
    failed; the actions that worked are kept."""
    jira = arguments.mirror
    if jira is None:
        raise script.StatusError(script.EXIT_USAGE, f"jira needs {script.JIRA_SWITCH}={script.SWITCH_ON}")
    tasks_file = repo / script.in_tasks_folder(repo, script.TASKS_FILE)
    if arguments.commit:
        script.check_server(repo)
        script.bring_to_server(repo, script.git(repo, "symbolic-ref", "--short", "HEAD").stdout.strip())
    cards = script.read_cards(tasks_file)
    data = script.load(repo)
    pending_path = jira_pending_path(repo)
    pending = read_jira_pending(pending_path)
    keep_tickets(data, pending)
    actions = jira_plan(data, cards, tasks_file.parent)
    if not actions and not (pending and arguments.commit):
        print("Jira repeats the plan: nothing to do")
        return
    problems = check_jira_access(jira, any(action["do"].startswith("create") for action in actions))
    print(f"Jira, project {jira.project or '-'}: " + ("access ok" if not problems else "cannot be used"))
    for line in plan_lines(jira, data, actions):
        print(line)
    if problems:
        for line in problems:
            print(f"problem: {line}")
        raise script.StatusError(script.EXIT_FAILED, "Jira cannot be used: " + "; ".join(problems))
    if not arguments.commit:
        print("to do it: status.py jira --apply")
        return
    done, failed = carry_out(jira, data, actions,
                             lambda so_far: write_jira_pending(pending_path, pending + so_far))
    done = pending + done

    def apply(fresh):
        keep_tickets(fresh, done)
        if not done:
            return None
        keys = ", ".join(dict.fromkeys(key for _, key in done if key))
        return "Status - Jira issues of the plan", f"Jira repeats the plan: {keys}."

    script.change(repo, apply, script.problems_path(arguments, repo))
    pending_path.unlink(missing_ok=True)
    print(f"done in Jira: {len(done)} of {len(actions)}")
    for line in failed:
        print(f"failed: {line}", file=sys.stderr)
    if failed:
        raise script.StatusError(script.EXIT_FAILED, f"{len(failed)} actions in Jira failed; the others are kept")
