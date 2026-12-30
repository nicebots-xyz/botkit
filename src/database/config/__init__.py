# SPDX-License-Identifier: MIT
# Copyright: 2024-2026 NiceBots.xyz


import ssl
from collections import defaultdict
from logging import getLogger
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from tortoise import Tortoise
from tortoise.backends.base.config_generator import expand_db_url  # pyright: ignore[reportUnknownVariableType]
from tortoise.migrations.api import migrate
from tortoise_extensions.s3 import LocalStorage, MemoryStorage, S3Storage, Storage, init_storages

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


def create_ssl_context(ssl_config: DbSSLConfig) -> ssl.SSLContext:
    """Create an SSL context from the given configuration.

    When ``cert_path`` is set, that CA certificate is loaded. By default
    (``system_certs=False``) only the custom certificate is trusted; set
    ``system_certs=True`` to also trust the system CA bundle.
    """
    ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ssl_context.check_hostname = True
    ssl_context.verify_mode = ssl.CERT_REQUIRED

    if ssl_config.cert_path is not None:
        cert_path = Path(ssl_config.cert_path)
        if not cert_path.exists():
            raise FileNotFoundError(f"Database SSL certificate not found: {cert_path}")
        logger.debug(f"Loading SSL certificate from: {cert_path}")
        ssl_context.load_verify_locations(cafile=str(cert_path))

    if ssl_config.system_certs:
        ssl_context.load_default_certs(ssl.Purpose.SERVER_AUTH)
        logger.debug("System CA certificates loaded alongside custom cert")
    elif ssl_config.cert_path is None:
        raise ValueError("SSL requires either cert_path or system_certs=True")

    logger.debug(
        f"SSL context created: verify_mode={ssl_context.verify_mode}, check_hostname={ssl_context.check_hostname}"
    )
    return ssl_context


def apply_params(uri: str, params: dict[str, Any] | None) -> str:
    """Append extra query parameters to a database URL.

    The ``database`` param is handled specially: it replaces the URL path
    rather than being appended as a query param, because Tortoise's
    ``expand_db_url`` gives the URL path priority over query params.
    The ``ssl`` param is skipped: TLS is configured via ``DbSSLConfig``.
    """
    if params is None:
        return uri

    database = params.get("database")
    if database is not None:
        parsed = urlparse(uri)
        uri = parsed._replace(path=f"/{database}").geturl()

    first: bool = "?" not in uri
    for param, value in params.items():
        if param in ("database", "ssl"):
            continue
        if value is not None:
            uri += f"{'?' if first else '&'}{param}={value}"
            first = False
    return uri


def merge_params(base: dict[str, Any] | None, override: dict[str, Any] | None) -> dict[str, Any] | None:
    """Merge two param dicts, with ``override`` taking priority over ``base``.

    Returns ``None`` when both are empty so ``apply_params`` short-circuits.
    """
    merged = {**(base or {}), **(override or {})}
    return merged or None


def validate_params(params: dict[str, Any] | None, context: str) -> None:
    """Validate that merged params don't contain incompatible combinations.

    Raises:
        ValueError: If a known incompatible pair is detected.

    """
    if params is None:
        return

    for min_key, max_key in (("min_size", "max_size"), ("minsize", "maxsize")):
        min_val = params.get(min_key)
        max_val = params.get(max_key)
        if min_val is None or max_val is None:
            continue
        try:
            min_int = int(min_val)
            max_int = int(max_val)
        except (TypeError, ValueError) as e:
            raise ValueError(f"{context}: {min_key} and {max_key} must be integers") from e
        if min_int > max_int:
            raise ValueError(f"{context}: {min_key}={min_val} exceeds {max_key}={max_val}")


def _ssl_key(ssl_cfg: DbSSLConfig | None) -> str:
    """Return a cache key identifying an SSL configuration."""
    if ssl_cfg is None or not ssl_cfg.enabled:
        return ""
    return f"{ssl_cfg.cert_path}:{ssl_cfg.system_certs}"


def _build_connection(url: str, ssl_context: ssl.SSLContext | None) -> str | dict[str, Any]:
    """Build a Tortoise connection config from a URL.

    Without SSL, the URL string is passed directly — Tortoise expands it
    natively via ``expand_db_url`` (scheme detection, credential parsing,
    query param casting). With SSL, the URL is expanded and the SSL context
    is injected into the credentials.
    """
    if ssl_context is None:
        return url
    db_info: dict[str, Any] = expand_db_url(url)  # pyright: ignore[reportUnknownVariableType]
    db_info["credentials"]["ssl"] = ssl_context
    return db_info


def _build_connections() -> tuple[dict[str, str], dict[str, str | dict[str, Any]]]:
    """Build the app-to-connection mapping and connection configs.

    Apps sharing the same (url, ssl) pair share a single connection.
    SSL contexts are created once per unique SSL configuration.
    """
    default_ssl = config.db.ssl
    validate_params(config.db.params, "db")
    default_url = apply_params(config.db.url, config.db.params)

    # Resolve each app's effective (url, ssl) pair.
    # Params cascade: top-level params are inherited, app params override.
    app_targets: dict[str, tuple[str, DbSSLConfig | None]] = {"models": (default_url, default_ssl)}
    for app_name, app_config in config.db.extra_apps.items():
        merged = merge_params(config.db.params, app_config.params)
        validate_params(merged, f"extra_apps.{app_name}")
        url = apply_params(app_config.url or config.db.url, merged)
        ssl_cfg = app_config.ssl if app_config.ssl is not None else default_ssl
        app_targets[app_name] = (url, ssl_cfg)

    # Create SSL contexts once per unique configuration.
    ssl_contexts: dict[str, ssl.SSLContext] = {}
    if config.db.enabled:
        seen_keys: set[str] = set()
        for _, ssl_cfg in app_targets.values():
            if ssl_cfg is None or not ssl_cfg.enabled:
                continue
            key = _ssl_key(ssl_cfg)
            if key not in seen_keys:
                seen_keys.add(key)
                ssl_contexts[key] = create_ssl_context(ssl_cfg)

    # Group apps by (url, ssl_key) so identical targets share a connection.
    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    for app_name, (url, ssl_cfg) in app_targets.items():
        groups[(url, _ssl_key(ssl_cfg))].append(app_name)

    app_connection: dict[str, str] = {}
    connection_config: dict[str, str | dict[str, Any]] = {}

    for i, ((url, ssl_key), apps) in enumerate(groups.items()):
        connection_name = "default" if "models" in apps else f"connection_{i}"
        ctx = ssl_contexts.get(ssl_key) if ssl_key else None
        connection_config[connection_name] = _build_connection(url, ctx)
        for app in apps:
            app_connection[app] = connection_name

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
    migration_apps = [label for label, app_cfg in TORTOISE_ORM["apps"].items() if "migrations" in app_cfg]
    if migration_apps:
        await migrate(config=TORTOISE_ORM, app_labels=migration_apps)
    await Tortoise.init(config=TORTOISE_ORM)
    if storages := get_s3_storages(config.db):
        init_storages(storages)
        logger.info(f"Initialized S3 storages: {', '.join(storages)}")


async def shutdown() -> None:
    await Tortoise.close_connections()


__all__ = ["APP_CONNECTION_MAPPING", "init", "shutdown"]
