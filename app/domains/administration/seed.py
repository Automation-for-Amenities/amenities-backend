import logging

from app.config import Settings
from app.core.config_schema import SystemConfig
from app.infrastructure.document_processing.inspector import SUPPORTED_TYPES

log = logging.getLogger(__name__)
ALIASES = {"jpeg": "jpg", "text": "txt", "tif": "tiff"}


def seed_system_config(settings: Settings) -> SystemConfig:
    """First-run defaults for admin-editable config, taken from .env."""
    cfg = SystemConfig()
    exts: list[str] = []
    for e in settings.ALLOWED_FILE_EXTENSIONS:
        e = e.lower().lstrip(".")
        e = ALIASES.get(e, e)
        if e not in SUPPORTED_TYPES:
            log.warning("ALLOWED_FILE_EXTENSIONS: '%s' is not a supported type and was ignored", e)
        elif e not in exts:
            exts.append(e)
    cfg.upload_limits.allowed_file_types = exts
    cfg.upload_limits.max_file_size_mb = settings.MAX_UPLOAD_SIZE_MB
    cfg.upload_limits.max_files_per_order = settings.MAX_FILES_PER_ORDER
    cfg.retention.retention_hours = settings.DEFAULT_RETENTION_HOURS
    return cfg
