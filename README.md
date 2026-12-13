# coldcommit

A detective game played in a git repo's real history. Somebody fixed a bug.
Find the commit that let it in.

```
  THE JQ CASE, No. 21

  Rain taps at the windows. The log lies open on the desk, and somebody has
  underlined one entry twice.

    "Fix NUL truncation in the JSON parser"

> test 32
  The flame gutters and turns blue.
  The bug is here. It got in here or earlier.

   1       9       17      25      33      41      49      57
  ╭────────────────────────────────────────────────────────────────╮
  │▂▂▂▅▆▂_▁▆▂█▂▂▃_▃▃▄█▅▂__▂_▃▂▂▅▃▃▃................................│
  │                               !                                │
  ╰────────────────────────────────────────────────────────────────╯
   ! bug here

  i i .  2 candles    o o o o o  5 searches
  The culprit is in rooms 1-32.
```

## Install

You need git, Python 3.9 or newer, and [pipx](https://pipx.pypa.io) or
[uv](https://docs.astral.sh/uv/):

```
pipx install git+https://github.com/DemoDave13/coldcommit
uv tool install git+https://github.com/DemoDave13/coldcommit
```

Either one gives you a `coldcommit` command. To run it without installing, clone
this repo and use `python3 -m coldcommit` from inside it.

## Play

Point it at a full clone of any repo with a long history and small bug fixes.
[jq](https://github.com/jqlang/jq) is a good start.

```
git clone https://github.com/jqlang/jq.git
coldcommit jq
```

- `test 32` lights a candle: is the bug in room 32? You have 3.
- `search 17` shows that commit's title, date and files. You have 5.
- `accuse 17` names the culprit and ends the case.

Each room is a commit, oldest first. Taller rooms changed more code, and a room
drawn as `_` changed none, so it's innocent. Three candles can't find the
culprit by halving alone, so read the clues. The scenery helps: whatever a room's
description says is true of that commit.

`--case 21` plays a particular case. The same number gives the same case as long
as the repo's history and the game's version are the same. `--candles 2` is hard, and 4 is easy.

## Daily case

`coldcommit jq --daily` is the same case for everyone who plays jq that day. It
ends with a result you can share without spoiling anything:

```
coldcommit daily 2026-12-13 - jq #5dfa
Case closed
2 of 3 candles, 4 of 5 searches
```

If your friend's `#` tag is different, you didn't play the same case. Run
`git pull` in the repo and make sure you both have the same version of the game.
Daily cases only use history that's at least six months old, so a copy updated
since then is fine. `--daily 2026-12-01` plays an earlier day.

## Are the culprits real?

Mostly. A case starts from a small bug fix, and the culprit is the commit that
wrote the lines the fix had to change. Checked against fixes whose message names
the guilty commit, that was right for 39 of 52 in curl and 103 of 119 in
systemd. The verdict tells you when a culprit is confirmed that way.

Suspects are commits, never people, and the game only reads your repo.

```
python3 -m coldcommit.cases find REPO     # list cases (spoilers!)
python3 -m coldcommit.cases score REPO    # check the method on a repo
python3 -m unittest                       # run the tests
```

## License

[MIT](LICENSE)
