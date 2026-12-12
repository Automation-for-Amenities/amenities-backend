import logging

from app.config import Settings
from app.core.config_schema import SystemConfig
from app.infrastructure.document_processing.inspector import SUPPORTED_TYPES

log = logging.getLogger(__name__)
ALIASES = {"jpeg": "jpg", "text": "txt", "tif": "tiff"}


def normalize_allowed_extensions(values: list[str]) -> list[str]:
    """Normalize configured extensions, discard unsupported values, and preserve order."""
    normalized: list[str] = []
    for value in values:
        extension = value.lower().lstrip(".")
        extension = ALIASES.get(extension, extension)
        if extension not in SUPPORTED_TYPES:
            log.warning(
                "ALLOWED_FILE_EXTENSIONS: '%s' is not a supported type and was ignored",
                extension,
            )
            continue
        if extension not in normalized:
            normalized.append(extension)
    return normalized


def seed_system_config(settings: Settings) -> SystemConfig:
    """First-run defaults for admin-editable config, taken from .env."""
    cfg = SystemConfig()
    cfg.upload_limits.allowed_file_types = normalize_allowed_extensions(
        settings.ALLOWED_FILE_EXTENSIONS
    )
    cfg.upload_limits.max_file_size_mb = settings.MAX_UPLOAD_SIZE_MB
    cfg.upload_limits.max_files_per_order = settings.MAX_FILES_PER_ORDER
    cfg.retention.retention_hours = settings.DEFAULT_RETENTION_HOURS
    return cfg
