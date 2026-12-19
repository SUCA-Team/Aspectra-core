"""ACSA predictors for the process (report 5.3.1: the model is loaded once and shared by /analyze
and the batch).

Each model version is served from its own folder (models_root / artifact_path), so approving a
new version (UC22) switches /analyze to it, and a full rerun runs on the model of its own run.
At most two models stay in memory: the active one and the one a rerun is using.
"""

import threading
from pathlib import Path

from aspectra_ml import AcsaPredictor, load_predictor

from app.core.config import Settings, get_settings

STUB = "builtin:stub"
REPO_MODELS = Path(__file__).resolve().parents[3] / "models"
MAX_LOADED = 2


def models_root(settings: Settings) -> Path:
    if settings.models_root is not None:
        return settings.models_root
    return Path("/models") if Path("/models").is_dir() else REPO_MODELS


class PredictorRegistry:
    def __init__(self, settings: Settings) -> None:
        self.s = settings
        self._loaded: dict[str, AcsaPredictor] = {}  # insertion order = least recently loaded
        self._active = STUB
        self._lock = threading.Lock()

    def _key(self, artifact_path: str) -> str:
        if self.s.acsa_predictor == "stub" or artifact_path.startswith("builtin:"):
            return STUB
        return artifact_path

    def _load(self, key: str) -> AcsaPredictor:
        if key == STUB:
            return load_predictor("stub", vncorenlp_dir=self.s.vncorenlp_dir)
        return load_predictor(
            "phobert", model_dir=models_root(self.s) / key, vncorenlp_dir=self.s.vncorenlp_dir
        )

    def get(self, artifact_path: str) -> AcsaPredictor:
        """Predictor of one model version; loads it on first use (seconds for PhoBERT)."""
        key = self._key(artifact_path)
        with self._lock:
            if key not in self._loaded:
                # Make room by dropping the oldest model that is not the active one.
                while len(self._loaded) >= MAX_LOADED:
                    victim = next((k for k in self._loaded if k != self._active), None)
                    if victim is None:
                        break
                    del self._loaded[victim]
                self._loaded[key] = self._load(key)
            return self._loaded[key]

    def activate(self, artifact_path: str) -> None:
        """The active model changed (startup, UC22 approval, rollback after a failed rerun)."""
        self._active = self._key(artifact_path)

    @property
    def active_artifact(self) -> str:
        return self._active

    def active(self) -> AcsaPredictor:
        return self.get(self._active)


_registry: PredictorRegistry | None = None


def get_registry() -> PredictorRegistry:
    global _registry
    if _registry is None:
        _registry = PredictorRegistry(get_settings())
    return _registry


def get_predictor() -> AcsaPredictor:
    """Predictor of the active model version (/analyze, review writing)."""
    return get_registry().active()


def activate_model(artifact_path: str) -> None:
    get_registry().activate(artifact_path)
