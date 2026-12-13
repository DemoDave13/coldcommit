# coldcommit

A detective game played in a git repo's real history. Somebody fixed a bug.
Find the commit that let it in.

```
  THE JQ CASE, No. 21

  Long after the crime, somebody wrote this in the log:

    "Fix NUL truncation in the JSON parser"

  1       9       17      25      33      41      49      57
  ▂▂▂▅▆▂_▁▆▂█▂▂▃_▃▃▄█▅▂__▂_▃▂▂▅▃▃▃................................
                                 !
  ! bug here

  The culprit is in rooms 1-32. You have 2 candles and 5 searches left.
```

## Play

You need Python 3.9 or newer, git, and a full clone of a repo with a long
history and small bug fixes. [jq](https://github.com/jqlang/jq) is a good start.

```
git clone https://github.com/DemoDave13/coldcommit.git
git clone https://github.com/jqlang/jq.git
coldcommit/coldcommit.py jq
```

- `test 32` lights a candle: is the bug in room 32? You have 3.
- `search 17` shows that commit's title, date and files. You have 5.
- `accuse 17` names the culprit and ends the case.

Each room is a commit, oldest first. Taller rooms changed more code, and a room
drawn as `_` changed none, so it's innocent. Three candles can't find the
culprit by halving alone, so read the clues.

`--case 21` plays a particular case. The same number gives the same case as long
as the repo's history is the same. `--candles 2` is hard, and 4 is easy.

## Are the culprits real?

Mostly. A case starts from a small bug fix, and the culprit is the commit that
wrote the lines the fix had to change. Checked against fixes whose message names
the guilty commit, that was right for 39 of 52 in curl and 103 of 119 in
systemd. The verdict tells you when a culprit is confirmed that way.

Suspects are commits, never people, and the game only reads your repo.

```
./cases.py find REPO     # list cases (spoilers!)
./cases.py score REPO    # check the method on a repo
python3 -m unittest      # run the tests
```

## License

[MIT](LICENSE)
