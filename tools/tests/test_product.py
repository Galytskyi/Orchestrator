"""Tests of tools/product.py: the settings of the product, `orchestrator.json`.

Each test makes a product of its own, a git repository in the temporary
folder of the system, with a planning folder next to it. Run from the root
of the repository of the orchestrator:

    PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tools/tests -p "test_product.py"
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import product  # noqa: E402

NO_PRODUCT = {name: value for name, value in os.environ.items() if name not in (product.PRODUCT_VARIABLE, product.TEMP_VARIABLE)}


def git(folder, *arguments):
    subprocess.run(["git", "-C", str(folder), *arguments], check=True, capture_output=True)


def remove_tree(path):
    def clear_and_retry(function, failed_path, _error):
        os.chmod(failed_path, stat.S_IWRITE)
        function(failed_path)

    shutil.rmtree(path, onerror=clear_and_retry)


class ProductTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="orchestrator-product-")).resolve()
        self.addCleanup(remove_tree, self.root)
        self.folder = self.root / "hello"
        self.plan = self.root / "hello-plan"
        for folder in (self.folder, self.plan):
            folder.mkdir()
            git(folder, "init", "--quiet")

    def write(self, settings):
        (self.folder / product.CONFIG_NAME).write_text(json.dumps(settings), encoding="utf-8")

    def load(self, start=None, environment=None):
        return product.load(start or self.folder, NO_PRODUCT if environment is None else environment)

    def test_without_settings_every_field_takes_its_default(self):
        settings = self.load()
        self.assertEqual(self.folder, settings.folder)
        self.assertEqual("hello", settings.name)
        self.assertIsNone(settings.plan)
        self.assertEqual("docs/results", settings.results)
        self.assertEqual((), settings.check_commands)
        self.assertEqual(("*.md",), settings.files_without_build)
        self.assertEqual(product.DEFAULT_BUILD_COMMANDS, settings.build_commands)
        self.assertEqual({}, settings.notes())
        with self.assertRaises(product.ProductError):
            settings.require_plan()

    def test_paths_start_from_the_main_folder_also_in_a_working_folder_of_a_task(self):
        self.write({"plan": "../hello-plan", "notes": {"tester": ".claude/orchestrator/tester.md"}})
        git(self.folder, "add", product.CONFIG_NAME)
        git(self.folder, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "--quiet", "-m", "settings")
        slot = self.root / "wt" / "1"
        git(self.folder, "worktree", "add", "--quiet", "-b", "task", str(slot))
        for settings in (self.load(), self.load(slot), product.load_folder(slot)):
            self.assertEqual(self.folder, settings.folder)
            self.assertEqual(self.plan, settings.plan)
            self.assertEqual({"tester": self.folder / ".claude" / "orchestrator" / "tester.md"}, settings.notes())

    def test_the_folder_of_the_product_may_be_named_by_a_variable(self):
        self.write({"plan": "../hello-plan"})
        settings = self.load(self.root, dict(NO_PRODUCT, **{product.PRODUCT_VARIABLE: str(self.folder)}))
        self.assertEqual(self.plan, settings.plan)

    def test_the_status_server_is_the_origin_of_the_plan_unless_named(self):
        self.write({"plan": "../hello-plan"})
        with self.assertRaises(product.ProductError):
            self.load().status_server()
        git(self.plan, "remote", "add", "origin", "E:/servers/hello.git")
        self.assertEqual("E:/servers/hello.git", self.load().status_server())
        self.write({"plan": "../hello-plan", "status_server": "../server.git"})
        self.assertEqual(str(self.root / "server.git"), self.load().status_server())

    def test_the_variable_of_the_temporary_folder_wins_over_the_field(self):
        self.write({"plan": "../hello-plan", "temp": "../temp"})
        self.assertEqual(self.root / "temp", self.load().temp(NO_PRODUCT))
        self.assertEqual(Path("E:/t"), self.load().temp(dict(NO_PRODUCT, **{product.TEMP_VARIABLE: "E:/t"})))

    def test_the_commands_and_the_patterns_of_the_product(self):
        self.write({
            "product": "Hello",
            "check_commands": ["python -m unittest discover -s tests"],
            "files_without_build": ["*.md", "frontend/*"],
            "build_commands": r"\bunittest\b",
            "results": "results",
        })
        settings = self.load()
        self.assertEqual("Hello", settings.name)
        self.assertEqual(("python -m unittest discover -s tests",), settings.check_commands)
        self.assertEqual(("*.md", "frontend/*"), settings.files_without_build)
        self.assertEqual(r"\bunittest\b", settings.build_commands)
        self.assertEqual("results", settings.results)

    def test_wrong_settings_are_named(self):
        (self.folder / product.CONFIG_NAME).write_text("{not json", encoding="utf-8")
        with self.assertRaises(product.ProductError):
            self.load()
        self.write({"check_commands": "python -m unittest"})
        with self.assertRaises(product.ProductError):
            self.load().check_commands
        self.write({"notes": {"writer": "a.md"}})
        with self.assertRaises(product.ProductError):
            self.load().notes()


if __name__ == "__main__":
    unittest.main()
