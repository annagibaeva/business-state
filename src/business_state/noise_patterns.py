"""Noise configuration — the one file to edit when calibrating the fixture
against real threads (starter document, Option B).

Rates are per-message probabilities. They are chosen, not measured, and that
is a limitation stated in the README.
"""

PATTERN_RATES: dict[str, float] = {
    "typo": 0.18,
    "lowercase_drop_punctuation": 0.30,
    "voice_note_run_on": 0.06,
    "missing_referent": 0.05,
    "multi_intent_merge": 0.04,
    "image_only": 0.03,
    "trailing_filler": 0.12,
    #: Applied only to seller-authored messages. See `noise._apply_staff_register`.
    "staff_register": 0.22,
}

TYPO_MAP: dict[str, list[str]] = {
    "kurti": ["kurthi", "kurtii", "kurta", "kurtii "],
    "saree": ["sari", "sarree"],
    "palazzo": ["palazo", "palaazo"],
    "chahiye": ["chaiye", "chahiyee"],
    "bhej": ["bej", "bhejj"],
    "size": ["siz", "sizee"],
    "black": ["blak", "balck"],
    "available": ["avilable", "availabe"],
}

VOICE_FILLERS = [
    "haan to",
    "matlab",
    "wo kya hai na",
    "ek minute",
    "nahi nahi",
]

MISSING_REFERENT = [
    "same as before",
    "wo wala hi",
    "this one",
    "jo pichli baar liya tha",
]

TRAILING_FILLER = [" ji", " na", " please", " ok", " 🙏", ""]

#: Staff speaking on the owner's behalf, from the owner's number.
STAFF_PREFIXES = [
    "madam ne bola",
    "didi bol rahi thi",
    "owner ne kaha",
    "maine abhi dekha",
    "bhabhi ji ne batAya",
]

#: Staff hedging an observation they are not certain of. The number is never
#: changed — only the confidence in the voice — so the label stays valid.
STAFF_HEDGES = [
    "lagta hai",
    "shayad",
    "I think",
    "abhi dekha tha to",
    "confirm karke batati hun par",
]
