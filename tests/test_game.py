import contextlib
import datetime
import io
import unittest
from unittest import mock

from coldcommit import game as g
from coldcommit import scenes
from coldcommit.cases import Case, CaseError

from .test_cases import Repo, tempfile


def room(size=5, title="add a thing", path="app.py"):
    return g.Room("a" * 40, title, "Sun", ((path, size, 0),))


class GameTests(unittest.TestCase):
    def game(self, guilty=20, **kw):
        return g.Game([room() for _ in range(64)], guilty, **kw)

    def play(self, game, *typed):
        case = Case("f" * 40, "a" * 40, "fix the thing", "add a thing", ("app.py",), 1)
        with mock.patch.object(g, "evidence", return_value=["-bad", "+good"]), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            result = g.play(".", game, case, mock.Mock(side_effect=[*typed, EOFError]))
        return result, out.getvalue()

    def test_candles_narrow_it_down(self):
        game = self.game(20)
        self.assertTrue(game.test(32))
        self.assertFalse(game.test(16))
        self.assertTrue(game.test(20))
        self.assertEqual((game.low, game.high, game.candles), (17, 20, 0))

    def test_first_and_last_room(self):
        game = self.game(1)
        self.assertTrue(game.test(1))
        self.assertEqual((game.low, game.high), (1, 1))
        game = self.game(64)
        self.assertFalse(game.test(63))
        self.assertEqual((game.low, game.high), (64, 64))

    def test_nothing_is_wasted_on_what_you_already_know(self):
        game = self.game(20)
        self.play(game, "test 64", "t 32", "t 32", "t 40", "s 40", "t 99", "t", "s 0")
        self.assertEqual((game.candles, game.searches), (2, 5))

    def test_searching_again_is_free(self):
        game = self.game()
        self.play(game, "s 5", "search 5", "s5")
        self.assertEqual(game.searches, 4)

    def test_running_out(self):
        game = self.game(20, candles=0, searches=0)
        _, out = self.play(game, "t 5", "s 5")
        self.assertIn("out of candles", out)
        self.assertIn("no searches left", out)
        self.assertEqual((game.candles, game.searches), (0, 0))

    def test_endings(self):
        result, out = self.play(self.game(20), "a 20")
        self.assertEqual(result, 20)
        self.assertIn("CASE CLOSED", out)
        result, out = self.play(self.game(20), "accuse 21")
        self.assertEqual(result, 21)
        self.assertIn("Room 21 was innocent", out)
        self.assertIn("Room 20", out)
        self.assertIsNone(self.play(self.game(), "quit")[0])
        self.assertIsNone(self.play(self.game())[0])  # Ctrl-D

    def test_impossible_accusations_dont_end_the_game(self):
        game = self.game(20)
        game.rooms[4] = room(path="README.md")
        result, out = self.play(game, "t 32", "a 50", "a 5")
        self.assertIsNone(result)
        self.assertIn("ruled it out", out)
        self.assertIn("changed no code", out)

    def test_map_lines_up(self):
        game = self.game(20)
        game.rooms[0] = room(path="docs/a.py")
        game.test(32)
        game.search(3)
        ruler, _, row, marks, *_ = g.draw_map(game).split("\n")
        self.assertEqual(len(row), 2 + 1 + 64 + 1)
        self.assertEqual(ruler[3], "1")
        row, marks = row[3:], marks[3:]
        self.assertEqual(row[0], "_")
        self.assertEqual((row[31], row[32]), (row[1], "."))
        self.assertEqual((marks[2], marks[31]), ("s", "!"))

    def test_descriptions_are_true(self):
        def say(size=10, added=10, removed=0, files=1, tests=False, hour=12, weekend=False):
            return scenes.describe(size, added, removed, files, tests, hour, weekend)
        self.assertIn("fresh", say())
        self.assertIn("stripped", say(added=0, removed=10))
        self.assertIn("moved around", say(added=5, removed=5))
        self.assertIn("no code changed", say(size=0))
        self.assertIn("witness", say(tests=True))
        self.assertIn("dead of night", say(hour=3, weekend=True))
        self.assertIn("weekend", say(weekend=True))
        for word in ("night", "weekend", "witness", "Doors", "stripped"):
            self.assertNotIn(word, say())

    def test_descriptions_dont_know_who_did_it(self):
        one, two = self.game(5), self.game(6)
        self.assertEqual(g.describe(5, one.rooms[4]), g.describe(5, two.rooms[4]))

    def test_replays_read_the_same(self):
        self.assertEqual(scenes.opening(21), scenes.opening(21))
        self.assertEqual(len({scenes.opening(n) for n in range(200)}), len(scenes.OPENINGS))

    def test_fits_a_normal_terminal(self):
        _, out = self.play(self.game(20), "help", "t 32", "s 5", "notes", "a 21")
        self.assertLessEqual(max(map(len, out.split("\n"))), 80)

    def test_headline_hides_hashes_and_escapes(self):
        self.assertEqual(g.headline("fix \x1b[31mcrash from b88f980a7 in defaced"),
                         "fix  [31mcrash from [redacted] in defaced")

    def test_clue(self):
        self.assertTrue(g.has_clue("fix sendFile timeout", room(title="add send_file")))
        self.assertFalse(g.has_clue("fix the crash", room(title="fix the wrong crash")))

    def test_whole_game_on_a_real_repo(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Repo(folder)
            repo.commit("start", app="def total(x):\n    return sum(x)\n")
            repo.filler(40)
            start = (repo.path / "app.py").read_text()
            bug = repo.commit("add average", app=start + "def average(x):\n    return 2\n")
            repo.filler(40)
            repo.commit("fix average of long lists",
                        app=start + "def average(x):\n    return total(x) / len(x)\n")
            case, rooms = g.choose_case(folder, 1)
            number = case.rooms.index(bug) + 1
            with mock.patch("builtins.input", side_effect=[f"a {number}"]), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(g.main([folder, "--case", "1"]), 0)
            for text in ("CASE CLOSED", "-    return 2", "return total(x) / len(x)", bug[:10]):
                self.assertIn(text, out.getvalue())


class DailyTests(unittest.TestCase):
    def test_cutoff_is_always_about_six_months_back(self):
        for month in range(1, 13):
            for dom in (1, 28):
                day = datetime.date(2026, month, dom)
                self.assertGreater((day - g.daily_cutoff(day)).days, 180, day)

    def repo(self, folder):
        """Bugs and fixes from 2024, with later work on top."""
        repo = Repo(folder)

        def on(year):
            repo.env.update(GIT_AUTHOR_DATE=f"{year}-03-01T12:00:00Z",
                            GIT_COMMITTER_DATE=f"{year}-03-01T12:00:00Z")
        on(2024)
        repo.filler(64)
        for name in ("alpha", "beta", "gamma", "delta"):
            repo.commit(f"add {name} counter", **{name: f"def {name}():\n    return 1\n"})
            repo.filler(2)
            repo.commit(f"fix the {name} counter result",
                        **{name: f"def {name}():\n    return 2 + 2\n"})
        on(2026)
        return repo

    def test_same_case_whether_or_not_the_copy_is_up_to_date(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = self.repo(folder)
            days = [datetime.date(2026, 4, d) for d in range(1, 9)]

            def cases():
                return [g.choose_daily(folder, d)[0] for d in days]
            before = cases()
            repo.commit("add epsilon counter", epsilon="def epsilon():\n    return 1\n")
            repo.commit("fix the epsilon counter result",
                        epsilon="def epsilon():\n    return 2 + 2\n")
            self.assertEqual(cases(), before)
            # Four cases to go round: no day repeats the one before.
            self.assertEqual(len({c.fix for c in before}), 4)
            self.assertTrue(all(a.fix != b.fix for a, b in zip(before, before[1:])))

    def test_too_young(self):
        with tempfile.TemporaryDirectory() as folder:
            Repo(folder).filler(1)
            with self.assertRaisesRegex(CaseError, "too young"):
                g.daily_tip(folder, datetime.date(2020, 1, 1))

    def test_share_text_has_no_spoilers(self):
        game = g.Game([room() for _ in range(64)], 20)
        game.test(32)
        game.search(17)
        case = Case("f" * 40, "c" * 40, "fix the thing", "add a thing", ("app.py",), 1)
        won = g.share_text("jq", "2026-12-13", game, case, 20)
        self.assertIn("Case closed\n1 of 3 candles, 1 of 5 searches", won)
        lost = g.share_text("jq", "2026-12-13", game, case, 21)
        self.assertIn("got away", lost)
        for text in (won, lost):
            for spoiler in ("thing", "app.py", "20\n", "17", "32", "fff", "ccc"):
                self.assertNotIn(spoiler, text.replace("2026-12-13", ""))

    def test_bad_dates(self):
        for date in ("soon", "2999-01-01"):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                g.main([".", "--daily", date])

    def test_daily_from_start_to_finish(self):
        with tempfile.TemporaryDirectory() as folder:
            self.repo(folder)
            day = datetime.date(2026, 4, 1)
            case, _ = g.choose_daily(folder, day)
            number = case.rooms.index(case.culprit) + 1
            with mock.patch("builtins.input", side_effect=[f"a {number}"]), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(g.main([folder, "--daily", str(day)]), 0)
            for text in ("1 April 2026", "CASE CLOSED", "coldcommit daily 2026-04-01",
                         "0 of 3 candles", "again: --daily 2026-04-01"):
                self.assertIn(text, out.getvalue())


if __name__ == "__main__":
    unittest.main()
