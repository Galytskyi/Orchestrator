"""Git in memory for the tests of the status script.

A test of the status script needs a server and the clones of the developers.
With real git each of them costs several git processes, and every command of
the script about ten more; a test took 12-16 seconds. Here the server and
the history of every clone live in memory, and only the working files of a
clone lie in a folder on disk, where the script reads and writes them as it
does in a real clone.

`MemoryGit.run` answers the git commands that the status script and the
tests give, with the same exit codes and output, as far as they look at
them. A folder that is not a server or a clone of this object goes to real
git, as a working folder of a task does. The line ends follow
core.autocrlf=true of git for Windows: the history keeps LF, the working
files get CRLF.

The tests that need git itself (two processes at once, a push refused in
the middle, the dates of the commits) keep real git.
"""

import datetime
import hashlib
import os
import subprocess
from pathlib import Path

REMOTE = "origin"


class Result:
    """The answer of a git command, as subprocess.run gives it."""

    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class GitFailure(Exception):
    def __init__(self, text, code=128):
        super().__init__(text)
        self.code = code


class Commit:
    def __init__(self, number, parent, files, subject, body, date):
        self.id = hashlib.sha1(str(number).encode()).hexdigest()
        self.parent = parent
        self.files = files
        self.subject = subject
        self.body = body
        self.date = date


class Server:
    def __init__(self, path):
        self.path = path
        self.branches = {}


class Clone:
    def __init__(self, path, server, url):
        self.path = path
        self.server = server
        self.url = url
        self.branch = None
        self.detached = None
        self.branches = {}
        self.remote = {}
        self.index = {}


def key_of(path):
    return os.path.normcase(os.path.abspath(str(path)))


def to_history(data):
    """The bytes of a working file as the history keeps them."""
    return data if b"\0" in data else data.replace(b"\r\n", b"\n")


def to_working(data):
    """The bytes of the history as a working file gets them."""
    return data if b"\0" in data else data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")


def utc_text(moment):
    return moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class MemoryGit:
    def __init__(self):
        self.repos = {}
        self.commits = {}
        self.count = 0

    # Building.

    def server(self, path):
        """A new empty server; its folder exists, as the script checks."""
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        server = Server(path)
        self.repos[key_of(path)] = server
        return path

    def seed(self, server_path, branch, folder, subject="Start"):
        """Put the files of `folder` on the server as the first commit of
        `branch`."""
        server = self.repos[key_of(server_path)]
        files = {name: to_history(data) for name, data in self.working_files(Path(folder)).items()}
        server.branches[branch] = self.new_commit(None, files, subject, "", None).id

    def clone(self, server_path, path):
        """A clone of the server on its default branch, with its files."""
        server = self.repos[key_of(server_path)]
        path = Path(path)
        (path / ".git").mkdir(parents=True, exist_ok=True)
        clone = Clone(path, server, str(Path(server_path).resolve()))
        self.repos[key_of(path)] = clone
        clone.remote = dict(server.branches)
        branch = next(iter(server.branches))
        clone.branch = branch
        clone.branches[branch] = server.branches[branch]
        self.write_tree(clone, None, self.commits[clone.branches[branch]].files)
        return path

    def knows(self, path):
        return key_of(path) in self.repos

    # Commits and references.

    def new_commit(self, parent, files, subject, body, date):
        self.count += 1
        if date is None:
            date = utc_text(datetime.datetime.now(datetime.timezone.utc))
        made = Commit(self.count, parent, files, subject, body, date)
        self.commits[made.id] = made
        return made

    def head(self, clone):
        return clone.branches.get(clone.branch) if clone.branch else clone.detached

    def set_head(self, clone, commit_id):
        if clone.branch:
            clone.branches[clone.branch] = commit_id
        else:
            clone.detached = commit_id

    def resolve(self, repo, name):
        if isinstance(repo, Server):
            if name in repo.branches:
                return repo.branches[name]
        else:
            if name == "HEAD":
                return self.head(repo)
            if name in repo.branches:
                return repo.branches[name]
            if name.startswith(REMOTE + "/") and name[len(REMOTE) + 1:] in repo.remote:
                return repo.remote[name[len(REMOTE) + 1:]]
        found = [one for one in self.commits if one.startswith(name)] if len(name) >= 4 else []
        if len(found) == 1:
            return found[0]
        raise GitFailure(f"fatal: bad revision '{name}'")

    def ancestors(self, commit_id):
        seen = []
        while commit_id:
            seen.append(commit_id)
            commit_id = self.commits[commit_id].parent
        return seen

    # Working files.

    @staticmethod
    def working_files(folder):
        files = {}
        for root, folders, names in os.walk(folder):
            folders[:] = [name for name in folders if name != ".git"]
            for name in names:
                path = Path(root) / name
                files[path.relative_to(folder).as_posix()] = path.read_bytes()
        return files

    @staticmethod
    def write_tree(clone, old_files, new_files):
        """Move the working files from the commit `old_files` to `new_files`:
        files of the old one that the new one lacks go, untracked files stay."""
        for name in old_files or {}:
            if name not in new_files:
                path = clone.path / name
                if path.exists():
                    path.unlink()
        for name, data in new_files.items():
            path = clone.path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(to_working(data))

    def changes(self, clone):
        """The lines of `git status --porcelain`."""
        tracked = self.commits[self.head(clone)].files
        working = {name: to_history(data) for name, data in self.working_files(clone.path).items()}
        lines = []
        for name in sorted(set(tracked) | set(working) | set(clone.index)):
            staged = name in clone.index and clone.index[name] != tracked.get(name)
            if name not in tracked and name not in clone.index:
                lines.append(f"?? {name}")
            elif staged or working.get(name) != tracked.get(name):
                lines.append(f"{'M' if staged else ' '}{'M' if working.get(name) != clone.index.get(name, tracked.get(name)) else ' '} {name}")
        return lines

    # Commands.

    def run(self, repo, arguments, environment=None):
        repo_object = self.repos.get(key_of(repo))
        if repo_object is None:
            result = subprocess.run(["git", "-C", str(repo), *arguments], capture_output=True, text=True,
                                    encoding="utf-8", errors="replace")
            return Result(result.returncode, result.stdout, result.stderr)
        try:
            return Result(0, self.command(repo_object, list(arguments), environment or {}) or "")
        except GitFailure as failure:
            return Result(failure.code, "", str(failure))

    def command(self, repo, arguments, environment):
        while arguments and arguments[0] == "-c":
            arguments = arguments[2:]
        name, rest = arguments[0], [one for one in arguments[1:] if one != "--quiet" and one != "-q"]
        handler = getattr(self, "git_" + name.replace("-", "_"), None)
        if handler is None:
            raise GitFailure(f"memory git: no command {arguments}", 1)
        return handler(repo, rest, environment)

    def git_remote(self, clone, rest, _environment):
        if rest[:1] == ["get-url"]:
            return clone.url + "\n"
        if rest[:1] == ["set-url"]:
            clone.url = rest[2]
            return ""
        raise GitFailure(f"memory git: remote {rest}", 1)

    def git_symbolic_ref(self, clone, rest, _environment):
        if not clone.branch:
            raise GitFailure("fatal: ref HEAD is not a symbolic ref")
        return clone.branch + "\n"

    def git_branch(self, clone, rest, _environment):
        if rest == ["--show-current"]:
            return (clone.branch or "") + "\n"
        raise GitFailure(f"memory git: branch {rest}", 1)

    def git_switch(self, clone, rest, _environment):
        if rest[:1] == ["-c"]:
            clone.branches[rest[1]] = self.head(clone)
            clone.branch = rest[1]
        elif rest == ["--detach"]:
            clone.detached = self.head(clone)
            clone.branch = None
        else:
            raise GitFailure(f"memory git: switch {rest}", 1)
        return ""

    def git_checkout(self, clone, rest, environment):
        return self.git_switch(clone, rest, environment)

    def git_fetch(self, clone, rest, _environment):
        if not Path(clone.url).is_dir() or key_of(clone.url) != key_of(clone.server.path):
            raise GitFailure(f"fatal: '{clone.url}' does not appear to be a git repository")
        clone.remote = dict(clone.server.branches)
        return ""

    def git_status(self, clone, rest, _environment):
        return "".join(line + "\n" for line in self.changes(clone))

    def git_rev_list(self, repo, rest, _environment):
        spec = [one for one in rest if one != "--count"][0]
        if ".." in spec:
            low, high = spec.split("..")
            excluded = set(self.ancestors(self.resolve(repo, low)))
            return f"{len([one for one in self.ancestors(self.resolve(repo, high)) if one not in excluded])}\n"
        return f"{len(self.ancestors(self.resolve(repo, spec)))}\n"

    def git_rev_parse(self, repo, rest, _environment):
        if rest == ["--absolute-git-dir"]:
            return str((repo.path / ".git").resolve()) + "\n"
        return self.resolve(repo, rest[0]) + "\n"

    def move_to(self, clone, target):
        old = self.commits[self.head(clone)].files
        self.set_head(clone, target)
        clone.index = {}
        self.write_tree(clone, old, self.commits[target].files)

    def git_merge(self, clone, rest, _environment):
        target = self.resolve(clone, [one for one in rest if one != "--ff-only"][0])
        head = self.head(clone)
        if target == head or target in self.ancestors(head):
            return "Already up to date.\n"
        if head not in self.ancestors(target):
            raise GitFailure("fatal: Not possible to fast-forward, aborting.")
        self.move_to(clone, target)
        return ""

    def git_pull(self, clone, rest, environment):
        self.git_fetch(clone, [], environment)
        return self.git_merge(clone, ["--ff-only", f"{REMOTE}/{clone.branch}"], environment)

    def git_reset(self, clone, rest, _environment):
        if rest[:1] != ["--hard"]:
            raise GitFailure(f"memory git: reset {rest}", 1)
        self.move_to(clone, self.resolve(clone, rest[1]))
        return ""

    def git_add(self, clone, rest, _environment):
        working = self.working_files(clone.path)
        tracked = self.commits[self.head(clone)].files
        names = [one for one in rest if one != "--"]
        if any(one in (".", "-A", "--all") for one in names):
            names = sorted(set(working) | set(tracked))
        for name in names:
            name = Path(name).as_posix()
            if name in working:
                clone.index[name] = to_history(working[name])
            elif name in tracked:
                clone.index[name] = None
            else:
                raise GitFailure(f"fatal: pathspec '{name}' did not match any files")
        return ""

    def git_commit(self, clone, rest, environment):
        messages = []
        every = False
        allow_empty = False
        position = 0
        while position < len(rest):
            one = rest[position]
            if one in ("-m", "-am"):
                every = every or one == "-am"
                messages.append(rest[position + 1])
                position += 2
                continue
            if one == "-a":
                every = True
            elif one == "--allow-empty":
                allow_empty = True
            else:
                raise GitFailure(f"memory git: commit {rest}", 1)
            position += 1
        head = self.head(clone)
        files = dict(self.commits[head].files)
        if every:
            working = self.working_files(clone.path)
            for name in list(files):
                clone.index[name] = to_history(working[name]) if name in working else None
        for name, data in clone.index.items():
            if data is None:
                files.pop(name, None)
            else:
                files[name] = data
        clone.index = {}
        if files == self.commits[head].files and not allow_empty:
            raise GitFailure("nothing to commit, working tree clean", 1)
        date = environment.get("GIT_AUTHOR_DATE")
        made = self.new_commit(head, files, messages[0] if messages else "", "\n\n".join(messages[1:]), date)
        self.set_head(clone, made.id)
        return ""

    def git_push(self, clone, rest, _environment):
        if key_of(clone.url) != key_of(clone.server.path):
            raise GitFailure(f"fatal: '{clone.url}' does not appear to be a git repository")
        spec = rest[1]
        source, _, target = spec.partition(":")
        target = (target or source).removeprefix("refs/heads/")
        commit_id = self.resolve(clone, source)
        now = clone.server.branches.get(target)
        if now is not None and now not in self.ancestors(commit_id):
            raise GitFailure(f"! [rejected] {target} (fetch first)", 1)
        clone.server.branches[target] = commit_id
        clone.remote[target] = commit_id
        return ""

    def git_show(self, repo, rest, _environment):
        if rest[:1] == ["--name-only"]:
            made = self.commits[self.resolve(repo, rest[-1])]
            before = self.commits[made.parent].files if made.parent else {}
            names = sorted(name for name in set(before) | set(made.files) if before.get(name) != made.files.get(name))
            return "\n" + "".join(name + "\n" for name in names)
        reference, _, name = rest[0].partition(":")
        files = self.commits[self.resolve(repo, reference)].files
        if name not in files:
            raise GitFailure(f"fatal: path '{name}' does not exist in '{reference}'")
        return files[name].decode("utf-8")

    def git_log(self, repo, rest, _environment):
        count = None
        form = "%H"
        references = []
        for one in rest:
            if one.startswith("-") and one[1:].isdigit():
                count = int(one[1:])
            elif one.startswith("--format="):
                form = one[len("--format="):]
            elif one.startswith("-"):
                raise GitFailure(f"memory git: log {rest}", 1)
            else:
                references.append(one)
        start = self.resolve(repo, references[0] if references else "HEAD")
        chosen = self.ancestors(start)[:count]
        return "".join(self.formatted(self.commits[one], form) + "\n" for one in chosen)

    @staticmethod
    def formatted(made, form):
        moment = datetime.datetime.strptime(made.date, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
        values = {
            "%H": made.id,
            "%h": made.id[:7],
            "%s": made.subject,
            "%b": made.body + "\n" if made.body else "",
            "%B": made.subject + ("\n\n" + made.body if made.body else "") + "\n",
            "%ai": moment.strftime("%Y-%m-%d %H:%M:%S +0000"),
            "%aI": moment.strftime("%Y-%m-%dT%H:%M:%S+00:00"),
            "%ct": str(int(moment.timestamp())),
        }
        text = form
        for key in sorted(values, key=len, reverse=True):
            text = text.replace(key, values[key])
        return text
