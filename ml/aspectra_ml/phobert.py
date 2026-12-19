"""PhoBertPredictor: the fine-tuned PhoBERT-base-v2 model (report 5.3.6), loaded from a model folder
(ml/MODEL_FORMAT.md). Needs the `phobert` extra (torch, transformers, safetensors).

The network is the one used in training (ML team, train.py, 19/12/2026): the encoder's first-token
hidden state goes through a linear head of 41 outputs. The first 40 are 10 aspects x 4 classes in
`aspect_order` (0 not mentioned, 1 positive, 2 negative, 3 neutral); softmax(logits / T) gives the
calibrated probabilities. The last output is OTHERS: sigmoid > others_threshold. Weights are stored
as `encoder.*` (the PhoBERT encoder, pooler included but unused) plus `head.weight` [41, 768] and
`head.bias` [41].

Text goes through the same Preprocessor.process as in training, without lowercasing: PhoBERT's
vocabulary is case-sensitive and training fed the processed text as is.
"""

from pathlib import Path

import torch
from safetensors.torch import load_file
from transformers import AutoConfig, AutoModel, AutoTokenizer

from aspectra_ml.aspects import ASPECT_ORDER
from aspectra_ml.model_format import TEENCODE_FILE, ModelFormatError, ModelParams
from aspectra_ml.predictor import AcsaPredictor, AspectPrediction, Polarity, Prediction
from aspectra_ml.preprocess.preprocessor import Preprocessor
from aspectra_ml.preprocess.segmenter import WordSegmenter
from aspectra_ml.preprocess.teencode import TeencodeDictionary

WEIGHTS_FILE = "model.safetensors"
HEAD_OUTPUTS = 4 * len(ASPECT_ORDER) + 1
CLASSES: tuple[Polarity | None, ...] = (None, "positive", "negative", "neutral")
BATCH_SIZE = 16


class _Network(torch.nn.Module):
    """Same modules and names as training, so the state dict loads with strict=True."""

    def __init__(self, encoder: torch.nn.Module, hidden_size: int) -> None:
        super().__init__()
        self.encoder = encoder
        self.dropout = torch.nn.Dropout(0.1)  # inactive in eval mode; kept for the layout
        self.head = torch.nn.Linear(hidden_size, HEAD_OUTPUTS)

    def forward(self, ids: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
        h = self.encoder(input_ids=ids, attention_mask=mask).last_hidden_state[:, 0]
        return self.head(self.dropout(h))


class PhoBertPredictor(AcsaPredictor):
    def __init__(self, model_dir: Path, segmenter: WordSegmenter) -> None:
        params = ModelParams.from_folder(model_dir)
        teencode = TeencodeDictionary.from_file(model_dir / TEENCODE_FILE)
        if teencode.version != params.teencode_version:
            raise ModelFormatError(
                f"teencode.json is {teencode.version!r}, params.json says "
                f"{params.teencode_version!r}"
            )
        super().__init__(Preprocessor(segmenter, teencode), params.tau, params.max_seq_length)
        self.params = params
        # Slow tokenizer, as in training (PhoBERT's BPE on word-segmented text).
        self.tokenizer = AutoTokenizer.from_pretrained(
            model_dir, use_fast=False, local_files_only=True
        )
        config = AutoConfig.from_pretrained(model_dir, local_files_only=True)
        self.net = _Network(AutoModel.from_config(config), config.hidden_size)
        state = load_file(model_dir / WEIGHTS_FILE)
        if state["head.weight"].shape != (HEAD_OUTPUTS, config.hidden_size):
            raise ModelFormatError(
                f"head.weight is {tuple(state['head.weight'].shape)}, expected "
                f"({HEAD_OUTPUTS}, {config.hidden_size})"
            )
        self.net.load_state_dict(state, strict=True)
        self.net.eval()

    def predict(self, texts: list[str]) -> list[Prediction]:
        out: list[Prediction] = []
        for start in range(0, len(texts), BATCH_SIZE):
            out += self._predict_batch(texts[start : start + BATCH_SIZE])
        return out

    @torch.inference_mode()
    def _predict_batch(self, texts: list[str]) -> list[Prediction]:
        docs = [self.preprocessor.process(t) for t in texts]
        limit = self.params.max_seq_length
        # Truncation flag: the text is longer than the model sees (report 5.3.6).
        full_lengths = [len(ids) for ids in self.tokenizer(docs)["input_ids"]]
        batch = self.tokenizer(
            docs, truncation=True, max_length=limit, padding=True, return_tensors="pt"
        )
        raw = self.net(batch["input_ids"], batch["attention_mask"]).float()
        probs = (raw[:, :40].view(-1, len(ASPECT_ORDER), 4) / self.params.temperature).softmax(-1)
        others = raw[:, 40].sigmoid()
        confidence, classes = probs.max(-1)
        results = []
        for i, doc in enumerate(docs):
            aspects = {}
            for j, aspect in enumerate(ASPECT_ORDER):
                polarity = CLASSES[int(classes[i, j])]
                if polarity is None:
                    continue
                c = float(confidence[i, j])
                aspects[aspect] = AspectPrediction(polarity, c, c < self.params.tau)
            results.append(
                Prediction(
                    aspects=aspects,
                    is_others=bool(others[i] > self.params.others_threshold),
                    truncated=full_lengths[i] > limit,
                    words=tuple(doc.lower().split()),
                )
            )
        return results
