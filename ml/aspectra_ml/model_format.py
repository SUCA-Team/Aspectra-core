"""Model folder contract (see ml/MODEL_FORMAT.md). One folder per model version in the model volume.

Loading validates params.json against this codebase, so a model trained with a different aspect
order or preprocessing cannot be served by mistake.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from aspectra_ml.aspects import ASPECT_ORDER

PARAMS_FILE = "params.json"
TEENCODE_FILE = "teencode.json"
FORMAT_VERSION = 1


class ModelFormatError(ValueError):
    pass


@dataclass(frozen=True)
class ModelParams:
    encoder: str
    aspect_order: tuple[str, ...]
    temperature: float  # calibration T: logits / T before softmax
    tau: float  # confidence below tau -> below_tau flag
    others_threshold: float  # sigmoid(OTHERS) > threshold -> is_others
    max_seq_length: int
    teencode_version: str

    def __post_init__(self) -> None:
        # Same ranges as the CHECK constraints on model_versions.
        if self.temperature <= 0:
            raise ModelFormatError("temperature must be > 0")
        if not 0 <= self.tau <= 1:
            raise ModelFormatError("tau must be in [0, 1]")
        if not 0 <= self.others_threshold <= 1:
            raise ModelFormatError("others_threshold must be in [0, 1]")
        if self.max_seq_length <= 0:
            raise ModelFormatError("max_seq_length must be > 0")
        if tuple(self.aspect_order) != ASPECT_ORDER:
            raise ModelFormatError(
                f"aspect_order {list(self.aspect_order)} differs from the codebase "
                f"{list(ASPECT_ORDER)}; refusing to load (aspects would be swapped)"
            )

    @classmethod
    def from_dict(cls, data: dict) -> "ModelParams":
        if data.get("format_version") != FORMAT_VERSION:
            raise ModelFormatError(f"format_version must be {FORMAT_VERSION}")
        try:
            return cls(
                encoder=str(data["encoder"]),
                aspect_order=tuple(data["aspect_order"]),
                temperature=float(data["temperature"]),
                tau=float(data["tau"]),
                others_threshold=float(data["others_threshold"]),
                max_seq_length=int(data["max_seq_length"]),
                teencode_version=str(data["teencode_version"]),
            )
        except KeyError as exc:
            raise ModelFormatError(f"params.json is missing {exc.args[0]!r}") from exc

    @classmethod
    def from_folder(cls, folder: Path) -> "ModelParams":
        path = folder / PARAMS_FILE
        if not path.exists():
            raise ModelFormatError(f"{path} not found")
        params = cls.from_dict(json.loads(path.read_text(encoding="utf-8")))
        if not (folder / TEENCODE_FILE).exists():
            raise ModelFormatError(f"{folder / TEENCODE_FILE} not found")
        return params
