"""UC06 POST /analyze. Acceptance: TC-17 .. TC-22 (TC-17 depends on the model: stub here)."""

import shutil

import pytest
from sqlalchemy import func, select

from app.core.latency import latency_recorder
from app.models import Review
from app.routers.analyze import get_rate_limiter

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(shutil.which("java") is None, reason="Java runtime not installed"),
]


@pytest.fixture(autouse=True)
def fresh_rate_limit():
    get_rate_limiter.cache_clear()
    yield
    get_rate_limiter.cache_clear()


async def test_tc17_aspects_and_confidence(api):
    r = await api.post("/analyze", json={"text": "pin trâu, camera chụp mờ"})
    assert r.status_code == 200
    by_code = {a["aspect_code"]: a for a in r.json()["aspects"]}
    assert by_code["BATTERY"]["polarity"] == "positive"
    assert by_code["CAMERA"]["polarity"] == "negative"
    assert by_code["BATTERY"]["name_vi"] == "Pin"
    assert all(0 <= a["confidence"] <= 1 for a in by_code.values())
    assert "inference;dur=" in r.headers["server-timing"]


@pytest.mark.parametrize("text", ["", "   ", "a" * 1001])
async def test_tc18_text_invalid(api, text):
    before = len(latency_recorder.since(0))
    r = await api.post("/analyze", json={"text": text})
    assert r.status_code == 422 and r.json()["error"]["code"] == "TEXT_INVALID"
    assert len(latency_recorder.since(0)) == before  # the model was not called


async def test_tc19_eleventh_request_429(api):
    for _ in range(10):
        assert (await api.post("/analyze", json={"text": "pin tốt"})).status_code == 200
    r = await api.post("/analyze", json={"text": "pin tốt"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1


async def test_tc20_no_supported_aspect(api):
    r = await api.post("/analyze", json={"text": "xin chào shop"})
    assert r.status_code == 200 and r.json()["aspects"] == []


async def test_tc21_nothing_stored(api, db):
    before = await db.scalar(select(func.count()).select_from(Review))
    await api.post("/analyze", json={"text": "pin trâu"})
    assert await db.scalar(select(func.count()).select_from(Review)) == before


async def test_tc22_truncated_flag(api):
    r = await api.post("/analyze", json={"text": "pin tốt " * 100})
    assert r.status_code == 200 and r.json()["truncated"] is True
