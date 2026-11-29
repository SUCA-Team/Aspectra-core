"""The Backend reaches the shared ML package (stub until the real model, step 5b)."""

import shutil

import pytest

from app.core.predictor import get_predictor

pytestmark = pytest.mark.skipif(shutil.which("java") is None, reason="Java runtime not installed")


def test_stub_predictor_through_backend_settings():
    [p] = get_predictor().predict(["pin trâu nhưng màn hình tệ"])
    assert p.aspects["BATTERY"].polarity == "positive"
    assert p.aspects["SCREEN"].polarity == "negative"
