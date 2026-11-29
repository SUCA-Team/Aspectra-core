from aspectra_ml.preprocess.preprocessor import Preprocessor
from aspectra_ml.preprocess.teencode import TeencodeDictionary


def test_segment_joins_multi_syllable_words(segmenter):
    assert segmenter.segment("Điện thoại màn hình đẹp") == ["Điện_thoại", "màn_hình", "đẹp"]
    assert segmenter.segment("   ") == []


def test_full_chain_order(segmenter):
    p = Preprocessor(segmenter, TeencodeDictionary.packaged("v1"))
    # normalize (khỏe -> khoẻ, "pin.còn") -> teencode (đt, ko) -> segment
    assert p.process("đt  pin khỏe.ko nóng") == "điện_thoại pin khoẻ . không nóng"


def test_segment_from_worker_thread_lets_process_exit():
    """Calling VnCoreNLP from a non-main thread must not keep the process alive at exit."""
    import subprocess
    import sys

    code = (
        "import threading\n"
        "from aspectra_ml.preprocess.segmenter import WordSegmenter\n"
        "s = WordSegmenter()\n"
        "t = threading.Thread(target=lambda: print(s.segment('màn hình đẹp')))\n"
        "t.start(); t.join()\n"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "màn_hình" in r.stdout


def test_jvm_started_from_worker_thread_lets_process_exit():
    import subprocess
    import sys

    code = (
        "import threading\n"
        "from concurrent.futures import ThreadPoolExecutor\n"
        "from aspectra_ml.preprocess.segmenter import WordSegmenter\n"
        "pool = ThreadPoolExecutor(1)\n"  # worker stays alive, like a server thread pool
        "print(pool.submit(lambda: WordSegmenter().segment('màn hình đẹp')).result())\n"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "màn_hình" in r.stdout
