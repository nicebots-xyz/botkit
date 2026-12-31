# SPDX-License-Identifier: MIT
# Copyright: 2024-2026 NiceBots.xyz


import ssl
from collections import defaultdict
from collections.abc import Callable, Sequence
from logging import getLogger
from pathlib import Path
from typing import Any, cast

from tortoise import Tortoise
from tortoise.backends.base.client import BaseDBAsyncClient
from tortoise.backends.base.config_generator import expand_db_url
from tortoise.connection import get_connection
from tortoise.migrations.api import migrate
from tortoise_extensions.s3 import LocalStorage, MemoryStorage, S3Storage, Storage, init_storages
from yarl import URL

from src.config import config
from src.config.models import (
    DbConfig,
    DbSSLConfig,
    LocalStorageConfig,
    MemoryStorageConfig,
    S3StorageConfig,
    StorageConfig,
)

logger = getLogger("bot").getChild("database")

# Typed alias: Tortoise's expand_db_url has incomplete type stubs.
_expand_db_url: Callable[[str], dict[str, Any]] = expand_db_url  # pyright: ignore[reportUnknownVariableType]


def is_sqlite_url(url: str) -> bool:
    """Check if a database URL uses SQLite (which doesn't support SSL)."""
    return url.startswith("sqlite://")


def create_ssl_context(ssl_config: DbSSLConfig) -> ssl.SSLContext:
    """Create an SSL context from the given configuration."""
    ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ssl_context.check_hostname = True
    ssl_context.verify_mode = ssl.CERT_REQUIRED

    if ssl_config.cert_path is not None:
        cert_path = Path(ssl_config.cert_path)
        if not cert_path.exists():
            raise FileNotFoundError(f"Database SSL certificate not found: {cert_path}")
        ssl_context.load_verify_locations(cafile=str(cert_path))

    if ssl_config.system_certs:
        ssl_context.load_default_certs(ssl.Purpose.SERVER_AUTH)
    elif ssl_config.cert_path is None:
        raise ValueError("SSL requires either cert_path or system_certs=True")

    return ssl_context


def apply_params(uri: str, params: dict[str, Any] | None) -> str:
    """Append query parameters to a database URL.

    ``database`` replaces the URL path (Tortoise gives the path priority
    over query params). ``ssl`` is skipped — TLS is configured separately.
    """
    if not params:
        return uri

    url = URL(uri)
    # yarl's with_path() clears the query string — capture it first.
    existing_query = dict(url.query)

    if (database := params.get("database")) is not None:
        url = url.with_path(f"/{database}")

    new_query = {
        key: str(value) for key, value in params.items() if key not in ("database", "ssl") and value is not None
    }
    merged_query = {**existing_query, **new_query}
    if merged_query:
        url = url.with_query(merged_query)

    return str(url)


def _build_connection(url: str, ssl_context: ssl.SSLContext | None) -> str | dict[str, Any]:
    """Build a Tortoise connection config from a URL.

    Without SSL the URL string is passed through as-is. With SSL the URL
    is expanded and the context is injected into the credentials.
    """
    if ssl_context is None:
        return url
    db_info = _expand_db_url(url)
    db_info["credentials"]["ssl"] = ssl_context
    return db_info


def _build_connections() -> tuple[dict[str, str], dict[str, str | dict[str, Any]]]:
    """Build the app-to-connection mapping and connection configs.

    Extra apps inherit the top-level URL, params, and SSL config, with
    app-level values taking priority. Apps sharing the same (url, ssl)
    pair share a single connection.
    """
    default_ssl = config.db.ssl
    base_params = config.db.params or {}
    default_url = apply_params(config.db.url, base_params)

    # Resolve each app's effective (url, ssl) pair.
    # SQLite doesn't support SSL, so strip any SSL config for SQLite URLs.
    if is_sqlite_url(default_url) and default_ssl is not None and default_ssl.enabled:
        logger.warning("SSL configuration is ignored for SQLite database URLs (SQLite does not support TLS)")
    app_targets: dict[str, tuple[str, DbSSLConfig | None]] = {
        "models": (default_url, None if is_sqlite_url(default_url) else default_ssl)
    }
    for app_name, app_config in config.db.extra_apps.items():
        params = {**base_params, **(app_config.params or {})}
        url = apply_params(app_config.url or config.db.url, params)
        ssl_cfg = app_config.ssl if app_config.ssl is not None else default_ssl
        if is_sqlite_url(url):
            if ssl_cfg is not None and ssl_cfg.enabled:
                logger.warning(
                    f"SSL configuration is ignored for SQLite URL of app '{app_name}' (SQLite does not support TLS)"
                )
            ssl_cfg = None
        app_targets[app_name] = (url, ssl_cfg)

    # Create one SSL context per unique configuration.
    ssl_contexts: dict[str, ssl.SSLContext] = {}
    if config.db.enabled:
        for _, ssl_cfg in app_targets.values():
            if ssl_cfg is None or not ssl_cfg.enabled:
                continue
            key = f"{ssl_cfg.cert_path}:{ssl_cfg.system_certs}"
            if key not in ssl_contexts:
                ssl_contexts[key] = create_ssl_context(ssl_cfg)

    # Group apps by (url, ssl_key) so identical targets share a connection.
    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    for app_name, (url, ssl_cfg) in app_targets.items():
        ssl_key = f"{ssl_cfg.cert_path}:{ssl_cfg.system_certs}" if ssl_cfg and ssl_cfg.enabled else ""
        groups[(url, ssl_key)].append(app_name)

    app_connection: dict[str, str] = {}
    connection_config: dict[str, str | dict[str, Any]] = {}
    for i, ((url, ssl_key), apps) in enumerate(groups.items()):
        name = "default" if "models" in apps else f"connection_{i}"
        connection_config[name] = _build_connection(url, ssl_contexts.get(ssl_key))
        for app in apps:
            app_connection[app] = name

    return app_connection, connection_config


APP_CONNECTION_MAPPING, CONNECTION_CONFIG_MAPPING = _build_connections()


def get_apps() -> dict[str, dict[str, Any]]:
    apps: dict[str, dict[str, Any]] = {
        app_name: {
            "models": app.models,
            "default_connection": APP_CONNECTION_MAPPING[app_name],
        }
        for app_name, app in config.db.extra_apps.items()
    }
    apps["models"] = {
        "models": ["src.database.models"],
        "default_connection": "default",
        "migrations": "src.database.migrations.models",
    }
    return apps


TORTOISE_ORM = {
    "connections": CONNECTION_CONFIG_MAPPING,
    "apps": get_apps(),
}


def to_storage(cfg: StorageConfig) -> Storage:
    """Convert a storage configuration to its `tortoise_extensions` counterpart."""
    match cfg:
        case S3StorageConfig():
            return S3Storage(**cfg.model_dump(exclude={"type"}))
        case MemoryStorageConfig():
            return MemoryStorage()
        case LocalStorageConfig(path=path):
            return LocalStorage(path=path)


def get_s3_storages(db: DbConfig) -> dict[str, Storage]:
    """Build the storages used by `S3Field`, keyed by Tortoise app name.

    The main app (`models`) uses `db.s3`. Each extra app uses its own `s3`,
    falling back to `db.s3`.
    """
    apps = {"models": db.s3} | {name: app.s3 or db.s3 for name, app in db.extra_apps.items()}
    return {name: to_storage(cfg) for name, cfg in apps.items() if cfg is not None}


async def _aerich_table_exists(connection: BaseDBAsyncClient) -> bool:
    """Check for the legacy Aerich table using the connection's dialect."""
    dialect = connection.capabilities.dialect
    if dialect == "sqlite":
        query = "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?"
    elif dialect == "postgres":
        query = (
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = $1"
        )
    else:
        raise ValueError(f"Cannot check for Aerich state on unsupported database dialect: {dialect}")
    rows = cast("Sequence[object]", (await connection.execute_query(query, ["aerich"]))[1])
    return bool(rows)


async def _fake_aerich_baselines(migration_apps: list[str]) -> None:
    """Fake baseline migrations and drop Aerich state on affected connections."""
    await Tortoise.init(config=TORTOISE_ORM, init_connections=False)
    apps_by_connection: dict[str, list[str]] = defaultdict(list)
    for app_label in migration_apps:
        app_config = cast("dict[str, object]", TORTOISE_ORM["apps"][app_label])
        connection_name = str(app_config.get("default_connection", "default"))
        apps_by_connection[connection_name].append(app_label)

    aerich_apps: dict[str, list[str]] = {
        connection_name: app_labels
        for connection_name, app_labels in apps_by_connection.items()
        if await _aerich_table_exists(get_connection(connection_name))
    }

    for connection_name, app_labels in aerich_apps.items():
        for app_label in app_labels:
            await migrate(
                config=TORTOISE_ORM,
                app_labels=[app_label],
                target=f"{app_label}.0001_initial",
                fake=True,
            )
        connection = get_connection(connection_name)
        await connection.execute_script('DROP TABLE IF EXISTS "aerich"')
        logger.info(f"Fake-applied Tortoise baseline and dropped Aerich state on '{connection_name}'")


async def init() -> None:
    migration_apps = [label for label, app_cfg in TORTOISE_ORM["apps"].items() if "migrations" in app_cfg]
    if migration_apps:
        if config.db.migrate_from_aerich:
            await _fake_aerich_baselines(migration_apps)
        await migrate(config=TORTOISE_ORM, app_labels=migration_apps)
    await Tortoise.init(config=TORTOISE_ORM)
    if storages := get_s3_storages(config.db):
        init_storages(storages)
        logger.info(f"Initialized S3 storages: {', '.join(storages)}")


async def shutdown() -> None:
    await Tortoise.close_connections()


__all__ = ["APP_CONNECTION_MAPPING", "init", "shutdown"]
