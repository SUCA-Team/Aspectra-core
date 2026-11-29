"""WordSegmenter, report 5.2.5 / 5.2.6 step 4: VnCoreNLP RDRSegmenter in-process via JPype.

Same call as docs/research/do_tham_so/seg_vncore.py, so segmentation matches what was measured.
VnCoreNLP finds models/wordsegmenter/ next to the jar, so no chdir is needed.
"""

import os
import threading
from pathlib import Path

import jpype
import jpype.config
import jpype.imports

_JAR = "VnCoreNLP-1.2.jar"
_jvm_lock = threading.Lock()


def default_vncorenlp_dir() -> Path:
    env = os.environ.get("VNCORENLP_DIR")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2] / "vendor" / "vncorenlp"


def _start_jvm(jar: Path, max_heap: str) -> None:
    with _jvm_lock:
        if jpype.isJVMStarted():
            return
        # The JVM may be started from a worker thread (first /analyze call, or the API lifespan
        # loading the model off the event loop). Destroying it at interpreter exit would wait
        # for that thread forever, so the process could not exit: skip the destroy step.
        jpype.config.destroy_jvm = False
        jpype.startJVM(
            f"-Xmx{max_heap}",
            "--enable-native-access=ALL-UNNAMED",
            classpath=[str(jar)],
            convertStrings=True,
        )


def _attach_as_daemon() -> None:
    """Worker threads (FastAPI thread pool for /analyze, the batch thread) are attached to the
    JVM as daemon threads. JPype attaches them as non-daemon by default, and the JVM then waits
    for them at shutdown, so the process never exits."""
    thread = jpype.java.lang.Thread
    if not thread.isAttached():
        thread.attachAsDaemon()


class WordSegmenter:
    """Thread-safe wrapper: one VnCoreNLP pipeline per process, calls serialized by a lock
    (VnCoreNLP is not documented as thread-safe; /analyze runs handlers in a thread pool)."""

    def __init__(self, vncorenlp_dir: Path | None = None, max_heap: str = "1g") -> None:
        root = vncorenlp_dir or default_vncorenlp_dir()
        jar = root / _JAR
        if not jar.exists():
            raise FileNotFoundError(
                f"{jar} not found. Run: python -m aspectra_ml.preprocess.fetch_vncorenlp"
            )
        _start_jvm(jar, max_heap)
        from vn.pipeline import Annotation, VnCoreNLP  # type: ignore[import-not-found]

        self._annotation = Annotation
        self._pipeline = VnCoreNLP(jpype.JArray(jpype.JString)(["wseg"]))
        self._lock = threading.Lock()

    def segment(self, text: str) -> list[str]:
        """Words of all sentences; multi-syllable words are joined by "_" (e.g. "màn_hình")."""
        if not text.strip():
            return []
        _attach_as_daemon()
        with self._lock:
            annotation = self._annotation(text)
            self._pipeline.annotate(annotation)
            return [str(w.getForm()) for s in annotation.getSentences() for w in s.getWords()]
