# SPDX-License-Identifier: MIT
# Copyright: 2024-2026 NiceBots.xyz

import asyncio
from collections.abc import Callable, Coroutine
import re
from typing import TYPE_CHECKING, Any

from src.custom import CustomBot
from src.log import logger as base_logger

if TYPE_CHECKING:
    from sentry_sdk.types import Event, Hint

logger = base_logger.getChild("nice_errors")


async def _run_event(
    self: CustomBot,
    coro: Callable[..., Coroutine[Any, Any, Any]],
    event_name: str,
    *args: Any,
    **kwargs: Any,
) -> None:
    try:
        await coro(*args, **kwargs)
    except asyncio.CancelledError:
        pass
    except Exception as exc:  # noqa: BLE001
        try:  # noqa: SIM105
            await self.on_error(event_name, *args, **kwargs, exc=exc)
        except asyncio.CancelledError:
            pass


DEFAULT_DENYLIST = [
    "password",
    "passwd",
    "secret",
    "api_key",
    "apikey",
    "auth",
    "credentials",
    "mysql_pwd",
    "privatekey",
    "private_key",
    "token",
    "session",
    "cookie",
    "authorization",
    "proxy-authorization",
    "x_api_key",
    "aiohttp_session",
]

ADDITIONAL_DENYLIST = [
    "kwargs",  # ? do we want ?
    "args",  # ? do we want ?
    # we don't want those, they fill the events
    "translations",
    "t",
    "headers",
    "json",
]

DEFAULT_PII_DENYLIST = [
    "x_forwarded_for",
    "x_real_ip",
    "ip_address",
    "remote_addr",
]

DEFAULT_SCRUB_REGEXP: list[re.Pattern[str]] = [
    re.compile(
        r"((?:https?://)?(?:www\.)?(?:(?:cdn|media)\.)?discordapp\.(?:com|net)/)"
        + r"""([^\s<>"']+?)"""
        + r"""(?=[)\]*.,;:!?]*(?:[\s<>"']|$))""",
        re.IGNORECASE,
    )
]

type RecurseDict[D: object] = dict[str, D | RecurseDict[D]]


def deep_walk_dict[D: RecurseDict[object], T: object](d: D, application: Callable[[str, T], T]) -> D:
    for key, value in d.items():
        if isinstance(value, dict):
            d[key] = deep_walk_dict(value, application)  # pyright: ignore[reportUnknownArgumentType]
        elif isinstance(value, list):
            for i, e in enumerate(value):  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
                if isinstance(e, dict):
                    value[i] = deep_walk_dict(e, application)  # pyright: ignore[reportUnknownArgumentType]
            d[key] = value
        else:
            d[key] = application(key, value)  # pyright: ignore[reportArgumentType]
    return d


async def patch(config: dict[str, Any]) -> None:
    sentry_sdk = None
    if (sentry_config := config.get("sentry", {})).get("dsn"):
        import sentry_sdk  # noqa: PLC0415
        from sentry_sdk.integrations.asyncio import AsyncioIntegration  # noqa: PLC0415
        from sentry_sdk.integrations.logging import LoggingIntegration  # noqa: PLC0415

        def regexp_replaces(value: str) -> str:
            for exp in DEFAULT_SCRUB_REGEXP:
                value, *_ = exp.sub("****", value)
            return value

        def before(event: Event, hint: Hint) -> Event | None:
            return deep_walk_dict(event, lambda k, v: regexp_replaces(v) if isinstance(v, str) and k == "vars" else v)  # pyright: ignore[reportUnknownVariableType, reportArgumentType]

        sentry_sdk.init(
            dsn=sentry_config["dsn"],
            environment=sentry_config.get("environment", "production"),
            integrations=[
                AsyncioIntegration(),
                LoggingIntegration(),
            ],
            data_collection={
                "stack_frame_variables": {
                    "mode": "denylist",
                    "terms": [*DEFAULT_PII_DENYLIST, *DEFAULT_DENYLIST, *ADDITIONAL_DENYLIST, *(sentry_config.get("denylist") or ())],
                },
            },
            before_send=before,
        )
        logger.success("Sentry SDK initialized")

    CustomBot._run_event = _run_event  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    logger.success("Patched CustomBot._run_event")
