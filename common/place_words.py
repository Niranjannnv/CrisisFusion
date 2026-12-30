"""Words that help find a place in a message: kinds of places, words like
"behind", and names that are written in very different ways.

To add a word, add it to a list below in any spelling. Close spellings need no
entry of their own, because words are compared by sound. A Malayalam or Hindi
reader should check every new word.
"""

import re

from common.sounds import sound_spelling

# The word people use, and the kinds of place on the map it can mean.
TYPE_WORDS = {
    ("bridge",): "bridge, palam, പാലം, पुल",
    ("temple",): "temple, kshethram, ക്ഷേത്രം, ambalam, അമ്പലം, kovil, കോവിൽ, ടെമ്പിൾ, mandir, मंदिर",
    ("church",): "church, ചർച്ച്, चर्च, chapel, cathedral",
    # People say palli for both, so the matcher must consider both.
    ("church", "mosque"): "palli, പള്ളി",
    ("mosque",): "mosque, masjid, മസ്ജിദ്, मस्जिद",
    ("school",): "school, സ്കൂൾ, स्कूल, pallikkoodam, പള്ളിക്കൂടം, vidyalayam, വിദ്യാലയം, "
    "college, കോളേജ്",
    ("hospital",): "hospital, ഹോസ്പിറ്റൽ, aashupathri, ആശുപത്രി, अस्पताल, clinic, ക്ലിനിക്, "
    "medical college, മെഡിക്കൽ കോളേജ്, medical college hospital, "
    "health centre, health center",
    ("post_office",): "post office, പോസ്റ്റ് ഓഫീസ്, thapal office, തപാൽ ഓഫീസ്, डाकघर",
    ("jetty",): "jetty, ജെട്ടി, boat jetty, ബോട്ട് ജെട്ടി, ferry, ഫെറി, kadavu, കടവ്",
    ("railway_station",): "railway station, റെയിൽവേ സ്റ്റേഷൻ, रेलवे स्टेशन, train station",
    ("bus_station",): "bus stand, ബസ് സ്റ്റാൻഡ്, ബസ് സ്റ്റാന്റ്, बस स्टैंड, bus station, "
    "ബസ് സ്റ്റേഷൻ, bus depot",
    ("market",): "market, മാർക്കറ്റ്, chantha, ചന്ത, bazaar, ബസാർ, बाज़ार",
    ("hostel",): "hostel, ഹോസ്റ്റൽ, हॉस्टल",
    ("beach",): "beach, ബീച്ച്, kadappuram, കടപ്പുറം",
    ("dam",): "dam, ഡാം, bund, ബണ്ട്, बांध",
}

# Where people are, compared with the landmark. This never moves the point.
POSITION_WORDS = {
    "near": "near, close to, aduthu, അടുത്ത്, sameepam, സമീപം, ke paas, के पास",
    "next to": "next to, beside, thottaduthu, തൊട്ടടുത്ത്",
    "behind": "behind, purakil, പുറകിൽ, pinnil, പിന്നിൽ, ke peeche, के पीछे",
    "opposite": "opposite, across from, ethire, എതിരെ, ethirvasham, എതിർവശം, "
    "ethirvashathu, എതിർവശത്ത്",
    "in front of": "in front of, munnil, മുന്നിൽ, munpil, മുൻപിൽ, ke saamne, के सामने",
    "between": "between, idayil, ഇടയിൽ, ke beech, के बीच",
    "inside": "inside, ullil, ഉള്ളിൽ, akathu, അകത്ത്",
}

# Common words that are never the name of a place on the map.
IGNORED_WORDS = (
    "the, a, of, in, at, on, is, and, that, this, our, my, "
    "house, home, veedu, വീട്, veettil, വീട്ടിൽ, veettilum, veedinte, വീടിന്റെ, घर, "
    "shop, kada, കട, chayakkada, ചായക്കട, tea, shed, ഷെഡ്, शेड, "
    "red, chuvanna, ചുവന്ന, yellow, manja, മഞ്ഞ, green, pacha, പച്ച, blue, neela, നീല, "
    "white, vella, വെള്ള, ulla, ഉള്ള, relief, camp, ക്യാമ്പ്, शिविर"
)

# One name written in ways that do not sound alike. The first is used for comparing.
SAME_NAMES = (
    "Mankombu, Moncompu, Mancombu",
    "Alappuzha, ആലപ്പുഴ, Alleppey",
    "Cherthala, ചേർത്തല, Shertallai",
    "St, Saint, സെന്റ്",
    "George, ജോർജ്, ജോർജ്ജ്",
    "Mary, Marys, മേരി, മേരീസ്",
    "Bhagavathi, ഭഗവതി, Devi, ദേവി",
    "Govt, Government, ഗവൺമെന്റ്, ഗവ, sarkar, സർക്കാർ",
    "LP, L P, Lower Primary, എൽപി, എൽ പി",
    "UP, U P, Upper Primary, യുപി, യു പി",
    "HSS, Higher Secondary School, എച്ച്എസ്എസ്, High School",
    "KSRTC, Kerala State Road Transport Corporation, കെഎസ്ആർടിസി, കെ എസ് ആർ ടി സി",
    "junction, ജംഗ്ഷൻ, kavala, കവല",
    "north, vadakku, വടക്ക്",
    "south, thekku, തെക്ക്",
    "east, kizhakku, കിഴക്ക്",
    "west, padinjaru, പടിഞ്ഞാറ്",
)

# Towns outside Alappuzha district. If a message names one of these and no village
# inside the district, nothing on our map can be right.
OUTSIDE_TOWNS = (
    "Kottayam, കോട്ടയം, Changanassery, ചങ്ങനാശ്ശേരി, Thiruvalla, തിരുവല്ല, "
    "Pathanamthitta, പത്തനംതിട്ട, Kollam, കൊല്ലം, Kochi, കൊച്ചി, Ernakulam, എറണാകുളം, "
    "Idukki, ഇടുക്കി, Thrissur, തൃശ്ശൂർ, Thiruvananthapuram, തിരുവനന്തപുരം, Trivandrum, "
    "Vaikom, വൈക്കം, Kumarakom, കുമരകം, Pandalam, പന്തളം, Aluva, ആലുവ, Wayanad, വയനാട്"
)

# Malayalam adds these to the end of a word, such as schoolinte (of the school)
# and schoolil (at the school). They are written here by sound.
ENDINGS = ("int", "nt", "il", "in", "ut", "ik", "k", "at", "ula", "um")
SHORTEST_WORD = 3


def _by_sound(table):
    return {
        sound_spelling(word): meaning for meaning, words in table.items() for word in words.split(",")
    }


_TYPES = _by_sound(TYPE_WORDS)
_POSITIONS = _by_sound(POSITION_WORDS)
# The position words that Malayalam joins to the word before.
_JOINED = {
    sound_spelling(word): position_word
    for word, position_word in {
        "aduthu": "near",
        "thottaduthu": "next to",
        "ethire": "opposite",
        "ethirvashathu": "opposite",
    }.items()
}
_IGNORED = {sound_spelling(word) for word in IGNORED_WORDS.split(",")}
_SAME = {
    sound: sounds[0]
    for sounds in ([sound_spelling(name) for name in names.split(",")] for names in SAME_NAMES)
    for sound in sounds
}
_LONGEST = max(len(sound.split()) for sound in _SAME)


def name_sound(name):
    """The sound of a name, with "Government" and "Govt" and such made the same."""
    words = re.sub(r"\bsri *", "", sound_spelling(name)).split()  # Sree is only a title
    found, place = [], 0
    while place < len(words):
        for length in range(_LONGEST, 0, -1):  # the longest match wins
            sound = " ".join(words[place : place + length])
            if sound in _SAME or length == 1:
                found.append(_SAME.get(sound, sound))
                place += length
                break
    return " ".join(found)


def _without_ending(sound):
    for ending in ENDINGS:
        stem = sound.removesuffix(ending)
        if ending == "ut" and stem[-1:] not in tuple("aiu"):  # palliyude, but not Palamoodu
            continue
        if stem != sound and len(stem) >= SHORTEST_WORD:
            yield stem
            if stem.endswith("at"):  # palathinte, palam
                yield stem[:-2] + "am"
    if sound.endswith("il") and len(sound) > SHORTEST_WORD:  # palliyil, palli
        yield sound[:-1]


def base_forms(sound):
    """The word itself, then what it could be without one or two Malayalam endings.

    Several answers are normal: the "il" in "Ponmelil" is part of the name.
    """
    forms = [sound]
    for form in _without_ending(sound):
        forms += [form, *_without_ending(form)]
    return list(dict.fromkeys(forms))


def _look_up(table, words):
    """Find the words in a list, allowing for an ending on the last one."""
    *start, last = sound_spelling(words).split() or [""]
    for form in base_forms(last):
        meaning = table.get(" ".join([*start, form]))
        if meaning:
            return meaning
    return None


def types_of(words):
    """What kinds of place the words can mean, such as ("church", "mosque")."""
    return _look_up(_TYPES, words) or ()


def position_of(words):
    """ "behind" for purakil, പുറകിൽ and so on, or None."""
    return _look_up(_POSITIONS, words)


def name_without_type(name):
    """The sound of a map name without its kind: "St George Church" is "st keork"."""
    words, kept, place = name.split(), [], 0
    while place < len(words):
        length = next((n for n in (2, 1) if types_of(" ".join(words[place : place + n]))), 0)
        if not length:
            kept.append(words[place])
        place += length or 1
    return name_sound(" ".join(kept))


def is_ignored(word):
    return sound_spelling(word) in _IGNORED


def split_position(word):
    """Malayalam can join two words: palathinaduthulla is "near the bridge".

    Returns the first part by sound and the position, or the whole word and None.
    """
    sound = sound_spelling(word)
    for form in base_forms(sound):
        for joined, position in sorted(_JOINED.items(), key=lambda item: -len(item[0])):
            first = form.removesuffix(joined)
            # The first word then ends in -in or -k. Names like Karakkad do not count.
            if first != form and first.endswith(("in", "k")) and len(first) > SHORTEST_WORD:
                return first, position
    return sound, None
