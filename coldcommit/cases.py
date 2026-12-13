"""Find real bugs, and the commits that caused them, in a repo's history.

  python3 -m coldcommit.cases find REPO     list cases good enough to play
  python3 -m coldcommit.cases score REPO    check the method against fixes that
                                            name their culprit

A case starts from a commit that fixed something. The lines it removed were the
broken ones, so whichever commit wrote them is the likely culprit. Only clear-cut
fixes count: small, every broken line blamed on one commit, and that commit wrote
them fresh instead of rewording or tidying code that may already have been wrong.
Repos are only ever read, never changed.
"""

import argparse
import json
import random
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from itertools import islice
from pathlib import Path

ROOMS = 64
MAX_FIX_LINES = 20      # a bigger fix usually changes more than the bug
MAX_FIX_FILES = 2
MAX_CULPRIT_FILES = 20  # bigger commits are imports, renames and reformatting
MAX_CULPRIT_LINES = 1000
REWORDED = 0.5          # this similar to a line it replaced: the bug may be older

FIX = re.compile(r"\b(fix(e[sd]|ing)?|bug|regression|crash(e[sd])?|broken|leak(s|ed)?"
                 r"|overflow|wrong(ly)?|incorrect(ly)?)\b", re.I)
NOT_A_BUG = re.compile(
    r"\b(typos?|spelling|grammar|docs?|documentation|readme|changelog|comments?|tests?"
    r"|testing|lint|flake8|warnings?|whitespace|indent(ation)?|format(ting)?|style|ci"
    r"|travis|appveyor|github actions|build|makefile|cmake|configure|compil(e|er|ation)"
    r"|revert|merge|bump|release|copyright|clang-tidy|coverity|checksrc"
    r"|building|compilers?|undeclared|uninitiali[sz]ed|unused|shadow(s|ing|ed)?"
    r"|deprecated|typing|mypy|docstrings?|documention|mistyped|automated|links?|imports?|includes?)\b|\s-W\w|#if", re.I)
# A culprit whose own message says it wasn't meant to change behavior.
TIDYING = re.compile(
    r"\b(tidy|tidied|clean(ed|s|ing)?[ -]?up|cleanups?|renam(e|es|ed|ing)|refactor\w*"
    r"|simplif\w+|whitespace|indent\w*|re-?format\w*|style|code ?style|reorgani[sz]\w+"
    r"|mov(e|es|ed|ing)|split|de-?duplicat\w+|constif\w+|warnings?|typos?)\b", re.I)
CODE = re.compile(r"\.(c|h|cc|cpp|cxx|hpp|hh|m|py|js|jsx|ts|tsx|go|rs|java|kt|rb|php|pl"
                  r"|pm|sh|lua|swift|cs|scala|ex|exs|erl|hs|ml|clj|zig|vim|el|jq|fish)$")
NOT_CODE = re.compile(r"(^|/)(tests?|testing|docs?|examples?|vendor|third_party|deps"
                      r"|node_modules|packages)/|(^|/)(test_[^/]*|[^/]*_test\.\w+)$")
COMMENT = re.compile(r"\s*($|//|/?\*|--\s|;;|\"\"\"|'''"
                     r"|#(?!\s*(include|define|undef|if|ifdef|ifndef|else|elif|endif)\b)"
                     r"|[{}()\[\];,]+\s*$)")
# How projects name the commit a fix is for.
NAMED = re.compile(r"(?:follow[- ]?up (?:to|for|of)|regression (?:from|since|in)"
                   r"|introduced (?:in|by|with)|caused by|broken (?:in|by|since)"
                   r"|bug from|fixes:?)\s+(?:commit\s+)?([0-9a-f]{7,40})\b", re.I)


class CaseError(Exception):
    pass


@dataclass(frozen=True)
class Fix:
    sha: str
    subject: str
    body: str
    files: tuple


@dataclass(frozen=True)
class Case:
    fix: str
    culprit: str
    subject: str            # of the fix, which is the mystery to solve
    culprit_subject: str
    files: tuple            # where the bug was
    broken_lines: int
    confirmed: bool = False  # the fix's message names the same culprit
    rooms: tuple = ()       # commits, oldest first, culprit included


def git(repo, *args, ok=(0,)):
    # No external diff, textconv or fsmonitor: a repo's config could run programs.
    cmd = ["git", "-C", str(repo), "-c", "core.fsmonitor=false", "-c", "core.quotePath=false",
           "-c", "log.showSignature=false", *args]
    p = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                       stdin=subprocess.DEVNULL)
    if p.returncode not in ok:
        errors = p.stderr.strip().splitlines() or ["git failed"]
        raise CaseError(next((e for e in errors if e.startswith("fatal:")), errors[-1]))
    return p.stdout


def is_code(path):
    return bool(CODE.search(path)) and not NOT_CODE.search(path)


def fix_titles(repo, tip="HEAD"):
    """[(sha, subject)] of commits whose title reads like a bug fix, newest first."""
    out = git(repo, "log", "--no-merges", "--format=%H%x00%s", tip, "--")
    pairs = (line.split("\0", 1) for line in out.split("\n") if "\0" in line)
    # A title like "Fix #1477" is no mystery to solve, hence the word count.
    return [(sha, subject) for sha, subject in pairs if FIX.search(subject)
            and not NOT_A_BUG.search(subject) and len(subject.split()) >= 4]


def small_fixes(repo, shas):
    """The given commits that are small enough to point at one bug."""
    if not shas:
        return []
    out = git(repo, "log", "--no-walk=unsorted", "--no-renames", "--numstat", "--no-ext-diff",
              "--no-textconv", "--format=%x01%H%x00%s%x00%b%x00", *shas)
    fixes = []
    for chunk in out.split("\x01")[1:]:
        sha, subject, body, stats = chunk.split("\0", 3)
        files, added, removed = [], 0, 0
        for line in stats.strip().splitlines():
            a, r, path = line.split("\t", 2)
            if is_code(path) and a != "-":
                files.append(path)
                added, removed = added + int(a), removed + int(r)
        if files and len(files) <= MAX_FIX_FILES and 0 < removed \
                and added + removed <= MAX_FIX_LINES:
            fixes.append(Fix(sha, subject, body, tuple(files)))
    return fixes


def find_fixes(repo):
    """Every small bug-fix commit, newest first."""
    shas = [sha for sha, _ in fix_titles(repo)]
    return [fix for i in range(0, len(shas), 500)
            for fix in small_fixes(repo, shas[i:i + 500])]


def broken_lines(repo, fix):
    """{path: {line number before the fix: text}} for real code the fix removed."""
    out = git(repo, "diff", "-U0", "--no-renames", "--no-color", "--no-ext-diff", "--no-textconv",
              "-w", f"{fix.sha}^", fix.sha, "--", *fix.files)
    lines, path, number, in_hunk = {}, None, 0, False
    for line in out.splitlines():
        if line.startswith("diff --git"):
            in_hunk = False
        elif not in_hunk and line.startswith("--- "):
            path = line[6:].rstrip("\t") if line.startswith("--- a/") else None
        elif m := re.match(r"@@ -(\d+)", line):
            number, in_hunk = int(m[1]), True
        elif in_hunk and line.startswith("-"):
            if path and not COMMENT.match(line[1:]):
                lines.setdefault(path, {})[number] = line[1:]
            number += 1
    return lines


def blame(repo, fix, lines):
    """Counter of the commits that wrote the broken lines."""
    wrote = Counter()
    for path, numbers in lines.items():
        spans = [f"-L{n},{n}" for n in numbers]
        # No -M: a line pasted in the wrong place is the paster's bug.
        out = git(repo, "blame", "-w", "--porcelain", *spans, f"{fix.sha}^", "--", path)
        wrote.update(re.findall(r"^([0-9a-f]{40}) \d+ \d+(?: \d+)?$", out, re.M))
    return wrote


def words(line):
    return set(re.findall(r"\w+", line))


def reworded(line, replaced):
    """Is this line much like one that the same commit took out?"""
    mine = words(line)
    return any(len(mine & old) >= REWORDED * len(mine | old) for old in replaced if old)


def culprit_of(repo, fix):
    """(culprit, number of broken lines), or None if it isn't clear-cut."""
    lines = broken_lines(repo, fix)
    if not lines:
        return None
    wrote = blame(repo, fix, lines)
    if len(wrote) != 1:
        return None
    (culprit, count), = wrote.items()
    head, _, diff = git(repo, "show", "-U0", "-w", "--no-renames", "--no-color",
                        "--no-ext-diff", "--no-textconv", "--format=%P%x00%s%x00",
                        culprit).rpartition("\0")
    parents, subject = head.split("\0")
    if len(parents.split()) != 1 or TIDYING.search(subject):
        return None
    diff = diff.splitlines()
    removed = [d[1:] for d in diff if d.startswith("-") and not d.startswith("--- ")]
    added = sum(d.startswith("+") and not d.startswith("+++ ") for d in diff)
    if sum(d.startswith("diff --git") for d in diff) > MAX_CULPRIT_FILES \
            or added + len(removed) > MAX_CULPRIT_LINES:
        return None
    replaced = [words(r) for r in removed]
    if any(reworded(text, replaced) for found in lines.values() for text in found.values()):
        return None
    return culprit, count


def pick_rooms(repo, fix, culprit, rng, size=ROOMS):
    """`size` commits with the culprit at a random spot, or None if it can't fit.

    Rooms before the culprit are its ancestors and rooms after descend from it,
    so "is the bug here?" has a true answer in every room, even with branches.
    """
    after = git(repo, "rev-list", "--no-merges", "--topo-order", "--reverse",
                "--ancestry-path", f"{culprit}..{fix.sha}^").split()
    before = git(repo, "rev-list", "--no-merges", "--topo-order", f"--max-count={size}",
                 f"{culprit}^").split()[::-1]
    low, high = max(0, size - 1 - len(after)), min(len(before), size - 1)
    if low > high:
        return None
    spot = rng.randint(low, high)
    return tuple(before[len(before) - spot:] + [culprit] + after[:size - 1 - spot])


def named_culprits(repo, fix):
    """Commits that the fix's own message says it is for."""
    found = set()
    for sha in NAMED.findall(fix.subject + "\n" + fix.body):
        try:
            found.add(git(repo, "rev-parse", "--verify", "--quiet",
                          f"{sha}^{{commit}}").strip())
        except CaseError:
            pass  # a commit from some other repo, or one that was rebased away
    return found


def examine(repo, fixes):
    """[(fix, culprit, broken lines)] for the clear-cut fixes."""
    def look(fix):
        try:
            return fix, culprit_of(repo, fix)
        except CaseError:  # such as the very first commit, which has no parent
            return fix, None
    with ThreadPoolExecutor() as pool:
        return [(fix, *found) for fix, found in pool.map(look, fixes) if found]


def iter_cases(repo, seed, tip="HEAD", turn=None):
    """Yield cases in an order set by the seed, doing only the work needed.

    Only fixes in the history of `tip` are used, so the same tip and seed give the
    same cases however many commits have landed since. Consecutive turns, such as
    days, start far apart in one fixed order, so cases take a long time to repeat.
    """
    rng = random.Random(seed)
    shas = [sha for sha, _ in fix_titles(repo, tip)]
    if turn is None:
        rng.shuffle(shas)
    else:
        random.Random("turns").shuffle(shas)
        # Steps of the golden ratio spread any number of turns evenly.
        start = int(turn * 0.6180339887498949 % 1 * len(shas))
        shas = shas[start:] + shas[:start]
    for start in range(0, len(shas), 64):
        for fix, culprit, lines in examine(repo, small_fixes(repo, shas[start:start + 64])):
            names = named_culprits(repo, fix)
            if names and culprit not in names:
                continue  # the author says it was someone else
            rooms = pick_rooms(repo, fix, culprit, rng)
            if rooms:
                subject = git(repo, "show", "-s", "--format=%s", culprit).strip()
                yield Case(fix.sha, culprit, fix.subject, subject, fix.files,
                           lines, bool(names), rooms)


def find_cases(repo, count, seed):
    return list(islice(iter_cases(repo, seed), count))


def score(repo):
    """Compare our culprits with the ones that fix messages name."""
    fixes = find_fixes(repo)
    key = {f: names for f in fixes if (names := named_culprits(repo, f))}
    return len(fixes), len(key), [
        (fix, culprit, lines, key[fix]) for fix, culprit, lines in examine(repo, key)]


def clean(text):
    """Commit text is written by strangers: don't let it control the terminal."""
    return "".join(c if c.isprintable() else " " for c in text)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="coldcommit.cases", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    find = sub.add_parser("find", help="list cases good enough to play")
    find.add_argument("repo", type=Path)
    find.add_argument("-n", "--number", type=int, default=10)
    find.add_argument("--seed", default="1", help="same seed, same cases")
    find.add_argument("--json", action="store_true", help="print full cases as JSON")
    check = sub.add_parser("score", help="check against fixes that name their culprit")
    check.add_argument("repo", type=Path)
    check.add_argument("--misses", action="store_true", help="list the ones we got wrong")
    args = parser.parse_args(argv)
    try:
        if args.command == "score":
            total, key, results = score(args.repo)
            right = sum(culprit in names for _, culprit, _, names in results)
            print(f"{total} small fixes, {key} name a commit, {len(results)} clear-cut")
            if results:
                print(f"{right} of {len(results)} right ({100 * right / len(results):.0f}%)")
            if args.misses:
                for fix, culprit, lines, names in results:
                    if culprit not in names:
                        print(f"  {fix.sha[:9]} ours={culprit[:9]} "
                              f"named={','.join(n[:9] for n in names)} lines={lines} "
                              f"{clean(fix.subject)[:70]}")
            return 0
        cases = find_cases(args.repo, args.number, args.seed)
        if args.json:
            print(json.dumps([asdict(c) for c in cases], indent=1))
        else:
            for c in cases:
                print(f"{clean(c.subject)[:90]}\n    fix {c.fix[:9]}  culprit {c.culprit[:9]} "
                      f"in room {c.rooms.index(c.culprit) + 1}: {clean(c.culprit_subject)[:70]}")
            print(f"{len(cases)} cases" if cases else "No clear-cut cases here. Try a "
                  "repo with a longer history and small bug fixes.")
        return 0 if cases else 1
    except CaseError as e:
        print(f"coldcommit.cases: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
