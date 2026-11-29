"""Builds app/batch/monitor_baseline.json (unlabelled-metric baselines, Bảng 5.55):

- train_vocab: words of Train after the model's Preprocessor (normalize, teencode, VnCoreNLP),
  lowercased - the vocabulary for oov_rate.
- oov_rate_test: share of Test words not in train_vocab (baseline of oov_rate).
- mean_length_train: mean syllables per Train review after normalisation (mean_length).

The prediction distribution on Test (prediction_psi) needs the real model: Khoa's
monitoring_baseline.json, configured by MONITORING_BASELINE_FILE.
"""

import csv
import json
from pathlib import Path

from aspectra_ml import Preprocessor
from aspectra_ml.preprocess.normalize import normalize

from app.batch.monitor import BASELINE_FILE


def _comments(path: Path) -> list[str]:
    with path.open(encoding="utf-8", newline="") as f:
        return [row["comment"] for row in csv.DictReader(f)]


def build(preprocessor: Preprocessor, visfd_dir: Path, out: Path = BASELINE_FILE) -> dict:
    train, test = _comments(visfd_dir / "Train.csv"), _comments(visfd_dir / "Test.csv")
    vocab: set[str] = set()
    syllables = 0
    for text in train:
        vocab.update(preprocessor.process(text).lower().split())
        syllables += len(normalize(text).split())
    test_words = [w for text in test for w in preprocessor.process(text).lower().split()]
    oov = sum(1 for w in test_words if w not in vocab)
    data = {
        "source": "UIT-ViSFD Train/Test, aspectra_ml Preprocessor (teencode v1, VnCoreNLP 1.2)",
        "oov_rate_test": oov / len(test_words),
        "mean_length_train": syllables / len(train),
        "train_vocab": sorted(vocab),
    }
    out.write_text(json.dumps(data, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    return {k: v for k, v in data.items() if k != "train_vocab"} | {"vocab_size": len(vocab)}
