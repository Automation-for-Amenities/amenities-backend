import io
import json
import time as _time
import uuid
from uuid import UUID

import jwt
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from pypdf import PdfWriter

from app.config import Settings
from app.domains.identity.models import User
from app.domains.identity.security import hash_password
from app.infrastructure.database.base import Base
from app.main import create_app
from app.shared.utils import utcnow

API = "/api/v1/public"

# Fixed users seeded in every test DB so auth() JWTs resolve against a real row + token_version.
OPERATOR_ID = UUID("00000000-0000-4000-8000-000000000001")
ADMIN_ID = UUID("00000000-0000-4000-8000-000000000002")
ACCOUNT_HOLDER_ID = UUID("00000000-0000-4000-8000-000000000003")


def make_pdf(pages: int) -> bytes:
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(595, 842)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def make_png(size: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + b"0" * size


async def _seed_staff_users(application) -> None:
    """Insert operator/admin rows so auth() JWTs pass the token_version check."""
    now = utcnow()
    async with application.state.sessionmaker() as session:
        for uid, role, phone, email, name in (
            (OPERATOR_ID, "operator", "+27000000001", "operator@test.local", "Test Operator"),
            (ADMIN_ID, "administrator", "+27000000002", "admin@test.local", "Test Admin"),
            (ACCOUNT_HOLDER_ID, "account_holder", "+27000000003", "holder@test.local", "Test Holder"),
        ):
            session.add(
                User(
                    id=uid,
                    full_name=name,
                    phone=phone,
                    email=email,
                    password_hash=hash_password("test-password-not-used"),
                    role=role,
                    is_active=True,
                    token_version=0,
                    created_at=now,
                    updated_at=now,
                )
            )
        await session.commit()


@pytest_asyncio.fixture
async def app(tmp_path):
    settings = Settings(
        _env_file=None, APP_NAME="PrintShop (test)", APP_ENV="test", DEBUG=False, APP_VERSION="0.0.0",
        DB_HOST="x", DB_PORT=5432, DB_NAME="x", DB_USER="x", DB_PASSWORD="x",
        SECRET_KEY="test", ACCESS_TOKEN_EXPIRE_MINUTES=15, ALGORITHM="HS256",
        API_V1_PREFIX="/api/v1", CORS_ORIGINS=[], UPLOAD_DIRECTORY=str(tmp_path / "data"),
        MAX_UPLOAD_SIZE_MB=20, ALLOWED_FILE_EXTENSIONS=[".pdf", ".docx", ".jpg", ".jpeg", ".png"],
        DEFAULT_RETENTION_HOURS=48, MAX_FILES_PER_ORDER=10, HOST="127.0.0.1", PORT=8000, SWEEPER_ENABLED=False,
        CONVERTER_ENABLED=False)
    application = create_app(settings, database_url=f"sqlite+aiosqlite:///{tmp_path / 't.db'}")
    async with application.state.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await _seed_staff_users(application)
    yield application
    await application.state.engine.dispose()


@pytest_asyncio.fixture
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False),
                           base_url="http://test") as c:
        yield c


async def new_draft(client):
    r = await client.post(f"{API}/drafts")
    assert r.status_code == 201, r.text
    d = r.json()["data"]
    return d["draft_id"], {"X-Draft-Token": d["draft_token"]}


async def upload(client, did, headers, pdf=None, settings=None, name="a.pdf", pages=3):
    files = {"file": (name, pdf if pdf is not None else make_pdf(pages), "application/octet-stream")}
    data = {"settings": json.dumps(settings)} if settings else {}
    return await client.post(f"{API}/drafts/{did}/files", files=files, data=data, headers=headers)


def staged_files(app):
    return list((app.state.settings.UPLOAD_PATH / "staging").iterdir())


def order_files(app):
    return list((app.state.settings.UPLOAD_PATH / "orders").iterdir())


def auth(app, role="operator", sub=None, token_version: int = 0):
    """Staff/admin test JWT. Defaults to the seeded operator/admin user so token_version checks pass.

    For a custom `sub`, the caller must ensure a matching User row exists with the same token_version
    (see ensure_user).
    """
    s = app.state.settings
    if sub is None:
        if role == "administrator":
            sub = str(ADMIN_ID)
        elif role == "operator":
            sub = str(OPERATOR_ID)
        elif role == "account_holder":
            sub = str(ACCOUNT_HOLDER_ID)
        else:
            sub = str(uuid.uuid4())
    token = jwt.encode(
        {
            "sub": sub,
            "role": role,
            "tv": int(token_version),
            "type": "access",
            "exp": int(_time.time()) + 600,
        },
        s.SECRET_KEY,
        algorithm=s.ALGORITHM,
    )
    return {"Authorization": f"Bearer {token}"}


async def ensure_user(app, user_id: str | UUID, role: str = "administrator", token_version: int = 0) -> str:
    """Insert (or ignore) a user row so a custom auth(sub=...) JWT validates."""
    uid = user_id if isinstance(user_id, UUID) else UUID(str(user_id))
    now = utcnow()
    async with app.state.sessionmaker() as session:
        existing = await session.get(User, uid)
        if existing is None:
            session.add(
                User(
                    id=uid,
                    full_name="Custom Test User",
                    phone=f"+279{str(uid.int)[-9:]}",
                    email=f"{uid.hex[:12]}@test.local",
                    password_hash=hash_password("test-password-not-used"),
                    role=role,
                    is_active=True,
                    token_version=token_version,
                    created_at=now,
                    updated_at=now,
                )
            )
            await session.commit()
        else:
            existing.role = role
            existing.token_version = token_version
            existing.is_active = True
            await session.commit()
    return str(uid)


def idem():
    return {"Idempotency-Key": uuid.uuid4().hex}


async def submit_order(client, files=1, pages=2, contact=None, settings=None, headers_extra=None):
    """Create and submit an order. Pass headers_extra (e.g. Authorization) to attach an account owner."""
    # Create draft with optional Bearer so owner_user_id is set at creation.
    create_headers = dict(headers_extra or {})
    r = await client.post(f"{API}/drafts", headers=create_headers)
    assert r.status_code == 201, r.text
    d = r.json()["data"]
    did, h = d["draft_id"], {"X-Draft-Token": d["draft_token"], **create_headers}
    for i in range(files):
        r = await upload(client, did, h, name=f"doc{i}.pdf", pages=pages, settings=settings)
        assert r.status_code == 201, r.text
    body = {"payment_method": "counter"}
    if contact:
        body["contact"] = contact
    r = await client.post(f"{API}/drafts/{did}/submit", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()["data"]


# --- User authentication helpers (match current identity schemas) ---
async def register_user(
    client,
    full_name="Test User",
    phone="+27123456789",
    email="test@example.com",
    password="password12345",
):
    """Register a new user. Returns the raw response."""
    return await client.post(
        f"{API}/auth/register",
        json={
            "full_name": full_name,
            "phone": phone,
            "email": email,
            "password": password,
        },
    )


async def login_user(client, identifier="+27123456789", password="password12345"):
    """Login a user. Returns the raw response."""
    return await client.post(
        f"{API}/auth/login",
        json={
            "identifier": identifier,
            "password": password,
        },
    )


async def auth_user(client, phone="+27123456789", email="test@example.com", password="password12345"):
    """Register and login a user, returning Authorization headers."""
    r = await register_user(client, phone=phone, email=email, password=password)
    assert r.status_code == 201, r.text
    r = await login_user(client, identifier=phone, password=password)
    assert r.status_code == 200, r.text
    token = r.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}
