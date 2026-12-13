import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from coldcommit import cases as c


class Repo:
    """A throwaway repo that ignores your own git settings."""

    def __init__(self, folder):
        self.path = Path(folder)
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null",
                    "GIT_CONFIG_SYSTEM": "/dev/null",
                    **{f"GIT_{who}_{k}": v for who in ("AUTHOR", "COMMITTER")
                       for k, v in (("NAME", "t"), ("EMAIL", "t@example.com"))}}
        self.git("init", "-q", "-b", "main")

    def git(self, *args):
        return subprocess.run(["git", "-C", self.path, *args], env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, message, **files):
        for name, text in files.items():
            (self.path / f"{name}.py").write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def filler(self, count):
        return [self.commit(f"work {i}") for i in range(count)]


class CaseTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Repo(folder.name)
        self.repo.commit("start", app="def total(items):\n    return sum(items)\n")

    def found(self):
        return c.examine(self.repo.path, c.find_fixes(self.repo.path))

    def add_bug(self, message="add average"):
        return self.repo.commit(message, app="def total(items):\n    return sum(items)\n\n"
                                "def average(items):\n    return total(items) / 2\n")

    def fix_bug(self, message="fix average of long lists"):
        text = (self.repo.path / "app.py").read_text()
        return self.repo.commit(message, app=text.replace("/ 2", "/ len(items)"))

    def test_finds_the_commit_that_wrote_the_bug(self):
        bug = self.add_bug()
        self.repo.filler(3)
        fix = self.fix_bug()
        (found, culprit, lines), = self.found()
        self.assertEqual((found.sha, culprit, lines), (fix, bug, 1))

    def test_rejects_a_culprit_that_only_reworded_the_line(self):
        self.add_bug()
        self.repo.commit("rework average", app=(self.repo.path / "app.py").read_text()
                         .replace("total(items) / 2", "(total(items) / 2)  # mean"))
        self.fix_bug()
        self.assertEqual(self.found(), [])

    def test_rejects_tidying_and_the_first_commit(self):
        self.add_bug("refactor: move average here")
        self.fix_bug()
        self.repo.commit("fix total for empty lists",
                         app="def total(items):\n    return 0\n")
        self.assertEqual(self.found(), [])

    def test_rejects_bugs_spread_over_two_commits(self):
        self.repo.commit("add a", app="a = 1\n")
        self.repo.commit("add b", app="a = 1\nb = 1\n")
        self.repo.commit("fix both wrong numbers", app="a = 2\nb = 2\n")
        self.assertEqual(self.found(), [])

    def test_skips_fixes_that_are_no_mystery(self):
        for subject in ("Fix #12", "fix typo in the docs", "fix building with old compilers",
                        "add a shiny feature"):
            self.add_bug()
            self.fix_bug(subject)
        self.assertEqual(c.find_fixes(self.repo.path), [])

    def test_removed_line_that_looks_like_a_file_header(self):
        self.repo.commit("add sql", app="x = '''\n-- pick a\n'''\ny = 1\n")
        fix = self.repo.commit("fix the wrong value of y", app="x = '''\n'''\ny = 2\n")
        lines = c.broken_lines(self.repo.path, c.Fix(fix, "", "", ("app.py",)))
        self.assertEqual(lines, {"app.py": {4: "y = 1"}})

    def test_rooms_are_true_to_history(self):
        self.repo.filler(40)
        bug = self.add_bug()
        self.repo.filler(40)
        fix = self.fix_bug()
        case, = c.find_cases(self.repo.path, 5, "seed")
        self.assertEqual((case.culprit, len(case.rooms)), (bug, c.ROOMS))
        history = self.repo.git("rev-list", "--reverse", "HEAD").split()
        start = history.index(case.rooms[0])
        self.assertEqual(list(case.rooms), history[start:start + c.ROOMS])
        self.assertNotIn(fix, case.rooms)
        self.assertEqual(c.find_cases(self.repo.path, 5, "seed"), [case])

    def test_branches_without_the_bug_are_left_out(self):
        self.repo.filler(40)
        self.repo.git("branch", "side")
        bug = self.add_bug()
        self.repo.git("checkout", "-q", "side")
        side = self.repo.filler(5)
        self.repo.git("checkout", "-q", "main")
        self.repo.git("merge", "-q", "--no-ff", "-m", "merge side", "side")
        self.repo.filler(40)
        self.fix_bug()
        case, = c.find_cases(self.repo.path, 1, "s")
        self.assertIn(bug, case.rooms)
        self.assertFalse(set(side) & set(case.rooms))

    def test_short_history_gives_no_case(self):
        self.add_bug()
        self.fix_bug()
        self.assertEqual(c.find_cases(self.repo.path, 5, "s"), [])

    def test_message_naming_another_culprit_wins(self):
        self.repo.filler(40)
        other = self.repo.filler(1)[0]
        bug = self.add_bug()
        self.repo.filler(40)
        self.fix_bug(f"fix average of long lists\n\nRegression from {other[:10]}")
        self.assertEqual(c.find_cases(self.repo.path, 5, "s"), [])
        self.repo.git("commit", "-q", "--amend", "-m",
                      f"fix average of long lists\n\nRegression from {bug[:10]}")
        case, = c.find_cases(self.repo.path, 5, "s")
        self.assertTrue(case.confirmed)

    def test_not_a_repo(self):
        with tempfile.TemporaryDirectory() as d, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(c.main(["find", d]), 1)
        self.assertIn("not a git repository", err.getvalue())


if __name__ == "__main__":
    unittest.main()
