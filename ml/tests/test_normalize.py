import unicodedata

import pytest

from aspectra_ml.preprocess.normalize import fix_glued_punct, normalize, normalize_tone_placement


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("khỏe", "khoẻ"),
        ("hòa", "hoà"),
        ("họa", "hoạ"),
        ("xóa", "xoá"),
        ("tùy", "tuỳ"),
        ("thủy", "thuỷ"),
        ("Hòa", "Hoà"),
        ("máy khỏe, pin tốt", "máy khoẻ, pin tốt"),
    ],
)
def test_tone_moves_to_second_vowel_in_open_syllables(old, new):
    assert normalize_tone_placement(old) == new


@pytest.mark.parametrize("word", ["hoàn", "khoẻ", "quý", "toàn", "huyền", "tuyệt"])
def test_tone_placement_leaves_other_syllables(word):
    assert normalize_tone_placement(word) == word


def test_glued_punctuation_split_but_decimals_kept():
    # Same example as docs/research/do_tham_so/teencode.py
    assert fix_glued_punct("nhanh hết pin.còn tất cả đều ok, màn 6.3 inch") == (
        "nhanh hết pin. còn tất cả đều ok, màn 6.3 inch"
    )


def test_normalize_nfc_and_whitespace():
    decomposed = unicodedata.normalize("NFD", "  pin   khỏe\n")
    assert normalize(decomposed) == "pin khoẻ"
    assert unicodedata.is_normalized("NFC", normalize(decomposed))
