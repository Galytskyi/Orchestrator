"""Tests of the Jira mirror, tools/jira.py: the settings of TASKS_USE_JIRA,
every move of a task repeated in Jira, and the issues that the command
`jira` opens, changes and closes. Jira is always a fake one on this machine
(FakeJira), never a real one.

The tests build on the server in memory and the clones of the tests of the
status script (test_status.py). Run from the repository root, without the
bytecode cache:

    PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tools/tests -p test_jira.py -v
"""

import base64
import http.server
import json
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_status as base  # noqa: E402
from test_status import (  # noqa: E402
    BRANCH, EXIT_FAILED, EXIT_OK, EXIT_USAGE, PHASE_INDEX, PHASE_TASKS_MD, START_TASKS, TASKS_MD, configure, git,
    load_status_module, task,
)


class JiraSettingsTest(base.ServerTest):
    """TASKS_USE_JIRA: off, or no variable, or on with its settings."""

    def test_with_the_switch_off_the_mirror_is_not_loaded(self):
        for value in (None, "off", " Off "):
            with self.subTest(value=value), mock.patch.dict(sys.modules):
                sys.modules.pop(base.STATUS.JIRA_MODULE, None)
                self.switches = {} if value is None else {"TASKS_USE_JIRA": value}
                self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
                self.assert_code(EXIT_OK, self.developer1, "release", "O.2", "--owner", "developer-1")
                self.assertNotIn(base.STATUS.JIRA_MODULE, sys.modules)
        _, errors = self.assert_code(EXIT_USAGE, self.developer1, "jira")
        self.assertIn("jira needs TASKS_USE_JIRA=on", errors)

    def test_jira_on_without_its_settings_stops_the_script_before_any_change(self):
        one_line = self.root / "one-line.txt"
        one_line.write_text("owner@example.invalid\n", encoding="utf-8")
        account = self.root / "account.txt"
        account.write_text("owner@example.invalid\nsecret-token\n", encoding="utf-8")
        cases = {
            "unknown value": ({"TASKS_USE_JIRA": "yes"}, "allowed only on or off"),
            "no address": ({"TASKS_USE_JIRA": "on", "TASKS_JIRA_AUTH_FILE": str(account)}, "needs TASKS_JIRA_URL"),
            "plain http to a host": (
                {"TASKS_USE_JIRA": "on", "TASKS_JIRA_URL": "http://jira.example.invalid", "TASKS_JIRA_AUTH_FILE": str(account)},
                "needs an https address",
            ),
            "no account file": ({"TASKS_USE_JIRA": "on", "TASKS_JIRA_URL": "https://jira.example.invalid"}, "needs TASKS_JIRA_AUTH_FILE"),
            "missing account file": (
                {"TASKS_USE_JIRA": "on", "TASKS_JIRA_URL": "https://jira.example.invalid", "TASKS_JIRA_AUTH_FILE": str(self.root / "none")},
                "cannot read",
            ),
            "account file of one line": (
                {"TASKS_USE_JIRA": "on", "TASKS_JIRA_URL": "https://jira.example.invalid", "TASKS_JIRA_AUTH_FILE": str(one_line)},
                "needs two lines",
            ),
            "three statuses": (
                {
                    "TASKS_USE_JIRA": "on",
                    "TASKS_JIRA_URL": "https://jira.example.invalid",
                    "TASKS_JIRA_AUTH_FILE": str(account),
                    "TASKS_JIRA_STATUSES": "To Do,In Progress,Done",
                },
                "needs five names",
            ),
        }
        for name, (switches, message) in cases.items():
            with self.subTest(case=name):
                self.switches = switches
                commits = self.server_commits()
                _, errors = self.assert_code(EXIT_USAGE, self.developer1, "claim", "O.2", "--owner", "developer-1")
                self.assertIn(message, errors)
                self.assertNotIn("secret-token", errors)
                self.assertEqual(commits, self.server_commits())


class FakeJira:
    """A local server that answers like the REST API of Jira Cloud, enough
    for the mirror: the status of an issue and its transitions, the list of
    fields, an update of the flag or of the description, a comment, the
    owner of the account and the assignee of an issue. Every issue starts in the
    first status and may move to any other; by default there is no status
    "Blocked", so a block falls back to the flag. It writes down each request, so that a test sees what the
    script sent; with `failing` it answers every request with an error."""

    FLAG_FIELD_ID = "customfield_10021"
    ACCOUNT_ID = "account-of-the-token"

    def __init__(self, statuses=("To Do", "In Progress", "Test", "Done"), flag_field=True, failing=False,
                 projects=("EVC",), rights=True):
        self.statuses = list(statuses)
        self.projects = list(projects)
        self.rights = rights
        self.created = {}
        self.parents = {}
        self.flag_field = flag_field
        self.failing = failing
        self.issues = {}
        self.flags = {}
        self.comments = {}
        self.descriptions = {}
        self.assignees = {}
        self.requests = []
        self.authorizations = set()
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                fake.handle(self, "GET")

            def do_POST(self):
                fake.handle(self, "POST")

            def do_PUT(self):
                fake.handle(self, "PUT")

            def log_message(self, *arguments):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def status_of(self, key):
        return self.issues.get(key, self.statuses[0])

    def description_paragraphs(self, key):
        """The description of an issue as the script wrote it: a list of
        paragraphs, each the list of its lines."""
        return [
            [node["text"] for node in paragraph["content"] if node["type"] == "text"]
            for paragraph in self.descriptions[key]["content"]
        ]

    def description_writes(self, key):
        return [body for method, path, body in self.requests
                if method == "PUT" and path.endswith(f"/issue/{key}") and "description" in body["fields"]]

    def moves(self):
        """The transitions the script asked for, as (key, transition id)."""
        return [(path.split("/")[5], body["transition"]["id"]) for method, path, body in self.requests
                if method == "POST" and path.endswith("/transitions")]

    def handle(self, request, method):
        length = int(request.headers.get("Content-Length") or 0)
        body = json.loads(request.rfile.read(length)) if length else None
        self.requests.append((method, request.path, body))
        self.authorizations.add(request.headers.get("Authorization"))
        if self.failing:
            return self.answer(request, 503, {"errorMessages": ["Jira is down"]})
        parts = request.path.split("?")[0].strip("/").split("/")
        if parts == ["rest", "api", "3", "field"]:
            fields = [{"id": "summary", "name": "Summary"}]
            if self.flag_field:
                fields.append({"id": self.FLAG_FIELD_ID, "name": "Flagged"})
            return self.answer(request, 200, fields)
        if parts == ["rest", "api", "3", "myself"]:
            return self.answer(request, 200, {"accountId": self.ACCOUNT_ID})
        if parts[:4] == ["rest", "api", "3", "project"]:
            if parts[4] in self.projects:
                return self.answer(request, 200, {"key": parts[4]})
            return self.answer(request, 404, {"errorMessages": ["No project could be found"]})
        if parts == ["rest", "api", "3", "mypermissions"]:
            names = request.path.partition("permissions=")[2].split(",")
            return self.answer(request, 200, {"permissions": {name: {"havePermission": self.rights} for name in names}})
        if method == "POST" and parts == ["rest", "api", "3", "issue"]:
            fields = body["fields"]
            key = f"{fields['project']['key']}-{100 + len(self.created)}"
            self.created[key] = fields
            if "description" in fields:
                self.descriptions[key] = fields["description"]
            if "parent" in fields:
                self.parents[key] = fields["parent"]["key"]
            return self.answer(request, 201, {"key": key})
        key = parts[4]
        tail = parts[5:]
        if method == "GET" and not tail:
            fields = {
                "status": {"name": self.status_of(key)},
                self.FLAG_FIELD_ID: self.flags.get(key),
                "description": self.descriptions.get(key),
            }
            if key in self.assignees:
                fields["assignee"] = {"accountId": self.assignees[key]}
            else:
                fields["assignee"] = None
            return self.answer(request, 200, {"key": key, "fields": fields})
        if method == "GET" and tail == ["transitions"]:
            transitions = [
                {"id": str(11 + number), "name": f"Move to {name}", "to": {"name": name}}
                for number, name in enumerate(self.statuses)
                if name != self.status_of(key)
            ]
            return self.answer(request, 200, {"transitions": transitions})
        if method == "POST" and tail == ["transitions"]:
            self.issues[key] = self.statuses[int(body["transition"]["id"]) - 11]
            return self.answer(request, 204, None)
        if method == "PUT" and tail == ["assignee"]:
            self.assignees[key] = body["accountId"]
            return self.answer(request, 204, None)
        if method == "PUT" and not tail and "parent" in body["fields"]:
            self.parents[key] = body["fields"]["parent"]["key"]
            return self.answer(request, 204, None)
        if method == "PUT" and not tail and "description" in body["fields"]:
            self.descriptions[key] = body["fields"]["description"]
            return self.answer(request, 204, None)
        if method == "PUT" and not tail:
            self.flags[key] = body["fields"][self.FLAG_FIELD_ID]
            return self.answer(request, 204, None)
        if method == "POST" and tail == ["comment"]:
            text = body["body"]["content"][0]["content"][0]["text"]
            self.comments.setdefault(key, []).append(text)
            return self.answer(request, 201, {"id": "1"})
        return self.answer(request, 404, {"errorMessages": ["not found"]})

    @staticmethod
    def answer(request, code, payload):
        data = b"" if payload is None else json.dumps(payload).encode("utf-8")
        request.send_response(code)
        request.send_header("Content-Type", "application/json")
        request.send_header("Content-Length", str(len(data)))
        request.end_headers()
        request.wfile.write(data)


# The sections of a card that make the description of its Jira issue, in
# Russian as in the planning documents: why, done when with a list after
# it, and the expected time. The section "what to do" between them is not
# one of them.
CARD_SECTIONS = (
    "**\u0417\u0430\u0447\u0435\u043c.** The run needs one place\nfor the statuses.\n\n"
    "**\u0427\u0442\u043e \u0441\u0434\u0435\u043b\u0430\u0442\u044c.** Not in the description.\n\n"
    "**\u0413\u043e\u0442\u043e\u0432\u043e, \u043a\u043e\u0433\u0434\u0430:** `status.py ready` prints O.3.\n\n"
    "- and the tests pass.\n\n"
    "**\u041e\u0436\u0438\u0434\u0430\u0435\u043c\u043e\u0435 \u0432\u0440\u0435\u043c\u044f:** 30 \u043c\u0438\u043d.\n\n"
)


class JiraMirrorTest(base.ServerTest):
    """TASKS_USE_JIRA=on: every pushed move of a task is repeated in Jira, here a
    fake one on this machine; Jira never decides and never stops the run."""

    EMAIL = "owner@example.invalid"
    TOKEN = "secret-token-123"  # evc: not a secret

    def start_jira(self, **options):
        self.jira = FakeJira(**options)
        self.addCleanup(self.jira.stop)
        account = self.root / "jira-account.txt"
        account.write_text(f"{self.EMAIL}\n{self.TOKEN}\n", encoding="utf-8")
        self.switches = {"TASKS_USE_JIRA": "on", "TASKS_JIRA_URL": self.jira.url, "TASKS_JIRA_AUTH_FILE": str(account)}

    def write_log(self, text):
        path = self.root / "tester.log"
        path.write_text(text, encoding="utf-8")
        return str(path)

    def assert_no_token(self, *texts):
        for text in texts:
            self.assertNotIn(self.TOKEN, text)

    def test_claim_test_and_done_move_the_issue(self):
        self.start_jira()
        outputs = []
        outputs += self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.assertEqual("In Progress", self.jira.status_of("EVC-O2"))
        outputs += self.assert_code(EXIT_OK, self.developer1, "test", "O.2", "--owner", "developer-1")
        self.assertEqual("Test", self.jira.status_of("EVC-O2"))
        log = self.write_log("Verdict: done\n")
        outputs += self.assert_code(EXIT_OK, self.developer2, "done", "O.2", "--tester-log", log)
        self.assertEqual("Done", self.jira.status_of("EVC-O2"))
        credentials = base64.b64encode(f"{self.EMAIL}:{self.TOKEN}".encode()).decode()
        self.assertEqual({f"Basic {credentials}"}, self.jira.authorizations)
        self.assertEqual("", "".join(outputs[1::2]))
        self.assert_no_token(*outputs)

    def test_claim_assigns_the_issue_to_the_owner_of_the_account(self):
        self.start_jira()
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.assertEqual({"EVC-O2": FakeJira.ACCOUNT_ID}, self.jira.assignees)
        self.assert_code(EXIT_OK, self.developer1, "test", "O.2", "--owner", "developer-1")
        assignments = [path for method, path, _ in self.jira.requests if path.endswith("/assignee")]
        self.assertEqual(1, len(assignments))

    def test_an_issue_assigned_already_is_not_assigned_again(self):
        self.start_jira()
        self.jira.assignees["EVC-O2"] = FakeJira.ACCOUNT_ID
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.assertEqual([], [path for method, path, _ in self.jira.requests if path.endswith("/assignee")])

    def test_an_issue_already_in_the_status_is_not_moved(self):
        self.start_jira()
        self.jira.issues["EVC-O2"] = "In Progress"
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.assertEqual([], self.jira.moves())

    def test_reject_keeps_the_work_in_progress_and_reset_returns_to_do(self):
        self.start_jira()
        handed_in = task("O.9", "test", deps=["O.1"], owner="developer-1")
        handed_in["started"] = "2026-12-22T00:00:00Z"
        self.put_on_server(START_TASKS[:3] + [handed_in])
        self.jira.issues.update({"EVC-O1": "Done", "EVC-O9": "Test"})
        self.assert_code(EXIT_OK, self.developer1, "reject", "O.9", "--reason", "a test fails")
        self.assertEqual("In Progress", self.jira.status_of("EVC-O9"))
        self.assert_code(EXIT_OK, self.developer1, "reset", "--phase", "orchestrator", "--force")
        self.assertEqual(("To Do", "To Do"), (self.jira.status_of("EVC-O9"), self.jira.status_of("EVC-O1")))

    def test_block_moves_the_issue_to_blocked_and_reset_brings_it_back(self):
        self.start_jira(statuses=("To Do", "In Progress", "Test", "Done", "Blocked"))
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.assert_code(EXIT_OK, self.developer1, "block", "O.2", "--reason", "needs a decision")
        self.assertEqual("Blocked", self.jira.status_of("EVC-O2"))
        self.assertEqual("O.2: Blocked in the run: needs a decision", self.jira.comments["EVC-O2"][-1])
        self.assertEqual({}, self.jira.flags)
        self.assert_code(EXIT_OK, self.developer1, "reset", "--phase", "orchestrator", "--force")
        self.assertEqual("To Do", self.jira.status_of("EVC-O2"))
        self.assertEqual({}, self.jira.flags)

    def test_block_without_a_blocked_status_flags_the_issue_and_reset_clears_it(self):
        self.start_jira()
        self.assert_code(EXIT_OK, self.developer1, "block", "O.3", "--reason", "needs a decision")
        self.assertEqual([{"value": "Impediment"}], self.jira.flags["EVC-O3"])
        self.assertEqual(["O.3: Blocked in the run: needs a decision"], self.jira.comments["EVC-O3"])
        self.assertEqual("To Do", self.jira.status_of("EVC-O3"))
        self.assert_code(EXIT_OK, self.developer1, "reset", "--phase", "orchestrator", "--force")
        self.assertIsNone(self.jira.flags["EVC-O3"])

    def test_without_the_flag_field_a_block_only_adds_the_comment(self):
        self.start_jira(flag_field=False)
        self.assert_code(EXIT_OK, self.developer1, "block", "O.3", "--reason", "needs a decision")
        self.assertEqual({}, self.jira.flags)
        self.assertEqual(["O.3: Blocked in the run: needs a decision"], self.jira.comments["EVC-O3"])

    def test_names_of_the_statuses_come_from_the_settings(self):
        self.start_jira(statuses=("Backlog", "Doing", "Checking", "Closed", "Stuck"))
        self.switches["TASKS_JIRA_STATUSES"] = "Backlog, Doing, Checking, Closed, Stuck"
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.assertEqual("Doing", self.jira.status_of("EVC-O2"))

    def test_a_task_without_a_key_is_left_alone(self):
        self.start_jira()
        keyless = task("O.2", deps=["O.1"])
        keyless["key"] = None
        self.put_on_server([START_TASKS[0], keyless])
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.assertEqual([], self.jira.requests)

    def put_cards_on_server(self, text):
        """Replace tasks.md on the server, as if the plan had changed."""
        helper = self.clone("cards-%d" % self.server_commits())
        (helper / "docs" / "tasks" / "tasks.md").write_text(text, encoding="utf-8")
        git(helper, "commit", "--quiet", "-am", "Cards")
        git(helper, "push", "--quiet", "origin", BRANCH)

    def test_the_first_claim_gives_an_empty_issue_the_description_of_its_card(self):
        self.start_jira()
        self.put_cards_on_server(TASKS_MD.replace("**Next paragraph.**", CARD_SECTIONS + "**Next paragraph.**"))
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
        paragraphs = self.jira.description_paragraphs("EVC-O2")
        self.assertEqual(["### Task O.2. Status file: \u0444\u0430\u0439\u043b"], paragraphs[0])
        self.assertIn(["**\u0417\u0430\u0447\u0435\u043c.** The run needs one place", "for the statuses."], paragraphs)
        self.assertIn(["**\u0427\u0442\u043e \u0441\u0434\u0435\u043b\u0430\u0442\u044c.** Not in the description."],
                      paragraphs, "the whole text of the task, every section")
        self.assertEqual({"type": "doc", "version": 1}, {k: v for k, v in self.jira.descriptions["EVC-O2"].items()
                                                         if k != "content"})
        # A second claim is no first claim: the description is not looked at again.
        self.assert_code(
            EXIT_OK, self.developer1, "release", "O.2", "--owner", "developer-1", "--failed", "--reason", "x"
        )
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.assertEqual(1, len(self.jira.description_writes("EVC-O2")))

    def test_a_description_written_in_jira_stays(self):
        self.start_jira()
        self.put_cards_on_server(TASKS_MD.replace("**Next paragraph.**", CARD_SECTIONS + "**Next paragraph.**"))
        written = {"type": "doc", "version": 1,
                   "content": [{"type": "paragraph", "content": [{"type": "text", "text": "By a person"}]}]}
        self.jira.descriptions["EVC-O2"] = written
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.assertEqual(written, self.jira.descriptions["EVC-O2"])
        self.assertEqual([], self.jira.description_writes("EVC-O2"))

    def test_a_card_without_the_sections_gets_its_whole_text_as_well(self):
        self.start_jira()
        self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.assertEqual(["### Task O.2. Status file: \u0444\u0430\u0439\u043b"],
                         self.jira.description_paragraphs("EVC-O2")[0])
        self.assertEqual("In Progress", self.jira.status_of("EVC-O2"))

    def test_each_move_adds_a_short_comment(self):
        self.start_jira()
        workspace = self.root / "slot-1"
        git(self.root, "init", "--quiet", str(workspace))
        configure(workspace)
        self.assert_code(
            EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1", "--workspace", str(workspace)
        )
        own = []
        for subject in ("EVC-O2: Phase Orchestrator - Task 2: Status file", "EVC-O3: another task"):
            (workspace / "file.txt").write_text(subject, encoding="utf-8")
            git(workspace, "add", ".")
            git(workspace, "commit", "--quiet", "-m", subject, "-m", "Commit 1: Tools - a change")
            if subject.startswith("EVC-O2:"):
                own.append(git(workspace, "log", "-1", "--format=%h").strip())
        self.assert_code(EXIT_OK, self.developer1, "test", "O.2", "--owner", "developer-1")
        self.assert_code(EXIT_OK, self.developer2, "reject", "O.2", "--reason", "a test fails")
        self.assert_code(
            EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1", "--workspace", str(workspace)
        )
        self.assert_code(EXIT_OK, self.developer1, "test", "O.2", "--owner", "developer-1")
        log = self.write_log("Verdict: done\n")
        self.assert_code(EXIT_OK, self.developer2, "done", "O.2", "--tester-log", log)
        comments = self.jira.comments["EVC-O2"]
        self.assertEqual(
            [
                "O.2: Taken into work by developer-1, attempt 1.",
                "O.2: Handed in for the test by developer-1.",
                "O.2: Not accepted after the test: a test fails. Failed attempts: 1.",
                "O.2: Taken into work by developer-1, attempt 2.",
                "O.2: Handed in for the test by developer-1.",
            ],
            comments[:-1],
        )
        self.assertRegex(comments[-1], r"^O\.2: Done: accepted by the tester\. It took \d+ min from the first claim\. "
                                       r"Attempts: 2\. Commits: (\w+)\.$")
        self.assertEqual(own, comments[-1].rpartition("Commits: ")[2].rstrip(".").split(", "))

    def test_the_comment_of_each_move_says_what_happened(self):
        mirror = load_status_module().jira_mirror()
        started = {"owner": "developer-1", "started": "2026-12-28T10:00:00Z", "attempts": 0, "reason": None}
        # (case, the task now, the status before, whether the move counted a failed attempt, the comment)
        cases = [
            ("taken", dict(started, status="in_progress"), "todo", False, "Taken into work by developer-1, attempt 1."),
            ("handed in", dict(started, status="test"), "in_progress", False, "Handed in for the test by developer-1."),
            ("not accepted", dict(started, status="todo", attempts=1, reason="a test fails"), "test", True,
             "Not accepted after the test: a test fails. Failed attempts: 1."),
            ("released with no failed attempt", dict(started, status="todo", reason="conflict in shared documents"),
             "in_progress", False, "Back to the queue with no failed attempt: conflict in shared documents."),
            ("released after a failure", dict(started, status="todo", attempts=1, reason="not finished"),
             "in_progress", True, "Back to the queue: not finished. Failed attempts: 1."),
            ("back to the start", dict(started, status="todo", started=None, reason="the phase changed"), "done", False,
             "Back to the start: the phase changed."),
            ("reset", dict(started, status="todo", started=None), "in_progress", False, None),
        ]
        for name, item, before, failed, comment in cases:
            with self.subTest(case=name):
                self.assertEqual(comment, mirror.move_comment(item, before, failed))

    def test_a_failing_jira_keeps_the_change_and_writes_a_minor_finding(self):
        self.start_jira(failing=True)
        output, errors = self.assert_code(EXIT_OK, self.developer1, "claim", "O.2", "--owner", "developer-1")
        self.assertEqual("in_progress", self.server_tasks()["O.2"]["status"])
        self.assertIn("warning: O.2 (EVC-O2): Jira issue not updated", errors)
        self.assertIn("HTTP 503: Jira is down", errors)
        problems = self.problems.read_text(encoding="utf-8")
        self.assertLess(problems.index("## Later"), problems.index("O.2 (EVC-O2) - Jira issue not updated"))
        self.assert_no_token(output, errors, problems)


class JiraTicketsTest(base.PhaseReopenTest):
    """The command `jira`: the orchestrator opens the issues that Jira
    lacks, here in a fake Jira on this machine, after it showed the plan;
    later changes of the plan change or close them, never delete them."""

    EMAIL = "owner@example.invalid"
    TOKEN = "secret-token-123"  # evc: not a secret
    # The test of the class it builds on runs there, not here.
    test_a_phase_changed_after_its_check_is_checked_again = None

    def start_jira(self, project="EVC", **options):
        self.jira = FakeJira(**options)
        self.addCleanup(self.jira.stop)
        account = self.root / "jira-account.txt"
        account.write_text(f"{self.EMAIL}\n{self.TOKEN}\n", encoding="utf-8")
        self.switches = {"TASKS_USE_JIRA": "on", "TASKS_JIRA_URL": self.jira.url, "TASKS_JIRA_AUTH_FILE": str(account)}
        if project:
            self.switches["TASKS_JIRA_KEY"] = project

    def change_tasks(self, text, index):
        git(self.developer1, "pull", "--quiet")
        (self.developer1 / "docs" / "tasks" / "tasks.md").write_text(text, encoding="utf-8")
        git(self.developer1, "commit", "--quiet", "-am", "Change the tasks")
        git(self.developer1, "push", "--quiet", "origin", BRANCH)
        self.index_file.write_text(json.dumps(index), encoding="utf-8")
        self.index()
        self.assert_code(EXIT_OK, self.developer1, "init", "--all", "--commit")

    def test_jira_shows_the_plan_then_opens_the_issues_and_follows_the_changes(self):
        self.index()
        self.assert_code(EXIT_OK, self.developer1, "init", "--phase", "1", "none", "--commit")
        self.accept("1.1")
        self.start_jira()
        commits = self.server_commits()
        output, _ = self.assert_code(EXIT_OK, self.developer1, "jira")
        self.assertIn("access ok", output)
        self.assertIn("open: 1 issues of phases, 3 issues of tasks", output)
        self.assertIn("open task 1.1: 1.1 Add -> Done", output)
        self.assertEqual({}, self.jira.created)
        self.assertEqual(commits, self.server_commits())

        output, _ = self.assert_code(EXIT_OK, self.developer1, "jira", "--apply")
        self.assertIn("done in Jira: 4 of 4", output)
        data = self.server_file()
        tasks = self.server_tasks()
        phase_key = data["phases"]["1"]["key"]
        self.assertEqual("Epic", self.jira.created[phase_key]["issuetype"]["name"])
        self.assertEqual("In Progress", self.jira.status_of(phase_key))
        self.assertEqual(("Done", "To Do"), (self.jira.status_of(tasks["1.1"]["key"]), self.jira.status_of(tasks["K1"]["key"])))
        self.assertEqual({tasks["1.1"]["key"]: phase_key, tasks["K1"]["key"]: phase_key}, self.jira.parents)
        self.assertEqual("1.1 Add", self.jira.created[tasks["1.1"]["key"]]["summary"])
        self.assertEqual("Notes write the notes down.", self.jira.created[tasks["Notes"]["key"]]["summary"])
        output, _ = self.assert_code(EXIT_OK, self.developer1, "key", "1.1")
        self.assertEqual(tasks["1.1"]["key"], output.strip())
        output, _ = self.assert_code(EXIT_OK, self.developer1, "key", "--phase", "1")
        self.assertEqual(phase_key, output.strip(), "the merge of a phase takes the key of its issue")
        output, _ = self.assert_code(EXIT_OK, self.developer1, "key", "--phase", "9")
        self.assertEqual("", output.strip())
        self.assertEqual("Jira repeats the plan: nothing to do", self.assert_code(EXIT_OK, self.developer1, "jira")[0].strip())

        changed = PHASE_TASKS_MD.replace("the sum is right", "the sum is always right")
        self.change_tasks(changed, PHASE_INDEX)
        key = tasks["1.1"]["key"]
        self.assertEqual(key, self.server_tasks()["1.1"]["key"])
        output, _ = self.assert_code(EXIT_OK, self.developer1, "jira")
        self.assertIn(f"update {key} of task 1.1: its text changed, back to To Do", output)
        self.assert_code(EXIT_OK, self.developer1, "jira", "--apply")
        self.assertEqual("To Do", self.jira.status_of(key))
        self.assertIn("always right", json.dumps(self.jira.descriptions[key]))
        self.assertTrue(self.jira.comments[key][-1].startswith("1.1: the text of the task changed"))

        notes = tasks["Notes"]["key"]
        removed = changed.split("\nNotes:")[0] + "\n"
        self.change_tasks(removed, {"tasks": PHASE_INDEX["tasks"][:2]})
        output, _ = self.assert_code(EXIT_OK, self.developer1, "jira")
        self.assertIn(f"close {notes} of task Notes: gone from the plan", output)
        self.assert_code(EXIT_OK, self.developer1, "jira", "--apply")
        self.assertEqual("Done", self.jira.status_of(notes))
        self.assertTrue(self.jira.comments[notes][-1].startswith("Notes: gone from the plan"))
        self.assertEqual([], [path for method, path, _ in self.jira.requests if method == "DELETE"])
        self.assertEqual("Jira repeats the plan: nothing to do", self.assert_code(EXIT_OK, self.developer1, "jira")[0].strip())

    def test_an_issue_that_cannot_take_the_new_text_is_closed_and_a_new_one_opened(self):
        mirror = load_status_module().jira_mirror()
        calls = []

        def refuse(jira, method, path, body=None):
            raise mirror.JiraError("the issue cannot be edited")

        self.enterContext(mock.patch.multiple(
            mirror,
            jira_request=refuse,
            move_issue=lambda jira, key, target: calls.append(("move", key, target)),
            add_comment=lambda jira, key, text: calls.append(("comment", key)),
            open_issue=lambda jira, summary, kind, lines, parent=None: calls.append(("open", parent)) or "EVC-200",
            put_in_status=lambda jira, key, task, marker: calls.append(("status", key)),
        ))
        jira = type("Jira", (), {"statuses": {"done": "Done"}})()
        task = {"id": "A", "hash": "new", "key": "EVC-7", "ticket_hash": "old", "phase": "1"}
        data = {"tasks": [task], "stale": [], "phases": {"1": {"key": "EVC-1"}}}
        action = {"do": "update-task", "task": "new", "marker": "A", "key": "EVC-7", "lines": ["A. Text"]}
        remembered = []
        done, failed = mirror.carry_out(jira, data, [action], remembered.append)
        self.assertEqual([], failed)
        self.assertEqual([("move", "EVC-7", "Done"), ("comment", "EVC-7"), ("open", "EVC-1"), ("status", "EVC-200")],
                         calls)
        mirror.keep_tickets(data, done)
        self.assertEqual(("EVC-200", "new"), (task["key"], task["ticket_hash"]))
        self.assertTrue(remembered, "what Jira did is remembered after the action")

    def test_issues_opened_before_a_failed_push_are_not_opened_again(self):
        self.index()
        self.assert_code(EXIT_OK, self.developer1, "init", "--phase", "1", "none", "--commit")
        self.start_jira()
        tasks = self.server_tasks()
        pending = self.developer1 / ".git" / "orchestrator-jira-done.json"
        pending.write_text(json.dumps([[{"do": "create-task", "task": tasks["1.1"]["hash"], "marker": "1.1"}, "EVC-77"]]),
                           encoding="utf-8")
        output, _ = self.assert_code(EXIT_OK, self.developer1, "jira")
        self.assertNotIn("open task 1.1", output)
        self.assert_code(EXIT_OK, self.developer1, "jira", "--apply")
        self.assertEqual("EVC-77", self.server_tasks()["1.1"]["key"])
        self.assertNotIn("1.1 Add", [fields["summary"] for fields in self.jira.created.values()])
        self.assertFalse(pending.exists())

    def test_jira_without_a_project_or_rights_changes_nothing(self):
        self.index()
        self.assert_code(EXIT_OK, self.developer1, "init", "--phase", "1", "none", "--commit")
        self.start_jira(project=None)
        output, errors = self.assert_code(EXIT_FAILED, self.developer1, "jira", "--apply")
        self.assertIn("TASKS_JIRA_KEY names no project", output)
        self.start_jira(rights=False)
        output, _ = self.assert_code(EXIT_FAILED, self.developer1, "jira", "--apply")
        self.assertIn("the account lacks the rights CREATE_ISSUES", output)
        self.start_jira(project="NOPE")
        output, _ = self.assert_code(EXIT_FAILED, self.developer1, "jira")
        self.assertIn("project NOPE", output)
        self.assertEqual({}, self.jira.created)
        self.assertNotIn(self.TOKEN, output + errors)


if __name__ == "__main__":
    unittest.main()
