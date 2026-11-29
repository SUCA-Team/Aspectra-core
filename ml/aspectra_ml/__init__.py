"""Aspectra ACSA package, shared by training (ML team) and serving (Backend)."""

from pathlib import Path

from aspectra_ml.aspects import ASPECT_ORDER
from aspectra_ml.model_format import ModelFormatError, ModelParams
from aspectra_ml.predictor import AcsaPredictor, AspectPrediction, Prediction, StubPredictor
from aspectra_ml.preprocess.preprocessor import Preprocessor
from aspectra_ml.preprocess.segmenter import WordSegmenter
from aspectra_ml.preprocess.teencode import TeencodeDictionary

__all__ = [
    "ASPECT_ORDER",
    "AcsaPredictor",
    "AspectPrediction",
    "ModelFormatError",
    "ModelParams",
    "Prediction",
    "Preprocessor",
    "StubPredictor",
    "TeencodeDictionary",
    "WordSegmenter",
    "load_predictor",
]

# Stub defaults = first deployed model version (DACN_03 mục 23), so the UI behaves alike.
STUB_TAU = 0.80
STUB_MAX_SEQ_LENGTH = 160


def load_predictor(
    kind: str, model_dir: Path | None = None, vncorenlp_dir: Path | None = None
) -> AcsaPredictor:
    """kind = "stub" | "phobert". The PhoBERT predictor is added in step 5b."""
    segmenter = WordSegmenter(vncorenlp_dir)
    if kind == "stub":
        preprocessor = Preprocessor(segmenter, TeencodeDictionary.packaged("v1"))
        return StubPredictor(preprocessor, tau=STUB_TAU, max_seq_length=STUB_MAX_SEQ_LENGTH)
    if kind == "phobert":
        if model_dir is None:
            raise ModelFormatError("model_dir is required for the phobert predictor")
        ModelParams.from_folder(model_dir)  # validate the contract before anything heavy
        raise NotImplementedError("PhoBertPredictor arrives in step 5b (needs the model folder)")
    raise ValueError(f"unknown predictor kind {kind!r} (expected 'stub' or 'phobert')")
