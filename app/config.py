from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    # Application
    APP_NAME: str
    APP_ENV: str
    DEBUG: bool
    APP_VERSION: str

    # Database
    DB_HOST: str
    DB_PORT: int
    DB_NAME: str
    DB_USER: str
    DB_PASSWORD: str

    # Security
    SECRET_KEY: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    ALGORITHM: str

    # API
    API_V1_PREFIX: str
    CORS_ORIGINS: list[str]

    # File storage
    UPLOAD_DIRECTORY: str
    # SEED values: used only to create the first admin-editable config (FR-8, AC-6.3).
    # After that the admin portal owns them; changing .env does not change a running system.
    MAX_UPLOAD_SIZE_MB: int
    ALLOWED_FILE_EXTENSIONS: list[str]

    # Orders (SEED values, see above)
    DEFAULT_RETENTION_HOURS: int
    MAX_FILES_PER_ORDER: (
        int  # TODO rename to MAX_FILES_PER_ORDER ("job" is deprecated, SRS 1.3)
    )

    # Server
    HOST: str
    PORT: int

    # Background maintenance (drafts / orphan files)
    SWEEPER_ENABLED: bool = True
    SWEEPER_INTERVAL_SECONDS: int = 60
    ORPHAN_GRACE_SECONDS: int = 600

    # Document conversion for page counts (optional; needs LibreOffice installed on the server)
    CONVERTER_ENABLED: bool = True
    SOFFICE_PATH: str | None = None  # auto-detected from PATH when empty
    CONVERT_TIMEOUT_SECONDS: int = 60
    CONVERT_MAX_CONCURRENT: int = 2
    # default: <UPLOAD_DIRECTORY>/convert_tmp (snap LibreOffice can't use /tmp)
    CONVERT_TEMP_DIR: str | None = None
    CONVERT_MAX_INPUT_BYTES: int = 20 * 1024 * 1024
    CONVERT_MAX_OUTPUT_BYTES: int = 100 * 1024 * 1024

    # Pickup-code / status-token lookup throttling (NFR-3, AC-7.1). 0 disables.
    LOOKUP_FAIL_LIMIT: int = 10
    LOOKUP_FAIL_WINDOW_SECONDS: int = 60

    # Print worker (separate process: python -m app.workers.print_worker)
    PRINT_WORKER_POLL_SECONDS: float = 3.0
    PRINT_WORKER_MAX_ATTEMPTS: int = 3
    PRINT_WORKER_COMPLETE_ON_SUBMIT: bool = True
    CUPS_SERVER: str | None = None  # None = local cupsd
    # Print backend on the worker host: auto | cups | windows | none
    PRINT_BACKEND: str = "auto"

    @property
    def DATABASE_URL(self) -> str:
        from sqlalchemy import URL

        return URL.create(
            drivername="postgresql+psycopg",  # psycopg 3 supports create_async_engine
            username=self.DB_USER,
            password=self.DB_PASSWORD,
            host=self.DB_HOST,
            port=self.DB_PORT,
            database=self.DB_NAME,
        ).render_as_string(hide_password=False)

    @property
    def UPLOAD_PATH(self) -> Path:
        path = Path(self.UPLOAD_DIRECTORY)

        if not path.is_absolute():
            path = BACKEND_DIR / path

        return path.resolve()

    @property
    def CONVERT_TEMP_PATH(self) -> Path:
        if not self.CONVERT_TEMP_DIR:
            return self.UPLOAD_PATH / "convert_tmp"
        path = Path(self.CONVERT_TEMP_DIR)
        return (path if path.is_absolute() else BACKEND_DIR / path).resolve()

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


def __getattr__(name: str):
    """Keeps `from app.config import settings` working, but builds it lazily so that importing
    this module (e.g. in tests or Alembic) does not require a .env file."""
    if name == "settings":
        return get_settings()
    raise AttributeError(name)
