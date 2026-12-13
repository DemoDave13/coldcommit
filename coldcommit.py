#!/usr/bin/env python3
"""coldcommit: a detective game played in a git repo's real history.

  coldcommit.py REPO             a random case
  coldcommit.py REPO --case 42   a particular case, to replay or share
"""

import argparse
import math
import os
import random
import re
import sys
import textwrap
from dataclasses import dataclass, field

from cases import CaseError, clean, git, is_code, iter_cases

CANDLES, SEARCHES = 3, 5
LOOK_AHEAD = 8  # cases to consider when looking for one with a fair clue

HELP = """\
  test 32     light a candle in room 32: is the bug there?
  search 17   look around room 17 for clues about that commit
  accuse 17   name the culprit, which ends the case
  map         show the rooms again
  notes       reread what you've found
  quit        walk away
Short forms work too: t 32, s 17, a 17, m, n, q."""

COMMON = set("""the and for with when from not that this into are was use used using add
    added adds fix fixed fixes fixing bug bugs make makes made remove removed update updated
    set get new now all bad wrong crash leak error broken issue some via should does""".split())


@dataclass(frozen=True)
class Room:
    sha: str
    title: str
    when: str
    files: tuple  # (path, lines added, lines removed)

    @property
    def size(self):
        """Lines of code changed. Tests, docs and examples don't count."""
        return sum(a + r for path, a, r in self.files if is_code(path))


@dataclass
class Game:
    rooms: list
    guilty: int             # room number, from 1 like everything the player sees
    candles: int = CANDLES
    searches: int = SEARCHES
    low: int = 1            # the crime happened somewhere in low..high
    high: int = 0
    tested: dict = field(default_factory=dict)  # room: was the bug there?
    searched: list = field(default_factory=list)

    def __post_init__(self):
        self.high = self.high or len(self.rooms)

    def known(self, room):
        """Whether the bug is in this room, if that's already certain.

        The last room always has it, since the culprit is one of the rooms."""
        if room >= self.high:
            return True
        return False if room < self.low else None

    def test(self, room):
        """Burn a candle. True if the bug is in this room."""
        self.candles -= 1
        here = self.tested[room] = room >= self.guilty
        if here:
            self.high = min(self.high, room)
        else:
            self.low = max(self.low, room + 1)
        return here

    def search(self, room):
        if room not in self.searched:
            self.searches -= 1
            self.searched.append(room)
        return self.rooms[room - 1]


# ---------------------------------------------------------------- the case

def load_rooms(repo, shas):
    out = git(repo, "log", "--no-walk=unsorted", "--no-renames", "--numstat", "--no-ext-diff",
              "--no-textconv", "--date=format:%a %d %b %Y, %H:%M",
              "--format=%x01%H%x00%s%x00%ad%x00", *shas)
    rooms = []
    for chunk in out.split("\x01")[1:]:
        sha, title, when, stats = chunk.split("\0", 3)
        files = []
        for line in stats.strip().splitlines():
            added, removed, path = line.split("\t", 2)
            files.append((path, *(0 if n == "-" else int(n) for n in (added, removed))))
        rooms.append(Room(sha, title, when, tuple(files)))
    return rooms


def words(text):
    """Meaningful words, with camelCase and snake_case taken apart."""
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text).replace("_", " ")
    return {w.lower().rstrip("s") for w in re.findall(r"[A-Za-z]{3,}", text)
            if w.lower() not in COMMON}


def has_clue(title, room):
    """Can the culprit be linked to the bug by reading, not just by luck?"""
    return bool(words(title) & words(" ".join([room.title, *(f[0] for f in room.files[:5])])))


def choose_case(repo, number):
    """(case, rooms) for this case number, preferring one with a fair clue."""
    first = None
    for tried, case in enumerate(iter_cases(repo, f"case {number}"), 1):
        rooms = load_rooms(repo, case.rooms)
        first = first or (case, rooms)
        if has_clue(case.subject, rooms[case.rooms.index(case.culprit)]):
            return case, rooms
        if tried == LOOK_AHEAD:
            break
    return first


def evidence(repo, case):
    """The fix's own changes to the buggy files, as diff lines."""
    out = git(repo, "show", "-U0", "-w", "--no-renames", "--no-color", "--no-ext-diff",
              "--no-textconv", "--format=", case.fix, "--", *case.files)
    lines, in_hunk = [], False
    for line in out.splitlines():
        if line.startswith("diff --git"):
            in_hunk = False
        elif line.startswith("@@"):
            in_hunk = True
        elif in_hunk and line[:1] in "+-" and line[1:].strip():
            lines.append(line)
    return lines


# ---------------------------------------------------------------- the telling

def paint(code, text):
    on = sys.stdout.isatty() and "NO_COLOR" not in os.environ
    return f"\033[{code}m{text}\033[0m" if on else text


def bold(t): return paint("1", t)
def dim(t): return paint("2", t)
def red(t): return paint("31", t)
def green(t): return paint("32", t)
def yellow(t): return paint("33", t)


def headline(title):
    """A title fit to show: one line, and without the commit that gives it away."""
    title = re.sub(r"\b(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b", "[redacted]", clean(title)).strip()
    return title if len(title) <= 240 else title[:239] + "…"


def wrap(text, indent="  "):
    return textwrap.fill(text, 76, initial_indent=indent, subsequent_indent=indent)


def plural(n, word, many=None):
    return f"{n} {word if n == 1 else many or word + 's'}"


def draw_map(game):
    """One column per room: taller changed more code, a dot is ruled out."""
    try:
        bars = "▁▂▃▄▅▆▇█"
        bars.encode(sys.stdout.encoding or "ascii")
    except UnicodeEncodeError:
        bars = "12345678"
    ruler = "".join(f"{n:<8}" for n in range(1, len(game.rooms) + 1, 8))
    row = marks = ""
    for n, room in enumerate(game.rooms, 1):
        possible = game.low <= n <= game.high
        bar = bars[min(7, int(math.log2(1 + room.size) * 0.8))] if room.size else "_"
        row += bar if possible else "."
        marks += {True: "!", False: "x"}.get(game.tested.get(n),
                                             "s" if n in game.searched else " ")
    lines = [dim("  " + ruler.rstrip()), "  " + row]
    if marks.strip():
        lines.append("  " + marks.rstrip())
        key = [text for mark, text in (("!", "! bug here"), ("x", "x no bug yet"),
                                       ("s", "s searched")) if mark in marks]
        lines.append(dim("  " + "   ".join(key)))
    return "\n".join(lines)


def status(game):
    left = game.high - game.low + 1
    where = f"room {game.low}" if left == 1 else f"rooms {game.low}-{game.high}"
    return (f"  The culprit is in {where}. You have {plural(game.candles, 'candle')} and "
            f"{plural(game.searches, 'search', 'searches')} left.")


def describe(number, room):
    lines = [f"  {bold(f'Room {number}')}  {dim(room.when)}",
             wrap(f'"{headline(room.title)}"', "    ")]
    for path, added, removed in room.files[:5]:
        lines.append(f"    {clean(path)}  {dim(f'+{added} -{removed}')}")
    if len(room.files) > 5:
        lines.append(dim(f"    and {plural(len(room.files) - 5, 'more file')}"))
    return "\n".join(lines)


def intro(game, case, name, number):
    return "\n".join([
        "", bold(f"  THE {clean(name).upper()} CASE, No. {number}"), "",
        "  Long after the crime, somebody wrote this in the log:", "",
        yellow(wrap(f'"{headline(case.subject)}"', "    ")), "",
        wrap(f"{len(game.rooms)} commits are lined up below, oldest first, one to a room. "
             "One of them let the bug in, and it has been in every room since. "
             "Taller rooms changed more code, and a room drawn as _ changed none, so "
             "it's innocent."), "",
        draw_map(game), "", status(game), dim("  Type help for what you can do.")])


def verdict(repo, game, case, accused):
    guilty = game.rooms[game.guilty - 1]
    lines = [""]
    if accused == game.guilty:
        spare = game.candles + game.searches
        lines.append(green(bold("  CASE CLOSED. You got it.")) + (
            f" With {plural(game.candles, 'candle')} and "
            f"{plural(game.searches, 'search', 'searches')} to spare." if spare else ""))
    else:
        lines += [red(bold(f"  WRONG COMMIT. Room {accused} was innocent.")),
                  wrap(f'It was only "{headline(game.rooms[accused - 1].title)}"')]
    lines += ["", "  The culprit:", describe(game.guilty, guilty), "",
              "  The evidence, from the fix that came later:"]
    diff = evidence(repo, case)
    for line in diff[:8]:
        shown = clean(line.replace("\t", "    "))
        shown = shown if len(shown) <= 74 else shown[:73] + "…"
        lines.append("    " + (red if line[0] == "-" else green)(shown))
    if len(diff) > 8:
        lines.append(dim(f"    and {plural(len(diff) - 8, 'more line')}"))
    lines += ["", wrap("The fix's own message names this commit." if case.confirmed else
                       "This commit wrote the code that the fix had to change. That's "
                       "usually where a bug began, but not always."),
              dim(f"  git show {guilty.sha[:10]}   the crime"),
              dim(f"  git show {case.fix[:10]}   the fix")]
    return "\n".join(lines)


def play(repo, game, case, ask=None):
    """Run the game to its end. True if solved, False if not, None if abandoned."""
    while True:
        try:
            typed = (ask or input)("\n> ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if not typed:
            continue
        m = re.fullmatch(r"([a-z?]+)\s*(?:room\s*)?(\d{1,4})?", typed)
        names = ("test", "search", "accuse", "map", "notes", "help", "quit", "exit")
        command = m and next((n for n in names if n.startswith(m[1])), None)
        if m and m[1] == "?":
            command = "help"
        room = int(m[2]) if m and m[2] else None

        if command in ("quit", "exit"):
            return None
        if command == "help":
            print(HELP)
        elif command == "map":
            print(draw_map(game) + "\n\n" + status(game))
        elif command == "notes":
            print(wrap(f'The bug: "{headline(case.subject)}"'))
            for n in sorted(game.searched):
                print(describe(n, game.rooms[n - 1]))
            print(status(game))
        elif command not in ("test", "search", "accuse"):
            print("  You mutter something. Type help for what you can do.")
        elif room is None or not 1 <= room <= len(game.rooms):
            print(f"  Which room? For example: {command} {len(game.rooms) // 2}")
        elif command == "test":
            known = game.known(room)
            if known is not None:
                print(f"  No need: you already know the bug is{'' if known else ' not'} "
                      f"in room {room}.")
            elif not game.candles:
                print("  You're out of candles. Search, or accuse someone.")
            else:
                print(f"  {red('The bug is here.')} It got in here or earlier."
                      if game.test(room) else
                      f"  {green('No bug here.')} It got in later.")
                print("\n" + draw_map(game) + "\n\n" + status(game))
        elif not game.low <= room <= game.high and room not in game.searched:
            print(f"  It can't be room {room}: your candles ruled it out.")
        elif command == "search":
            if not game.searches and room not in game.searched:
                print("  You have no searches left. Read your notes, then accuse someone.")
            else:
                print(describe(room, game.search(room)))
                print(dim(f"    {plural(game.searches, 'search', 'searches')} left"))
        elif not game.low <= room <= game.high:  # searched before it was ruled out
            print(f"  It can't be room {room}: your candles ruled it out.")
        elif not game.rooms[room - 1].size:
            print(f"  It can't be room {room}: that commit changed no code.")
        else:
            print(verdict(repo, game, case, room))
            return room == game.guilty


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="coldcommit", description="A detective game played in a git repo's real history.")
    parser.add_argument("repo", nargs="?", default=".", help="default: this folder")
    parser.add_argument("--case", type=int, metavar="N", help="play a particular case")
    parser.add_argument("--candles", type=int, default=CANDLES, metavar="N",
                        help=f"default {CANDLES}; 2 is hard, 4 is easy")
    parser.add_argument("--searches", type=int, default=SEARCHES, metavar="N",
                        help=f"more is easier (default {SEARCHES})")
    args = parser.parse_args(argv)
    if min(args.candles, args.searches) < 0:
        parser.error("candles and searches can't be negative")
    number = random.randint(1, 9999) if args.case is None else args.case
    try:
        top = git(args.repo, "rev-parse", "--absolute-git-dir").strip()
        name = os.path.basename(os.path.dirname(top) if top.endswith("/.git") else top)
        if sys.stdout.isatty():
            print(dim("  Digging through old commits..."))
        found = choose_case(args.repo, number)
        if not found:
            print("  No good cases in this repo. It needs a longer history with small "
                  "bug fixes in it.")
            return 1
        case, rooms = found
        game = Game(rooms, case.rooms.index(case.culprit) + 1, args.candles, args.searches)
        print(intro(game, case, name.removesuffix(".git"), number))
        if play(args.repo, game, case) is None:
            print("  The case stays open.")
        print(dim(f"\n  To play this one again: --case {number}"))
        return 0
    except CaseError as e:
        print(f"coldcommit: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
