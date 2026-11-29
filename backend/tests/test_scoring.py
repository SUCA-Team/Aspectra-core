"""ScoringService. Acceptance: TC-11; Bảng 5.47 (Pin), Bảng 5.48 (Hiệu năng, Nhóm A)."""

import pytest

from app.models.enums import AnomalyFlag
from app.services.scoring import enough_data, iqr_flags, smoothed, tukey_fences

P_BATTERY = 0.5624  # Train positive rate, Pin
P_NEG_PERFORMANCE = 0.3613  # Train negative rate, Hiệu năng
C = 8


@pytest.mark.parametrize(
    ("n_pos", "n_total", "expected"),
    [(0, 0, 56.2), (1, 1, 61.1), (19, 20, 83.9), (95, 100, 92.1), (282, 500, 56.4)],
)
def test_tc11_smoothed_battery(n_pos, n_total, expected):
    assert abs(smoothed(n_pos, n_total, P_BATTERY, C) * 100 - expected) <= 0.1


def test_display_threshold_is_c():
    assert not enough_data(7, C) and enough_data(8, C)


# Bảng 5.48: (lượt nhắc hiệu năng, lượt chê) -> điểm chê đã làm mịn, kết luận
TABLE_5_48 = {
    "Samsung Galaxy A50": (0, 0, 36.1, AnomalyFlag.NONE),  # dưới 8 lượt: không xét
    "Samsung Galaxy A50s": (16, 7, 41.2, AnomalyFlag.NONE),
    "Samsung Galaxy A51": (29, 15, 48.4, AnomalyFlag.NONE),
    "Samsung Galaxy A70": (32, 16, 47.2, AnomalyFlag.NONE),
    "Samsung Galaxy A71": (10, 4, 38.3, AnomalyFlag.NONE),
    "Vsmart Joy 3": (17, 9, 47.6, AnomalyFlag.NONE),
    "Xiaomi Redmi Note 9S": (13, 4, 32.8, AnomalyFlag.NONE),
    "iPhone 7 Plus": (34, 0, 6.9, AnomalyFlag.LOW_NEGATIVE),  # tốt bất thường
}


def test_table_5_48_negative_scores_and_flags():
    neg = {
        k: smoothed(n_neg, n, P_NEG_PERFORMANCE, C) for k, (n, n_neg, _, _) in TABLE_5_48.items()
    }
    for k, (_, _, expected, _) in TABLE_5_48.items():
        assert abs(neg[k] * 100 - expected) <= 0.1, k
    totals = {k: n for k, (n, _, _, _) in TABLE_5_48.items()}
    flags = iqr_flags(neg, totals, C)
    assert flags == {k: flag for k, (_, _, _, flag) in TABLE_5_48.items()}

    eligible = [v for k, v in neg.items() if totals[k] >= C]
    fences = tukey_fences(eligible)
    assert round(fences.q1 * 100, 1) == 35.5 and round(fences.q3 * 100, 1) == 47.4
    assert round(fences.lower * 100, 1) == 17.8 and round(fences.upper * 100, 1) == 65.2


def test_high_negative_flag_and_too_few_products():
    neg = {"a": 0.30, "b": 0.32, "c": 0.31, "d": 0.33, "e": 0.90}
    totals = dict.fromkeys(neg, 20)
    assert iqr_flags(neg, totals, C)["e"] is AnomalyFlag.HIGH_NEGATIVE
    assert iqr_flags({"a": 0.9}, {"a": 50}, C) == {"a": AnomalyFlag.NONE}
