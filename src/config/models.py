# SPDX-License-Identifier: MIT
# Copyright: 2024-2026 NiceBots.xyz


from typing import Annotated, Literal, overload

from pydantic import BaseModel, Discriminator, Tag

type Extension = dict[str, object]


class RedisConfig(BaseModel):
    host: str
    port: int
    password: str | None = None
    db: int
    ssl: bool


class CacheConfig(BaseModel):
    type: Literal["memory", "redis"] = "memory"
    redis: RedisConfig | None = None


class SlashConfig(BaseModel):
    enabled: bool = True

    def __bool__(self) -> bool:
        return self.enabled


class RestConfig(BaseModel):
    enabled: bool = False
    health: bool = False
    host: str = "0.0.0.0"  # noqa: S104
    port: int = 6000

    def __bool__(self) -> bool:
        return self.enabled


class BotConfig(BaseModel):
    token: str
    public_key: str | None = None
    slash: SlashConfig = SlashConfig(enabled=False)
    cache: CacheConfig = CacheConfig()
    rest: RestConfig = RestConfig()
    cache_app_emojis: bool = True


class LoggingConfig(BaseModel):
    level: Literal["DEBUG", "INFO", "WARNING", "SUCCESS", "ERROR", "CRITICAL"] = "INFO"
    console: bool = True
    file: bool = False
    directory: str = "logs"


class UseConfig(BaseModel):
    bot: bool = True
    backend: bool = False


class BackendConfig(BaseModel):
    host: str = "0.0.0.0"  # noqa: S104
    port: int = 5000
    access_log: bool = True
    server_header: bool = False


class S3StorageConfig(BaseModel):
    type: Literal["s3"] = "s3"
    endpoint: str
    bucket: str
    access_key: str
    secret_key: str
    region: str | None = None
    ssl: bool = True


class MemoryStorageConfig(BaseModel):
    type: Literal["memory"]


class LocalStorageConfig(BaseModel):
    type: Literal["local"]
    path: str


def _storage_type(value: object) -> str:
    if isinstance(value, dict):
        return str(value.get("type", "s3"))  # pyright: ignore[reportUnknownArgumentType]
    return str(getattr(value, "type", "s3"))


StorageConfig = Annotated[
    Annotated[S3StorageConfig, Tag("s3")]
    | Annotated[MemoryStorageConfig, Tag("memory")]
    | Annotated[LocalStorageConfig, Tag("local")],
    Discriminator(_storage_type),
]


class DbSSLConfig(BaseModel):
    """SSL/TLS configuration for database connections.

    When ``enabled`` is set, the connection uses verified TLS. A custom CA
    certificate can be provided via ``cert_path``. By default, only the custom
    certificate is trusted (``system_certs=False``); set ``system_certs=True``
    to also trust the system CA bundle alongside it.
    """

    enabled: bool = False
    cert_path: str | None = None
    system_certs: bool = False


class DbExtraApp(BaseModel):
    url: str | None = None
    params: dict[str, object] | None = None
    models: list[str] = []
    s3: StorageConfig | None = None
    ssl: DbSSLConfig | None = None


class DbConfig(BaseModel):
    url: str
    enabled: bool = True
    params: dict[str, object] | None = None
    extra_apps: dict[str, DbExtraApp] = {}
    s3: StorageConfig | None = None
    ssl: DbSSLConfig | None = None


class Config(BaseModel):
    db: DbConfig = DbConfig(url="", enabled=False)
    bot: BotConfig = BotConfig(token="")
    backend: BackendConfig = BackendConfig()
    logging: LoggingConfig = LoggingConfig()
    use: UseConfig = UseConfig()
    extensions: dict[str, Extension] = {}

    @overload
    def get_extension(self, name: str, default: None) -> tuple[str, Extension]: ...

    @overload
    def get_extension[T](self, name: str, default: T) -> tuple[str, Extension | T]: ...

    def get_extension[T](self, name: str, default: T | None = None) -> tuple[str, Extension | T]:
        if name in self.extensions:
            return name, self.extensions[name]
        if (name := name.replace("_", "-")) in self.extensions:
            return name, self.extensions[name]
        if default is not None:
            return name, default
        raise KeyError(f"Extension {name} not found in config")
