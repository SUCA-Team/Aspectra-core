"""In-memory record of /analyze processing times, read by ModelMonitor (latency_p95_ms).

Kept in the API process (batch runs in the same process, decision 30/11/2026). A restart clears
it; the next run then reports a small sample ("chưa đủ mẫu").
"""

import threading
import time
from collections import deque


class LatencyRecorder:
    def __init__(self, maxlen: int = 50_000) -> None:
        self._samples: deque[tuple[float, float]] = deque(maxlen=maxlen)  # (wall time, ms)
        self._lock = threading.Lock()

    def record(self, ms: float) -> None:
        with self._lock:
            self._samples.append((time.time(), ms))

    def since(self, wall_time: float) -> list[float]:
        with self._lock:
            return [ms for t, ms in self._samples if t >= wall_time]


latency_recorder = LatencyRecorder()
