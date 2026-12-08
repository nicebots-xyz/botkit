# SPDX-License-Identifier: MIT
# Copyright: 2024-2026 NiceBots.xyz


import ssl
from collections import defaultdict
from logging import getLogger
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import aerich
from tortoise import Tortoise
from tortoise_extensions.s3 import LocalStorage, MemoryStorage, S3Storage, Storage, init_storages

from src.config import config
from src.config.models import (
    DbConfig,
    DbExtraApp,
    LocalStorageConfig,
    MemoryStorageConfig,
    S3StorageConfig,
    StorageConfig,
)

logger = getLogger("bot").getChild("database")


def create_ssl_context() -> ssl.SSLContext:
    """Create SSL context for Database connection."""
    cert_paths = [
        Path(__file__).parent.parent.parent / ".postgres" / "root.crt",
        Path.cwd() / ".postgres" / "root.crt",
    ]

    cert_path = None
    for path in cert_paths:
        if path.exists():
            cert_path = path
            break

    if cert_path is None:
        logger.error("Database certificate not found!")
        raise FileNotFoundError("Database SSL certificate not found")

    logger.debug(f"Loading SSL certificate from: {cert_path}")

    with open(cert_path) as f:
        cert_content = f.read()
        logger.debug(f"Certificate loaded, length: {len(cert_content)} bytes")

    ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ssl_context.check_hostname = True
    ssl_context.verify_mode = ssl.CERT_REQUIRED

    ssl_context.load_verify_locations(cafile=str(cert_path))

    logger.debug(
        f"SSL context created: verify_mode={ssl_context.verify_mode}, check_hostname={ssl_context.check_hostname}"
    )
    logger.debug("SSL context will ONLY trust the custom CA cert (no system CAs)")

    return ssl_context


INT_PARAMS = {
    "statement_cache_size",
    "max_cached_statement_lifetime",
    "max_cacheable_statement_size",
    "command_timeout",
}


def parse_postgres_url(url: str) -> dict[str, Any]:
    """Parse postgres URL into credentials dict.

    Returns a dictionary that can contain various types for asyncpg connection.
    Query parameters are added as-is (single values unwrapped from lists).
    """
    parsed = urlparse(url)

    query_params = parse_qs(parsed.query)

    credentials: dict[str, Any] = {
        "host": parsed.hostname,
        "port": parsed.port or 5432,
        "user": parsed.username,
        "password": parsed.password,
        "database": parsed.path.lstrip("/"),
    }

    for key, value in query_params.items():
        if key not in ["ssl", "sslmode"]:  # Skip SSL params
            # Unwrap single-item lists for cleaner values
            raw = value[0] if len(value) == 1 else value
            credentials[key] = int(raw) if key in INT_PARAMS and isinstance(raw, str) and raw.isdigit() else raw

    return credentials


def apply_params(uri: str, params: dict[str, Any] | None) -> str:
    if params is None:
        return uri

    first: bool = "?" not in uri
    for param, value in params.items():
        if param == "ssl":
            continue
        if value is not None:
            uri += f"{'?' if first else '&'}{param}={value}"
            first = False
    return uri


def use_ssl(params: dict[str, object] | None, default: bool = False) -> bool:
    """Tell whether a connection should use verified TLS.

    Args:
        params: The connection params, possibly holding an `ssl` key.
        default: The value used when `params` has no `ssl` key.

    Returns:
        Whether the connection should use the SSL context.

    """
    if params is None or "ssl" not in params:
        return default
    return bool(params["ssl"])


def replace_database(url: str, database: str | None) -> str:
    """Point a connection URL at another database on the same server.

    Args:
        url: The connection URL, whose host, credentials and query are kept.
        database: The database to use instead of the one in `url`, or `None` to keep it.

    Returns:
        The URL with its path replaced by `database`.

    """
    if database is None:
        return url
    return urlparse(url)._replace(path="/" + database).geturl()


def get_app_url(app: DbExtraApp, db: DbConfig) -> tuple[str, bool]:
    """Build the connection URL of an extra app and tell whether it uses SSL.

    Args:
        app: The extra app configuration.
        db: The database configuration, whose `url` is used when the app has none.

    Returns:
        The connection URL with the app's database and params applied, and whether it uses SSL.

    """
    url: str = replace_database(app.url or db.url, app.database)
    return apply_params(url, app.params), use_ssl(app.params, use_ssl(db.params))


def get_app_url_mapping() -> dict[str, tuple[str, bool]]:
    return {app_name: get_app_url(app_config, config.db) for app_name, app_config in config.db.extra_apps.items()}


def get_url_apps_mapping() -> dict[tuple[str, bool], list[str]]:
    app_url_mapping: dict[str, tuple[str, bool]] = get_app_url_mapping()
    mapping: dict[tuple[str, bool], list[str]] = defaultdict(list)

    for app_name, app_url in app_url_mapping.items():
        mapping[app_url].append(app_name)

    return mapping


def parse_url_apps_mapping(
    url_apps_mapping: dict[tuple[str, bool], list[str]],
) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    app_connection: dict[str, str] = {}
    connection_config: dict[str, dict[str, Any]] = {}

    default_ssl: bool = use_ssl(config.db.params)
    # A disabled database never connects, so it needs no certificate (tests, local runs without a database).
    needs_ssl: bool = config.db.enabled and (default_ssl or any(ssl_enabled for _, ssl_enabled in url_apps_mapping))
    ssl_context = create_ssl_context() if needs_ssl else None

    for i, ((url, ssl_enabled), apps) in enumerate(url_apps_mapping.items()):
        connection_name = f"connection_{i}"

        credentials = parse_postgres_url(url)
        if ssl_enabled and ssl_context:
            credentials["ssl"] = ssl_context

        logger.debug(f"Connection {connection_name} credentials keys: {list(credentials.keys())}")
        logger.debug(f"SSL in credentials: {'ssl' in credentials}")

        connection_config[connection_name] = {"engine": "tortoise.backends.asyncpg", "credentials": credentials}

        for app in apps:
            app_connection[app] = connection_name

    app_connection["models"] = "default"
    default_url = apply_params(config.db.url, config.db.params)

    logger.debug(f"Default URL (sanitized): {default_url.split('@')[1] if '@' in default_url else 'N/A'}")

    credentials = parse_postgres_url(default_url)
    if default_ssl and ssl_context:
        credentials["ssl"] = ssl_context

    logger.debug(f"Default connection credentials keys: {list(credentials.keys())}")
    logger.debug(f"SSL in credentials: {'ssl' in credentials}")
    if "ssl" in credentials:
        logger.debug(f"SSL value type: {type(credentials['ssl'])}")

    connection_config["default"] = {"engine": "tortoise.backends.asyncpg", "credentials": credentials}

    return app_connection, connection_config


_app_conn_map: dict[str, str]
_conn_cfg_map: dict[str, dict[str, Any]]

_app_conn_map, _conn_cfg_map = parse_url_apps_mapping(get_url_apps_mapping())

APP_CONNECTION_MAPPING: dict[str, str] = _app_conn_map
CONNECTION_CONFIG_MAPPING: dict[str, dict[str, Any]] = _conn_cfg_map


def get_apps() -> dict[str, dict[str, list[str] | str]]:
    apps = {
        app_name: {
            "models": app.models,
            "default_connection": APP_CONNECTION_MAPPING[app_name],
        }
        for app_name, app in config.db.extra_apps.items()
    }
    apps["models"] = {
        "models": ["src.database.models", "aerich.models"],
        "default_connection": "default",
    }
    return apps


TORTOISE_ORM = {
    "connections": CONNECTION_CONFIG_MAPPING,
    "apps": get_apps(),
}


def to_storage(cfg: StorageConfig) -> Storage:
    """Convert a storage configuration to its `tortoise_extensions` counterpart.

    Args:
        cfg: The storage configuration.

    Returns:
        The matching S3, memory or local storage.

    """
    match cfg:
        case S3StorageConfig():
            return S3Storage(**cfg.model_dump(exclude={"type"}))
        case MemoryStorageConfig():
            return MemoryStorage()
        case LocalStorageConfig(path=path):
            return LocalStorage(path=path)


def get_s3_storages(db: DbConfig) -> dict[str, Storage]:
    """Build the storages used by `S3Field`, keyed by Tortoise app name.

    The main app (`models`) uses `db.s3`. Each extra app uses its own `s3`, falling back to `db.s3`.

    Args:
        db: The database configuration.

    Returns:
        The storages to register, without apps that have no configuration.

    """
    apps = {"models": db.s3} | {name: app.s3 or db.s3 for name, app in db.extra_apps.items()}
    return {name: to_storage(cfg) for name, cfg in apps.items() if cfg is not None}


async def init() -> None:
    command = aerich.Command(
        TORTOISE_ORM,
        app="models",
        location="./src/database/migrations/",
    )
    await command.init()
    migrated = await command.upgrade(run_in_transaction=True)
    logger.success(f"Successfully migrated {migrated} migrations")  # pyright: ignore[reportAttributeAccessIssue]
    await Tortoise.init(config=TORTOISE_ORM)
    if storages := get_s3_storages(config.db):
        init_storages(storages)
        logger.info(f"Initialized S3 storages: {', '.join(storages)}")


async def shutdown() -> None:
    await Tortoise.close_connections()


__all__ = ["APP_CONNECTION_MAPPING", "init", "shutdown"]
