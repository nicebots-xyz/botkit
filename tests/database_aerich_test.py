# SPDX-License-Identifier: MIT
# Copyright: 2024-2026 NiceBots.xyz

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

import src.database.config as database_config
from src.config.models import DbConfig


def _write_migrations(root: Path, name: str) -> str:
    package_name = f"{name}_migrations"
    package = root / package_name
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (root / f"{name}_models.py").write_text(
        """from tortoise import Model, fields

class Item(Model):
    id = fields.IntField(primary_key=True)
""",
        encoding="utf-8",
    )
    (package / "0001_initial.py").write_text(
        """from tortoise.migrations.migration import Migration as BaseMigration
from tortoise.migrations.operations import RunSQL

class Migration(BaseMigration):
    dependencies = []
    operations = [
        RunSQL(
            sql="CREATE TABLE item (id INTEGER PRIMARY KEY)",
            reverse_sql="DROP TABLE item",
        )
    ]
""",
        encoding="utf-8",
    )
    (package / "0002_later.py").write_text(
        """from tortoise.migrations.migration import Migration as BaseMigration
from tortoise.migrations.operations import RunSQL

class Migration(BaseMigration):
    dependencies = [("models", "0001_initial")]
    operations = [
        RunSQL(
            sql="CREATE TABLE later (id INTEGER PRIMARY KEY)",
            reverse_sql="DROP TABLE later",
        )
    ]
""",
        encoding="utf-8",
    )
    return package_name


def _configure_database(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    *,
    migrate_from_aerich: bool,
) -> Path:
    migration_package = _write_migrations(root, name)
    monkeypatch.syspath_prepend(str(root))
    database_path = root / f"{name}.db"
    database_url = f"sqlite://{database_path}"
    tortoise_config = {
        "connections": {"default": database_url},
        "apps": {
            "models": {
                "models": [f"{name}_models"],
                "default_connection": "default",
                "migrations": migration_package,
            }
        },
    }
    monkeypatch.setattr(database_config, "TORTOISE_ORM", tortoise_config)
    monkeypatch.setattr(
        database_config,
        "config",
        SimpleNamespace(
            db=DbConfig(
                url=database_url,
                enabled=True,
                migrate_from_aerich=migrate_from_aerich,
            )
        ),
    )
    return database_path


def _create_aerich_database(database_path: Path) -> None:
    with closing(sqlite3.connect(database_path)) as connection:
        connection.executescript(
            """CREATE TABLE item (id INTEGER PRIMARY KEY);
INSERT INTO item (id) VALUES (42);
CREATE TABLE aerich (id INTEGER PRIMARY KEY);"""
        )


async def _run_startup_twice() -> None:
    for _ in range(2):
        try:
            await database_config.init()
        finally:
            await database_config.shutdown()


def _assert_migrated(database_path: Path, *, expected_item_ids: list[int]) -> None:
    with closing(sqlite3.connect(database_path)) as connection:
        tables: set[str] = {
            str(row[0]) for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        records: list[tuple[str, str]] = [
            (str(row[0]), str(row[1]))
            for row in connection.execute("SELECT app, name FROM tortoise_migrations ORDER BY name")
        ]
        item_ids: list[int] = [int(row[0]) for row in connection.execute("SELECT id FROM item ORDER BY id")]

    assert {"item", "later", "tortoise_migrations"} <= tables
    assert "aerich" not in tables
    assert records == [("models", "0001_initial"), ("models", "0002_later")]
    assert item_ids == expected_item_ids


def test_aerich_transition_is_opt_in() -> None:
    assert DbConfig(url="sqlite://test.db").migrate_from_aerich is False


@pytest.mark.parametrize("migrate_from_aerich", [False, True])
def test_fresh_sqlite_database_runs_normal_migrations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    migrate_from_aerich: bool,
) -> None:
    name = f"fresh_{migrate_from_aerich}"
    database_path = _configure_database(
        tmp_path,
        monkeypatch,
        name,
        migrate_from_aerich=migrate_from_aerich,
    )

    asyncio.run(_run_startup_twice())

    _assert_migrated(database_path, expected_item_ids=[])


def test_aerich_sqlite_transition_fakes_baseline_and_applies_later_migrations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_path = _configure_database(
        tmp_path,
        monkeypatch,
        "aerich_upgrade",
        migrate_from_aerich=True,
    )
    _create_aerich_database(database_path)

    asyncio.run(_run_startup_twice())

    _assert_migrated(database_path, expected_item_ids=[42])
