import pytest

from aspectra_ml import load_predictor
from aspectra_ml.aspects import ASPECT_ORDER


@pytest.fixture(scope="module")
def stub(segmenter):
    return load_predictor("stub")


def test_shape_and_ranges(stub):
    [p] = stub.predict(["Pin trâu, camera chụp đẹp nhưng màn hình hơi tệ"])
    assert set(p.aspects) <= set(ASPECT_ORDER)
    assert {"BATTERY", "CAMERA", "SCREEN"} <= set(p.aspects)
    for a in p.aspects.values():
        assert 0.0 <= a.confidence <= 1.0
        assert a.below_tau == (a.confidence < stub.tau)
    assert p.aspects["BATTERY"].polarity == "positive"
    assert p.aspects["SCREEN"].polarity == "negative"


def test_negation_flips_polarity(stub):
    [p] = stub.predict(["pin ko tốt"])
    assert p.aspects["BATTERY"].polarity == "negative"


def test_deterministic(stub):
    text = "Máy chơi game mượt, giá hơi đắt"
    assert stub.predict([text]) == stub.predict([text])


def test_no_aspect_means_others(stub):
    [p] = stub.predict(["hôm nay trời mưa"])
    assert p.aspects == {} and p.is_others


def test_truncated_flag(stub):
    [p] = stub.predict(["pin tốt " * 100])
    assert p.truncated


def test_unknown_kind(segmenter):
    with pytest.raises(ValueError, match="unknown predictor"):
        load_predictor("gpt")


def test_tc17_tc20_examples(stub):
    [p] = stub.predict(["pin trâu, camera chụp mờ"])
    assert p.aspects["BATTERY"].polarity == "positive"
    assert p.aspects["CAMERA"].polarity == "negative"
    [q] = stub.predict(["xin chào shop"])
    assert q.aspects == {}


def test_prediction_carries_segmented_words(stub):
    [p] = stub.predict(["Màn hình đẹp"])
    assert p.words == ("màn_hình", "đẹp")
