from app.domains.administration.seed import seed_system_config
from tests.conftest import API


async def test_env_seeds_become_admin_config(app, client):
    cfg = seed_system_config(app.state.settings)
    assert cfg.upload_limits.allowed_file_types == ["pdf", "docx", "jpg", "png"]  # .jpeg folded into jpg
    public = (await client.get(f"{API}/config")).json()["data"]
    assert public["upload_limits"]["max_files_per_order"] == 10 and public["retention_hours"] == 48
