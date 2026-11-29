"""TeencodeDictionary, report 5.2.6 step 3: frozen dictionary built from Train only.

Only whole tokens are replaced (never glued to digits, so "500k", "4tr" stay as they are).
Same matching rule as docs/research/do_tham_so/teencode.py.
"""

import json
import re
from pathlib import Path

PACKAGED_DIR = Path(__file__).parent


class TeencodeDictionary:
    def __init__(self, entries: dict[str, str], version: str) -> None:
        self.entries = {k.lower(): v for k, v in entries.items()}
        self.version = version
        alternatives = sorted(map(re.escape, self.entries), key=len, reverse=True)
        self._pattern = re.compile(r"(?<![\w])(" + "|".join(alternatives) + r")(?![\w])", re.I)

    @classmethod
    def from_file(cls, path: Path) -> "TeencodeDictionary":
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(data["entries"], data["version"])

    @classmethod
    def packaged(cls, version: str = "v1") -> "TeencodeDictionary":
        return cls.from_file(PACKAGED_DIR / f"teencode_{version}.json")

    def expand(self, text: str) -> str:
        return self._pattern.sub(lambda m: self.entries[m.group(1).lower()], text)
