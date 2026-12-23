from fastapi.testclient import TestClient

from app.config import Settings
import app.main as main


class FakeEngine:
    async def dispose(self):
        pass


def test_health_endpoint_returns_standard_success_envelope(tmp_path, monkeypatch):
    settings = Settings(
        APP_NAME="PrintShop API",
        APP_ENV="test",
        DEBUG=True,
        APP_VERSION="0.1.0",
        DB_HOST="localhost",
        DB_PORT=5432,
        DB_NAME="printshop_test",
        DB_USER="test",
        DB_PASSWORD="test",
        SECRET_KEY="test-secret-key-that-is-long-enough",
        ACCESS_TOKEN_EXPIRE_MINUTES=15,
        ALGORITHM="HS256",
        API_V1_PREFIX="/api/v1",
        CORS_ORIGINS=[],
        UPLOAD_DIRECTORY=str(tmp_path / "uploads"),
        MAX_UPLOAD_SIZE_MB=20,
        ALLOWED_FILE_EXTENSIONS=["pdf", "docx", "jpg", "png"],
        DEFAULT_RETENTION_HOURS=48,
        MAX_FILES_PER_ORDER=10,
        HOST="127.0.0.1",
        PORT=8000,
        SWEEPER_ENABLED=False,
        CONVERTER_ENABLED=False,
    )
    monkeypatch.setattr(main, "make_engine", lambda _: FakeEngine())
    monkeypatch.setattr(main, "make_sessionmaker", lambda _: object())
    app = main.create_app(settings)

    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["data"]["status"] == "ok"
    assert body["data"]["time"].endswith("Z")
    assert "request_id" in body["meta"]
