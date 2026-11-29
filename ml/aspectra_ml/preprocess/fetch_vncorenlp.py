"""Download VnCoreNLP 1.2 (word segmenter only) from the official repo, pinned and checksummed.

    python -m aspectra_ml.preprocess.fetch_vncorenlp [target_dir]

Default target: ml/vendor/vncorenlp (not committed). Docker downloads to /opt/vncorenlp.
"""

import hashlib
import sys
import urllib.request
from pathlib import Path

# Tag v1.2 of https://github.com/vncorenlp/VnCoreNLP
COMMIT = "62bbc58fe5d113c898eae112656be97dcf50b3a0"
BASE = f"https://raw.githubusercontent.com/vncorenlp/VnCoreNLP/{COMMIT}"
FILES: dict[str, str] = {
    "VnCoreNLP-1.2.jar": "9e2811cdbc2ddfc71d04be5dc36e185c88dcd1ad4d5d69e4ff2e1369dccf7793",
    "models/wordsegmenter/wordsegmenter.rdr": (
        "9e62f96bd93e37a24f364238e8d8ae986fa5dad6dbc9f4eae622ab3651b7fa06"
    ),
    "models/wordsegmenter/vi-vocab": (
        "0a47c5b55bbce163029d37730a67b9479740388695c29c106c112b815613eaa5"
    ),
}
DEFAULT_DIR = Path(__file__).resolve().parents[2] / "vendor" / "vncorenlp"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch(target: Path = DEFAULT_DIR) -> Path:
    for rel, expected in FILES.items():
        dest = target / rel
        if dest.exists() and _sha256(dest) == expected:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        urllib.request.urlretrieve(f"{BASE}/{rel}", tmp)  # noqa: S310 (fixed https URL)
        actual = _sha256(tmp)
        if actual != expected:
            tmp.unlink()
            raise RuntimeError(f"checksum mismatch for {rel}: {actual}")
        tmp.replace(dest)
    return target


if __name__ == "__main__":
    out = fetch(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DIR)
    print(f"VnCoreNLP ready in {out}")
