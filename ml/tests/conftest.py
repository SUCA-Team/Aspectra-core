import shutil

import pytest

from aspectra_ml.preprocess.segmenter import WordSegmenter, default_vncorenlp_dir


@pytest.fixture(scope="session")
def segmenter() -> WordSegmenter:
    if shutil.which("java") is None and not __import__("os").environ.get("JAVA_HOME"):
        pytest.skip("Java runtime not installed")
    if not (default_vncorenlp_dir() / "VnCoreNLP-1.2.jar").exists():
        pytest.skip("VnCoreNLP not downloaded (python -m aspectra_ml.preprocess.fetch_vncorenlp)")
    return WordSegmenter()
