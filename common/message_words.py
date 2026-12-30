"""Word lists for comparing messages: colours, buildings, names of houses, and
words that show how a sender knows something.

They only help compare messages. Nothing here follows what a message asks for.
A Malayalam or Hindi reader should check every list.
"""

import re
from dataclasses import dataclass, field

from common.place_words import (
    base_forms,
    is_ignored,
    name_sound,
    position_of,
    split_position,
    types_of,
)
from common.reply_format import same_spelling
from common.sounds import sound_spelling

COLOURS = {
    "red": "red, chuvanna, ചുവന്ന, लाल",
    "yellow": "yellow, manja, മഞ്ഞ, पीला, पीले",
    "green": "green, pacha, പച്ച, हरा, हरे",
    "blue": "blue, neela, നീല, नीला, नीले",
    # Not the English word: by sound, "white" and "veedu" (house) are the same.
    "white": "vella, വെള്ള, सफेद",
}

# Buildings the map does not have. A plain house is handled apart, as "house".
BUILDINGS = {
    "tea shop": "tea shop, tea stall, chayakkada, ചായക്കട, चाय की दुकान",
    "shop": "shop, kada, കട, दुकान",
    "shed": "shed, ഷെഡ്, शेड",
    "flats": "flat, flats, apartment, ഫ്ലാറ്റ്",
    "mill": "mill, മിൽ, मिल",
    "bus": "bus, ബസ്, बस",
    "train": "train, ട്രെയിൻ, ट्रेन",
    "hotel": "hotel, ഹോട്ടൽ, होटल",
    "factory": "factory, ഫാക്ടറി, फैक्ट्री",
}
# There is rarely more than one of these beside the same landmark.
RARE_BUILDINGS = {"mill", "bus", "train", "hotel", "factory"}
HOUSE = "house, home, veedu, വീട്, veettil, വീട്ടിൽ, veettilum, veedinte, വീടിന്റെ, വീട്ടിലാണ്, घर"
# Said after a person's name: Varghese chettante veedu.
TITLES = (
    "chettan, chettante, ചേട്ടൻ, ചേട്ടന്റെ, ikka, ikkayude, ഇക്ക, ഇക്കയുടെ, chechi, chechiyude, "
    "ചേച്ചി, ചേച്ചിയുടെ, sir, uncle, aunty, mash, മാഷ്"
)
# Parts of a landmark's name, which say nothing about who lives nearby.
NAME_PARTS = (
    "st, govt, lp, up, hss, ksrtc, junction, north, south, east, west, old, new, big, small"
)

OTHER_KNOWN_WORDS = "rice, चावल, में, है, people, family, all, some"

# English letters are matched as whole words, other letters anywhere in the text.
PHRASES = {
    "hearsay": "heard, told me, someone said, forward, forwarded, fwd, share max, share fast, "
    "everyone share, please share, is it true, is this true, not sure if, kettu, kelkkunnu, "
    "sathyam aano, sathyamano, ellavarum share, കേട്ടു, കേൾക്കുന്നു, സത്യമാണോ, सुना, क्या यह सच",
    "at the place": "we, we are, us, here, i am at, i am on duty, i am also, "
    "i am standing, i am with, i work at, i own, njangal, ivide, ഞങ്ങൾ, ഇവിടെ, हम, यहाँ, यहां",
    "says it is not true": "fake, not true, untrue, rumour, rumor, false news, no one is stuck, "
    "nobody is stuck, no one is trapped, is intact, stop sharing, stop forwarding, "
    "everything is normal, vyajam, vyaja, വ്യാജ, झूठ, अफवाह",
    "some are left": "others are still, others still, still there, some are left, remaining, "
    "not everyone, baaki, ബാക്കി, बाकी",
    "takes back": "sorry, correction, counted, mistake, wrong, thettu, തെറ്റ, गलत",
    "another group": "another, other family, one more family, second family, different family, "
    "vere, വേറെ, മറ്റൊരു, दूसरा, दूसरे, दूसरी, एक और",
}


def _pattern(phrases):
    parts = []
    for phrase in phrases.split(","):
        phrase = same_spelling(phrase).casefold()
        parts.append(rf"\b{re.escape(phrase)}\b" if phrase.isascii() else re.escape(phrase))
    return re.compile("|".join(parts))


_PATTERNS = {meaning: _pattern(phrases) for meaning, phrases in PHRASES.items()}
_NOBODY = re.compile(
    r"\b(no|none|not a single) (\w+ )?(is|are|has|have) (stuck|trapped|sunk|missing)"
)


def says(meaning, text):
    """Whether a message uses one of the listed phrases, such as "I heard"."""
    text = same_spelling(text).casefold()
    if meaning == "says it is not true" and _NOBODY.search(text):
        return True
    return _PATTERNS[meaning].search(text) is not None


def _by_sound(table):
    return {
        sound_spelling(w): meaning for meaning, words in table.items() for w in words.split(",")
    }


_COLOURS = _by_sound(COLOURS)
_BUILDINGS = _by_sound(BUILDINGS)
_HOUSE = {sound_spelling(word) for word in HOUSE.split(",")}
_TITLES = {sound_spelling(word) for word in TITLES.split(",")}
_KNOWN = {sound_spelling(word) for word in OTHER_KNOWN_WORDS.split(",")}
_NAME_PARTS = {name_sound(word) for word in NAME_PARTS.split(",")}


def _forms(sound):
    """The word without Malayalam endings, also after a vowel: kadayude is kada."""
    forms = base_forms(sound)
    for ending in ("yut", "yil", "yum"):
        if sound.endswith(ending) and len(sound) - len(ending) >= 3:
            forms.append(sound.removesuffix(ending))
    return forms


def _look_up(table, words):
    *start, last = sound_spelling(words).split() or [""]
    for form in _forms(last):
        if meaning := table.get(" ".join([*start, form])):
            return meaning
    return None


@dataclass
class Details:
    """What the place words say beyond the landmark: "yellow house behind"."""

    colours: set = field(default_factory=set)
    buildings: set = field(default_factory=set)
    names: set = field(default_factory=set)  # of a house or its owner, by sound
    others: set = field(default_factory=set)  # words we cannot explain, by sound
    positions: set = field(default_factory=set)

    def __or__(self, other):
        return Details(*(getattr(self, part) | getattr(other, part) for part in vars(self)))


def alike(one, other):
    """The same name, allowing for a short Malayalam ending: Mathai, Mathaiyude."""
    one, other = one.replace("yi", "i"), other.replace("yi", "i")  # മത്തായി, Mathai
    short, long = sorted((one, other), key=len)
    return one == other or (
        len(short) >= 4 and long.startswith(short) and len(long) - len(short) <= 3
    )


def details_of(phrases, landmark_names=()):
    """Read the place words of one report. landmark_names are places already matched."""
    landmark_words = {word for name in landmark_names for word in name_sound(name).split()}
    found = Details()
    for phrase in phrases:
        words = re.findall(r"[^\s,;:.!?()\"/]+|[,;:!?()]", phrase)
        kinds = []  # what each word is, so that a name before "house" can be found
        place = 0
        while place < len(words):
            for length in range(min(3, len(words) - place), 0, -1):
                part = " ".join(words[place : place + length])
                kind = _kind(part, found, landmark_words)
                if kind:
                    break
            else:
                kind, length = ("name?", sound_spelling(words[place])), 1
            kinds.append(kind)
            place += length
        _find_names(kinds, found)
    return found


def _kind(part, found, landmark_words):
    """What a run of words is, or None. Adds colours and such to the details."""
    sound = sound_spelling(part)
    if not sound:
        return ("break", None)
    first, joined = split_position(part) if " " not in part else (sound, None)
    if types_of(part) or (joined and types_of(first)):
        if joined:
            found.positions.add(joined)
        return ("landmark", None)
    if position := position_of(part):
        found.positions.add(position)
        return ("break", None)
    if joined:
        found.positions.add(joined)
        sound = first
    if part.casefold() == "white":
        found.colours.add("white")
        return ("known", None)
    if sound in _HOUSE:
        found.buildings.add("house")
        return ("house", None)
    if sound in _TITLES:
        return ("title", None)
    if colour := _look_up(_COLOURS, sound):
        found.colours.add(colour)
        return ("known", None)
    if building := _look_up(_BUILDINGS, sound):
        found.buildings.add(building)
        return ("known", None)
    if " " in part:
        return None
    if part.casefold() == "of":
        return ("of", None)
    if sound in _KNOWN or name_sound(part) in _NAME_PARTS or is_ignored(part):
        return ("known", None)
    if sound.isdigit() or len(sound) < 3:
        return ("known", None)
    if any(alike(form, word) for form in _forms(sound) for word in landmark_words):
        return ("landmark", None)
    return None


def _find_names(kinds, found):
    """A word right before "house" (or after "house of") is a name; others are not sure."""
    names = set()
    for place, (kind, _) in enumerate(kinds):
        if kind != "house":
            continue
        before = place - 1
        while before >= 0 and kinds[before][0] == "title":
            before -= 1
        if before >= 0 and kinds[before][0] == "name?":
            names.add(before)
        if [k for k, _ in kinds[place + 1 : place + 3]] == ["of", "name?"]:
            names.add(place + 2)
    for place, (kind, sound) in enumerate(kinds):
        if kind == "name?" and sound:
            (found.names if place in names else found.others).add(sound)
