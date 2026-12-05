from app.config import Settings
from app.core.config_schema import SystemConfig


def seed_system_config(settings: Settings) -> SystemConfig:
    """First-run defaults for admin-editable config, taken from .env."""
    cfg = SystemConfig()
    exts: list[str] = []
    for e in settings.ALLOWED_FILE_EXTENSIONS:
        e = e.lower().lstrip(".")
        e = "jpg" if e == "jpeg" else e
        if e not in exts:
            exts.append(e)
    cfg.upload_limits.allowed_file_types = exts
    cfg.upload_limits.max_file_size_mb = settings.MAX_UPLOAD_SIZE_MB
    cfg.upload_limits.max_files_per_order = settings.MAX_FILES_PER_JOB
    cfg.retention.retention_hours = settings.DEFAULT_RETENTION_HOURS
    return cfg
