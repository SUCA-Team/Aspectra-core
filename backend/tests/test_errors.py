"""Common error structure (report section 5.3.7)."""

from fastapi.testclient import TestClient

from app.core.errors import AppError
from app.main import create_app


def _client_with_probe_routes() -> TestClient:
    app = create_app()

    @app.get("/api/v1/_probe/validate")
    async def validate(page: int) -> dict[str, int]:
        return {"page": page}

    @app.get("/api/v1/_probe/conflict")
    async def conflict() -> None:
        raise AppError(409, "OUT_OF_STOCK", "Sản phẩm đã hết hàng.")

    @app.get("/api/v1/_probe/crash")
    async def crash() -> None:
        raise RuntimeError("boom")

    return TestClient(app, raise_server_exceptions=False)


def test_app_error_shape():
    r = _client_with_probe_routes().get("/api/v1/_probe/conflict")
    assert r.status_code == 409
    assert r.json() == {"error": {"code": "OUT_OF_STOCK", "message": "Sản phẩm đã hết hàng."}}


def test_validation_error_has_field_details():
    r = _client_with_probe_routes().get("/api/v1/_probe/validate", params={"page": "abc"})
    assert r.status_code == 422
    body = r.json()["error"]
    assert body["code"] == "VALIDATION_ERROR"
    assert "page" in body["fields"]


def test_unknown_route_uses_same_shape():
    r = _client_with_probe_routes().get("/api/v1/does-not-exist")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"


def test_unhandled_error_does_not_leak_details():
    r = _client_with_probe_routes().get("/api/v1/_probe/crash")
    assert r.status_code == 500
    assert r.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "boom" not in r.text


def test_openapi_422_uses_error_response():
    app = create_app()

    @app.get("/api/v1/_probe/validate")
    async def validate(page: int) -> dict[str, int]:
        return {"page": page}

    schema = TestClient(app).get("/api/v1/openapi.json").json()
    resp = schema["paths"]["/api/v1/_probe/validate"]["get"]["responses"]["422"]
    assert resp["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorResponse"
    }
    assert "HTTPValidationError" not in schema["components"]["schemas"]


def test_validation_messages_are_vietnamese():
    client = TestClient(create_app())
    r = client.post("/api/v1/auth/register", json={"email": "sai", "password": "1"})
    fields = r.json()["error"]["fields"]
    assert r.status_code == 422
    assert fields["email"] == "Email không hợp lệ."
    assert fields["full_name"] == "Trường này là bắt buộc."
    assert fields["password"] == "Cần ít nhất 8 ký tự."
