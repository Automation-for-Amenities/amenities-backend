from types import SimpleNamespace

from app.domains.administration.seed import normalize_allowed_extensions, seed_system_config


def test_normalize_allowed_extensions_aliases_deduplicates_and_preserves_order():
    assert normalize_allowed_extensions([".PDF", "jpeg", "jpg", "text"]) == [
        "pdf", "jpg", "txt"
    ]


def test_normalize_allowed_extensions_ignores_unsupported_values(caplog):
    assert normalize_allowed_extensions(["exe", "pdf"]) == ["pdf"]
    assert "exe" in caplog.text


def test_seed_system_config_copies_environment_seed_values():
    settings = SimpleNamespace(
        ALLOWED_FILE_EXTENSIONS=[".PDF", "jpeg", "pdf"],
        MAX_UPLOAD_SIZE_MB=25,
        MAX_FILES_PER_ORDER=12,
        DEFAULT_RETENTION_HOURS=72,
    )

    config = seed_system_config(settings)

    assert config.upload_limits.allowed_file_types == ["pdf", "jpg"]
    assert config.upload_limits.max_file_size_mb == 25
    assert config.upload_limits.max_files_per_order == 12
    assert config.retention.retention_hours == 72
