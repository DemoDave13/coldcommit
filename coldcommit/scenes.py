"""The words that set the mood.

One rule: a room's description only says things that are true of its commit, so
reading it closely is never a mistake. Everything else is just weather.
"""

import random

OPENINGS = [
    "Rain taps at the windows. The log lies open on the desk, and somebody has "
    "underlined one entry twice.",
    "The power went out an hour ago. By the light of one match, you read the note that "
    "brought you here.",
    "Fog has swallowed the drive. Nobody is leaving tonight, and nobody is saying why "
    "you were sent for.",
    "Snow covers every footprint outside. Whatever happened, the traces are all in here.",
    "The house is far too quiet. A single page has been pushed under your door.",
    "Thunder, a long way off. The housekeeper hands you a folded note and won't meet "
    "your eye.",
    "The grandfather clock has stopped. Pinned to its door is the reason you came.",
]
BUG_HERE = [
    "The flame gutters and turns blue.",
    "The flame bends, though there is no draught.",
    "Something skitters away from the light.",
    "The candlelight catches it at once.",
]
NO_BUG = [
    "The flame burns straight and still.",
    "Dust, silence, nothing more.",
    "The light finds only honest work.",
    "Every shadow here has an owner.",
]
LAST_CANDLE = "That was your last candle. From here on, you work in the dark."
LAST_SEARCH = "You've turned over all you can. The rest is thinking."
ESCAPED = [
    "Somewhere below, a garden door clicks shut.",
    "Behind you, very softly, somebody starts to laugh.",
    "By morning the real culprit is three valleys away.",
]


def _pick(choices, key):
    """The same key always picks the same line, so replays read the same."""
    return random.Random(key).choice(choices)


def opening(number):
    return _pick(OPENINGS, f"opening {number}")


def candle(here, number, room):
    return _pick(BUG_HERE if here else NO_BUG, f"candle {number} {room}")


def escaped(number):
    return _pick(ESCAPED, f"escaped {number}")


def describe(size, added, removed, files, tests, hour, weekend):
    """Two or three sentences about a commit, every one of them true.

    size counts lines of code; added and removed count every line.
    """
    if not size:
        place = "A painted door with no room behind it: no code changed here."
    elif size <= 3:
        place = "Barely a cupboard."
    elif size <= 20:
        place = "A small, tidy study."
    elif size <= 100:
        place = "A drawing room, with space to hide things."
    elif size <= 400:
        place = "A long gallery, most of it in shadow."
    else:
        place = "A vast hall. The far wall is out of sight."
    said = [place]
    if added + removed >= 5:
        if removed >= 4 * added:
            said.append("The shelves have been stripped.")
        elif added >= 4 * removed:
            said.append("The paint is still fresh.")
        else:
            said.append("The furniture has been moved around.")
    if files > 5:
        said.append("Doors lead off in every direction.")
    elif tests and size:
        said.append("There was a witness: tests changed here too.")
    if hour < 5:
        said.append("The clock stopped in the dead of night.")
    elif weekend:
        said.append("It was the weekend, and the house should have been empty.")
    return " ".join(said[:1] + said[1:][-2:])


def rating(candles, searches):
    """What they'll say about a solved case."""
    if candles:
        return "You didn't even need all your candles. They'll tell this one for years."
    if searches >= 3:
        return "Hardly a drawer opened. You have a nose for this."
    if searches:
        return "Neat work, with something left in hand."
    return "By a whisker, and with nothing left to spend. It still counts."
