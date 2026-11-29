"""Needs the database from infra/docker-compose.yml to be running."""


def test_health_reports_db_ok(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "db": "ok"}


def test_health_hidden_from_openapi(client):
    schema = client.get("/api/v1/openapi.json").json()
    assert "/api/v1/health" not in schema["paths"]
