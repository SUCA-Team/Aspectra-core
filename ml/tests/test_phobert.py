"""PhoBertPredictor against the ML team's own Dev predictions (19/12/2026, seed 42).

Same check as their verify_release.py: on the first 30 Dev comments the calibrated probabilities
match within 0.005, and the labels and below-tau flags are identical. Needs the model folder and
the reference file, which are not in git (large); the test is skipped when they are absent:
  ASPECTRA_MODEL_DIR (default ../models/phobert-base-v2-s42)
  ASPECTRA_MODEL_REFERENCE (default ../models/reference/GP2_dev_42.npz)
"""

import os
from pathlib import Path

import pytest

from aspectra_ml import ASPECT_ORDER, load_predictor
from aspectra_ml.preprocess.segmenter import default_vncorenlp_dir

# The `phobert` extra (torch, numpy) is not installed in CI: skip there.
pytest.importorskip("torch")
np = pytest.importorskip("numpy")
REPO = Path(__file__).resolve().parents[2]
MODEL_DIR = Path(os.environ.get("ASPECTRA_MODEL_DIR", REPO / "models/phobert-base-v2-s42"))
REFERENCE = Path(
    os.environ.get("ASPECTRA_MODEL_REFERENCE", REPO / "models/reference/GP2_dev_42.npz")
)
CLASS = {None: 0, "positive": 1, "negative": 2, "neutral": 3}
N = 30


@pytest.fixture(scope="module")
def predictor(segmenter):
    if not (MODEL_DIR / "model.safetensors").exists() or not REFERENCE.exists():
        pytest.skip("model folder or reference predictions not available")
    return load_predictor("phobert", MODEL_DIR, default_vncorenlp_dir())


@pytest.fixture(scope="module")
def reference():
    with np.load(REFERENCE, allow_pickle=False) as d:
        return {k: d[k][:N] for k in ("comment", "prob", "pred")}


def test_matches_ml_team_dev_predictions(predictor, reference):
    predictions = predictor.predict([str(t) for t in reference["comment"]])
    tau = predictor.params.tau
    for i, p in enumerate(predictions):
        ref_prob, ref_pred = reference["prob"][i], reference["pred"][i]
        classes = [CLASS[p.aspects[a].polarity] if a in p.aspects else 0 for a in ASPECT_ORDER]
        assert classes == list(ref_pred[:10]), i
        assert p.is_others == bool(ref_pred[10]), i
        for j, aspect in enumerate(ASPECT_ORDER):
            if aspect in p.aspects:
                a = p.aspects[aspect]
                assert a.confidence == pytest.approx(ref_prob[j].max(), abs=0.005), (i, aspect)
                assert a.below_tau == (ref_prob[j].max() < tau), (i, aspect)


def test_batch_and_single_agree(predictor, reference):
    """Padding inside a batch must not change the result."""
    texts = [str(t) for t in reference["comment"][:8]]
    batch = predictor.predict(texts)
    for text, b in zip(texts, batch, strict=True):
        assert predictor.predict([text])[0].aspects.keys() == b.aspects.keys()


def test_truncated_flag_and_words(predictor):
    long_text = "Pin trâu camera đẹp màn hình sáng. " * 40
    [p] = predictor.predict([long_text])
    assert p.truncated is True
    assert p.words and all(w == w.lower() for w in p.words)
    [short] = predictor.predict(["xin chào shop"])
    assert short.truncated is False
