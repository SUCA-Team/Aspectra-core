"""Process-wide ACSA predictor (one JVM / model per process), created on first use."""

from functools import lru_cache

from aspectra_ml import AcsaPredictor, load_predictor

from app.core.config import get_settings


@lru_cache
def get_predictor() -> AcsaPredictor:
    s = get_settings()
    return load_predictor(s.acsa_predictor, model_dir=s.model_dir, vncorenlp_dir=s.vncorenlp_dir)
