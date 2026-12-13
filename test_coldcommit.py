import contextlib
import io
import unittest
from unittest import mock

import coldcommit as g
import scenes
from cases import Case
from test_cases import Repo, tempfile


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
        self.assertTrue(result)
        self.assertIn("CASE CLOSED", out)
        result, out = self.play(self.game(20), "accuse 21")
        self.assertIs(result, False)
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


if __name__ == "__main__":
    unittest.main()
