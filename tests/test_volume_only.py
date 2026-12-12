import asyncio
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer
from pydantic import ValidationError
from sqlalchemy import text

from ocean_bot.application.assessments import StorageUnavailable
from ocean_bot.application.data_rights import UserDataRights
from ocean_bot.application.retention import DataRetention
from ocean_bot.config import Settings
from ocean_bot.infrastructure import local
from ocean_bot.runtime import DatabaseModules, Runtime


@pytest.fixture(autouse=True)
def available_volume(monkeypatch: pytest.MonkeyPatch) -> None:
    # Simulate the deployment volume independently of the developer's disk usage.
    monkeypatch.setattr(local.shutil, "disk_usage", lambda _: SimpleNamespace(used=15, total=100))


def settings(path: Path, **kwargs: object) -> Settings:
    return Settings(
        _env_file=None,
        storage_mode="local",
        local_database_url=f"sqlite+aiosqlite:///{path}",
        bot_token="123456:test-token",
        analytics_pepper="local-test-pepper",
        privacy_contact="privacy@example.test",
        admin_user_id=42,
        **kwargs,
    )


def no_remote(_: str) -> None:
    raise AssertionError("Local mode must not open any remote connections")


def test_local_storage_requires_a_persistent_path() -> None:
    for invalid in (":memory:", "relative.db", "/tmp/foo?mode=memory"):
        with pytest.raises(ValidationError, match="absolute SQLite file"):
            settings(Path(invalid))


def test_local_migration_waits_for_the_volume() -> None:
    result = subprocess.run(
        ["sh", "docker/migrate.sh"],
        env={"PATH": os.defpath, "OCEAN_STORAGE_MODE": "local"},
        capture_output=True,
        text=True,
        check=True,
    )
    assert "volume" in result.stdout


async def test_background_work_starts_after_volume_migration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = settings(
        tmp_path / "new.db",
        webhook_base_url="https://example.test",
        webhook_secret="x" * 48,
        webhook_setup_mode="external",
        retention_mode="background",
    )
    prepare = DatabaseModules.prepare
    retention = DataRetention.run
    order = []
    done = asyncio.Event()

    async def prepare_slowly(modules, url):
        await asyncio.sleep(0)
        await prepare(modules, url)
        order.append("migrated")

    async def record_retention(service):
        order.append("retention")
        result = await retention(service)
        done.set()
        return result

    monkeypatch.setattr(DatabaseModules, "prepare", prepare_slowly)
    monkeypatch.setattr(DataRetention, "run", record_retention)
    app = Runtime(config, engine_factory=no_remote).webhook_app()
    async with TestClient(TestServer(app)) as client:
        await asyncio.wait_for(done.wait(), timeout=5)
        assert order == ["migrated", "retention"]
        assert await (await client.get("/health")).json() == {"status": "ok"}


async def test_local_records_survive_restart_without_remote_access(tmp_path: Path) -> None:
    db = tmp_path / "ocean.db"
    config = settings(db, database_url="postgresql://example.invalid/unused")
    runtime = Runtime(config, engine_factory=no_remote)
    now = datetime.now(UTC)
    modules = runtime._database_modules()
    try:
        await modules.prepare(config.local_database_url)
        assert modules.sync is None and modules.bootstrap is None
        await modules.assessments.accept_terms(42, "en", now)
        run = await modules.assessments.start(42, "ipip-ipc-32", now)
        await modules.assessments.answer(42, run.id, run.current_item_id, 4, now)
        await modules.analytics.record(42, "began", now)
    finally:
        await modules.close()

    modules = runtime._database_modules()
    try:
        await modules.prepare(config.local_database_url)
        active = await modules.assessments.resume(42, now)
        assert active and active.id == run.id and active.answered_count == 1
        assert await modules.analytics.stats() == {"began": 1}
        access = UserDataRights(modules.rights_repository, modules.user_references)
        assert (await access.export_user(42)).document["assessments"]
        await access.delete_user(42)
        assert (await access.export_user(42)).document == {
            "user": None,
            "assessments": [],
            "analytics": [],
        }
        async with modules.engine.connect() as conn:
            assert await conn.scalar(text("PRAGMA journal_mode")) == "wal"
            assert await conn.scalar(text("SELECT count(*) FROM sync_outbox")) == 0
            assert await conn.scalar(text("SELECT count(*) FROM deletion_tombstones")) == 0
    finally:
        await modules.close()


@pytest.mark.parametrize("pending", ["sync", "deletion"])
async def test_local_mode_preserves_unfinished_jobs(tmp_path: Path, pending: str) -> None:
    config = settings(tmp_path / "ocean.db")
    modules = Runtime(config, engine_factory=no_remote)._database_modules()
    try:
        await modules.prepare(config.local_database_url)
        if pending == "sync":
            statement = (
                "INSERT INTO sync_outbox VALUES ('user', '42', 1, "
                "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 0)"
            )
            table = "sync_outbox"
        else:
            statement = "INSERT INTO deletion_tombstones VALUES (42, 'example', CURRENT_TIMESTAMP)"
            table = "deletion_tombstones"
        async with modules.engine.begin() as conn:
            await conn.execute(text(statement))
        with pytest.raises(RuntimeError, match="pending synchronization or deletions"):
            await modules.prepare(config.local_database_url)
        async with modules.engine.connect() as conn:
            assert await conn.scalar(text(f"SELECT count(*) FROM {table}")) == 1
    finally:
        await modules.close()


async def test_local_storage_reserves_disk_space_for_deletion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = settings(tmp_path / "ocean.db")
    modules = Runtime(config, engine_factory=no_remote)._database_modules()
    try:
        await modules.prepare(config.local_database_url)
        now = datetime.now(UTC)
        await modules.assessments.accept_terms(42, "en", now)
        monkeypatch.setattr(
            local.shutil, "disk_usage", lambda _: SimpleNamespace(used=90, total=100)
        )
        with pytest.raises(StorageUnavailable):
            await modules.assessments.start(42, "mini-ipip-20", now)
        with pytest.raises(StorageUnavailable):
            await modules.analytics.record(42, "event", now)
        access = UserDataRights(modules.rights_repository, modules.user_references)
        await access.delete_user(42)
        assert not await modules.assessments.has_consent(42)
    finally:
        await modules.close()
