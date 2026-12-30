import json
import re

import pytest

from common.sounds import sound_spelling
from workers.map_data import MAP_FILE


@pytest.mark.parametrize(
    "spellings",
    [
        ("Thakazhi", "Thakazhy", "തകഴി"),
        ("Nedumudy", "Nedumudi", "നെടുമുടി"),
        ("Kidangara", "കിടങ്ങറ", "किडंगरा"),
        ("Pulincunnu", "Pullincunoo", "Pulinkunnu", "പുളിങ്കുന്ന്"),
        ("Chengannur", "Chengannoor", "ചെങ്ങന്നൂർ", "चेंगन्नूर"),
        ("Edathua", "Edathwa", "എടത്വ", "എടത്വാ"),
        ("Thanneermukkom", "Thannirmukkam", "തണ്ണീർമുക്കം"),
        ("Mankombu", "മങ്കൊമ്പ്"),
        ("St. Mary's", "St Mary", "ST MARY’S"),
        ("Kshethram", "kshetram", "ക്ഷേത്രം"),
    ],
)
def test_spellings_of_one_name_sound_the_same(spellings):
    assert len({sound_spelling(spelling) for spelling in spellings}) == 1


def test_old_and_new_ways_of_typing_malayalam_sound_the_same():
    assert sound_spelling("ചെങ്ങന്നൂര്‍") == sound_spelling("ചെങ്ങന്നൂർ")


@pytest.mark.parametrize(
    "one, other",
    [("Muttar", "Mannar"), ("Muttar", "Muttom"), ("Kavalam", "Kalavoor"), ("Haripad", "Karipad")],
)
def test_different_names_stay_different(one, other):
    assert sound_spelling(one) != sound_spelling(other)


def test_two_villages_can_sound_the_same():
    # A known cost of comparing by sound. The matcher has to keep both.
    assert sound_spelling("Vathikadu") == sound_spelling("Vadikad")


@pytest.mark.parametrize("text", ["", "  ", "!?", "அம்பலப்புழா", "هاريباد"])
def test_text_it_cannot_read_gives_nothing(text):
    assert sound_spelling(text) == ""


def test_most_villages_sound_the_same_in_both_languages():
    places = json.loads(MAP_FILE.read_text(encoding="utf-8"))["places"]
    pairs = [
        (place["names"]["name"], place["names"]["name:ml"])
        for place in places
        if place["type"] == "village"
        and re.match("[A-Za-z]", place["names"].get("name", ""))
        and re.search("[\u0d00-\u0d7f]", place["names"].get("name:ml", ""))
    ]
    same = sum(sound_spelling(english) == sound_spelling(malayalam) for english, malayalam in pairs)
    assert len(pairs) > 500
    assert same / len(pairs) > 0.88
