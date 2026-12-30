"""Writes a name by its sound, so the same name matches in any spelling.

"തകഴി", "Thakazhi" and "Thakazhy" all become "takayi". The result is only for
comparing. It is not correct English or Malayalam, and it is never shown to
anyone as the place's name.
"""

import re

from common.reply_format import same_spelling

MALAYALAM = {
    # Consonants. Each is followed by "a" unless a vowel sign or ് comes next.
    **dict(zip("കഖഗഘങചഛജഝഞ", "k k g g ng ch ch j j nj".split())),
    **dict(zip("ടഠഡഢണതഥദധന", "t t d d n t t d d n".split())),
    **dict(zip("പഫബഭമയരറലളഴവശഷസഹ", "p p b b m y r r l l zh v sh sh s h".split())),
}
HINDI = {
    **dict(zip("कखगघङचछजझञ", "k k g g ng ch ch j j nj".split())),
    **dict(zip("टठडढणतथदधन", "t t d d n t t d d n".split())),
    **dict(zip("पफबभमयरलळवशषसह", "p p b b m y r l l v sh sh s h".split())),
}
CONSONANTS = MALAYALAM | HINDI
VOWEL_SIGNS = {
    **dict(zip("ാിീുൂൃെേൈൊോൌൗ", "a i i u u ri e e ai o o au au".split())),
    **dict(zip("ािीुूृेैोौॉॅ", "a i i u u ri e ai o au o e".split())),
}
OTHER_LETTERS = {
    **dict(zip("അആഇഈഉഊഋഎഏഐഒഓഔ", "a a i i u u ri e e ai o o au".split())),
    **dict(zip("अआइईउऊऋएऐओऔऑ", "a a i i u u ri e ai o au o".split())),
    **dict(zip("ൺൻർൽൾൿ", "n n r l l k".split())),
    **dict(zip("ംंँ", "m n n".split())),
}
NO_VOWEL = "്्"
IGNORED_MARKS = "ഃः़\u200c\u200d"

# Applied in this order, each to the whole word.
LEVEL_OUT = [
    (r"['’`]s\b", ""),  # St Mary's, St Mary
    (r"['’`]", ""),
    (r"[^a-z0-9]+", " "),
    # Vowels, and "y" or "zh" where it sounds like one
    (r"aa+", "a"),
    (r"ee+|ii+", "i"),
    (r"oo+|uu+", "u"),
    (r"oa", "o"),
    (r"\be", "i"),  # Edanad, ഇടനാട്
    (r"(?<=[bcdfghjklmnpqrstvwxz])y\b", "i"),  # Thakazhy, Thakazhi
    (r"(?<=[bcdfghjklmnpqrstvwxz])y(?=[bcdfghjklmnpqrstvwxz])", "ai"),  # Thycattu, Thaikattu
    (r"zh", "y"),
    (r"(?<=i)y(?=[aeiou])", ""),  # Veliyanadu, Velianadu
    # Letters with one sound
    (r"sch", "sk"),
    (r"chr", "kr"),
    (r"t?ch|j", "ç"),
    (r"x", "ks"),
    (r"c(?=[eiy])", "s"),
    (r"[cqg]", "k"),
    (r"w", "v"),
    (r"d", "t"),
    (r"b|f", "p"),
    (r"(?<=[a-zç])h", ""),  # th, dh, bh, sh; an "h" that starts a word stays
    (r"sç", "sk"),
    # Groups
    (r"(.)\1+", r"\1"),
    (r"(n[kç])\1+", r"\1"),  # ങ്ങ and ഞ്ഞ
    (r"y(?=k)", ""),  # Vadaykkal, Vadakkal
    (r"n(?=p)", "m"),
    (r"m(?=[ktç])", "n"),
    (r"u(?=[aeio])", "v"),  # Edathua, Edathwa
    # Word ends
    (r"om\b", "am"),  # Thanneermukkom, Thanneermukkam
    (r"(?<=[çkptnmlrsvy])[ue]\b", ""),  # Mankombu, മങ്കൊമ്പ്; office, ഓഫീസ്
    (r"ç", "ch"),
]


def to_english_letters(text):
    """Malayalam and Hindi letters become English ones. The rest is unchanged."""
    # Two letter pairs that are not said the way they are written.
    text = text.replace("റ്റ", "ട്ട").replace("ന്റ", "ന്ട").replace("ൻറ", "ന്ട")
    letters = []
    for place, letter in enumerate(text):
        if letter in CONSONANTS:
            letters.append(CONSONANTS[letter])
            following = text[place + 1 : place + 2]
            if following == "़":  # the Hindi dot
                following = text[place + 2 : place + 3]
            # Hindi drops the last "a": पुल is pul, not pula.
            hindi_word_end = letter in HINDI and not re.match(r"[\u0900-\u097f]", following)
            if following not in (*VOWEL_SIGNS, *NO_VOWEL) and not hindi_word_end:
                letters.append("a")
        elif letter not in NO_VOWEL + IGNORED_MARKS:
            letters.append(VOWEL_SIGNS.get(letter) or OTHER_LETTERS.get(letter) or letter)
    return "".join(letters)


def sound_spelling(text):
    """The sound of a name, or "" if it has no English, Malayalam or Hindi letters."""
    text = to_english_letters(same_spelling(text)).casefold()
    for pattern, replacement in LEVEL_OUT:
        text = re.sub(pattern, replacement, text)
    return " ".join(text.split())
