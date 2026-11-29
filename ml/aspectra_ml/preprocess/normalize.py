"""Text normalization, report 5.2.6 step 2: NFC, tone-mark placement, glued punctuation.

Every step works on one sentence at a time and does not depend on corpus statistics.
"""

import re
import unicodedata

# Vietnamese tone marks as combining characters (after NFD).
_TONES = "̣̀́̃̉"  # huyền, sắc, ngã, hỏi, nặng
_MARKS = "̀-ͯ"  # any combining mark

# Old-style placement "hòa, khỏe, thủy" -> new style "hoà, khoẻ, thuỷ" in open syllables
# (nothing after the second vowel). VnCoreNLP's dictionary only has the new style.
# "qu" + y (e.g. "quý") is excluded: there "u" belongs to the consonant.
_OLD_STYLE = re.compile(
    rf"(?<![qQ])([oO])([{_TONES}])([aAeE])(?![\w{_MARKS}])"
    rf"|(?<![qQ])([uU])([{_TONES}])([yY])(?![\w{_MARKS}])"
)

# "pin.còn" -> "pin. còn", but keep decimals such as "6.3".
_GLUED_PUNCT = re.compile(r"([^\W\d_])([.,!?;:])(?=[^\W\d_])")


def _move_tone(m: re.Match[str]) -> str:
    if m.group(1):
        return m.group(1) + m.group(3) + m.group(2)
    return m.group(4) + m.group(6) + m.group(5)


def normalize_tone_placement(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return unicodedata.normalize("NFC", _OLD_STYLE.sub(_move_tone, decomposed))


def fix_glued_punct(text: str) -> str:
    return _GLUED_PUNCT.sub(r"\1\2 ", text)


def normalize(text: str) -> str:
    """NFC + collapse whitespace + tone placement + split glued punctuation."""
    text = " ".join(unicodedata.normalize("NFC", text).split())
    return fix_glued_punct(normalize_tone_placement(text))
