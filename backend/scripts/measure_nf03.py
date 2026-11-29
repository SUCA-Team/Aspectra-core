"""Measure /analyze latency while a batch run executes in the API process (NF-03: P95 < 150 ms).

Run INSIDE the backend container while the API is up, with the rate limit raised:

    ANALYZE_RATE_LIMIT_PER_MINUTE=100000 docker compose -f infra/docker-compose.yml up -d backend
    docker compose -f infra/docker-compose.yml exec backend python scripts/measure_nf03.py
    # then restart without the override to restore the 10/min limit

Steps: (1) idle phase: N sequential /analyze calls with no batch running; (2) creates a run
(scope new by default; `--scope all` for a full rerun) through RunService - the API process's
batch worker picks it up on its next tick and runs it in-process (decision 30/11/2026, A);
(3) while the run is executing, sends /analyze calls continuously; (4) prints P50/P95/max of
the server-side inference time (Server-Timing, same quantity as latency_p95_ms) and of the
client round trip. `--reject-after` rejects a full rerun afterwards so published data is kept.
"""

import argparse
import asyncio
import csv
import json
import math
import random
import time
import urllib.request
from pathlib import Path

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.db import get_engine, get_sessionmaker
from app.models import AnalysisResult, AnalysisRun, User
from app.models.enums import RunStatus
from app.services.runs import RunService

NF03_MS = 150.0


def p(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)] if ordered else float("nan")


def call(url: str, text: str) -> tuple[float, float]:
    body = json.dumps({"text": text}).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    start = time.perf_counter()
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp.read()
        timing = resp.headers.get("Server-Timing", "")
    client_ms = (time.perf_counter() - start) * 1000
    server_ms = float(timing.split("dur=")[1]) if "dur=" in timing else float("nan")
    return server_ms, client_ms


def report(name: str, samples: list[tuple[float, float]]) -> dict:
    server = [s for s, _ in samples]
    client = [c for _, c in samples]
    out = {
        "phase": name,
        "n": len(samples),
        "server_p50_ms": round(p(server, 0.50), 1),
        "server_p95_ms": round(p(server, 0.95), 1),
        "server_max_ms": round(max(server, default=float("nan")), 1),
        "client_p95_ms": round(p(client, 0.95), 1),
    }
    out["nf03_ok"] = out["server_p95_ms"] < NF03_MS
    return out


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000/api/v1/analyze")
    ap.add_argument("--texts", type=Path, default=Path("/data/visfd/Test.csv"))
    ap.add_argument("--idle", type=int, default=200, help="requests before the batch")
    ap.add_argument("--scope", choices=["new", "all"], default="new")
    ap.add_argument("--reject-after", action="store_true")
    ap.add_argument("--max-seconds", type=float, default=1800)
    args = ap.parse_args()

    with args.texts.open(encoding="utf-8", newline="") as f:
        texts = [r["comment"][:1000] for r in csv.DictReader(f) if r["comment"].strip()]
    rng = random.Random(261)

    idle = [call(args.url, rng.choice(texts)) for _ in range(args.idle)]

    sm, settings = get_sessionmaker(), get_settings()
    async with sm() as db:
        run = await RunService(db, settings).create_run(args.scope, None)
        run_id = run.id
    print(f"run {run_id} created (scope={args.scope}); waiting for the API worker to start it")

    async def status_and_done() -> tuple[RunStatus, int]:
        async with sm() as db:
            status = await db.scalar(select(AnalysisRun.status).where(AnalysisRun.id == run_id))
            done = await db.scalar(
                select(func.count())
                .select_from(AnalysisResult)
                .where(AnalysisResult.run_id == run_id)
            )
        return status, done or 0

    deadline = time.monotonic() + args.max_seconds
    # Polling the database is intended: the run executes in another process (the API).
    while (await status_and_done())[1] == 0 and time.monotonic() < deadline:  # noqa: ASYNC110
        await asyncio.sleep(1)
    busy: list[tuple[float, float]] = []
    started = time.monotonic()
    while time.monotonic() < deadline:
        status, _ = await status_and_done()
        if status != RunStatus.RUNNING:
            break
        for _ in range(20):
            busy.append(await asyncio.to_thread(call, args.url, rng.choice(texts)))
    status, done = await status_and_done()
    print(f"run {run_id}: {status.value}, {done} reviews, {time.monotonic() - started:.0f} s")

    if args.reject_after and status == RunStatus.PENDING_PUBLISH:
        async with sm() as db:
            admin = await db.scalar(select(User).where(User.role == "admin").limit(1))
            if admin is not None:
                await RunService(db, settings).reject(admin, run_id, "NF-03 measurement")
                print(f"run {run_id} rejected (published data unchanged)")

    print(json.dumps([report("idle", idle), report("during batch", busy)], indent=1))
    await get_engine().dispose()


if __name__ == "__main__":
    asyncio.run(main())
