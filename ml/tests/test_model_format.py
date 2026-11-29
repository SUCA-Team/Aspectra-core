import json

import pytest

from aspectra_ml.aspects import ASPECT_ORDER
from aspectra_ml.model_format import ModelFormatError, ModelParams

VALID = {
    "format_version": 1,
    "encoder": "vinai/phobert-base-v2",
    "aspect_order": list(ASPECT_ORDER),
    "temperature": 0.5936,
    "tau": 0.80,
    "others_threshold": 0.39,
    "max_seq_length": 160,
    "teencode_version": "v1",
}


def test_valid_params():
    p = ModelParams.from_dict(VALID)
    assert p.temperature == 0.5936 and p.aspect_order == ASPECT_ORDER


def test_different_aspect_order_is_refused():
    swapped = list(ASPECT_ORDER)
    swapped[0], swapped[1] = swapped[1], swapped[0]
    with pytest.raises(ModelFormatError, match="aspect_order"):
        ModelParams.from_dict({**VALID, "aspect_order": swapped})


@pytest.mark.parametrize(
    ("key", "value"),
    [("temperature", 0), ("tau", 1.2), ("others_threshold", -0.1), ("format_version", 2)],
)
def test_out_of_range_is_refused(key, value):
    with pytest.raises(ModelFormatError):
        ModelParams.from_dict({**VALID, key: value})


def test_missing_key_is_refused():
    data = dict(VALID)
    del data["tau"]
    with pytest.raises(ModelFormatError, match="tau"):
        ModelParams.from_dict(data)


def test_folder_needs_teencode_file(tmp_path):
    (tmp_path / "params.json").write_text(json.dumps(VALID))
    with pytest.raises(ModelFormatError, match="teencode.json"):
        ModelParams.from_folder(tmp_path)
    (tmp_path / "teencode.json").write_text("{}")
    assert ModelParams.from_folder(tmp_path).tau == 0.80
