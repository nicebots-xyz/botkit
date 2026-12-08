# SPDX-License-Identifier: MIT
# Copyright: 2024-2026 NiceBots.xyz

import asyncio
from collections.abc import Callable, Coroutine, Iterator
import re
from typing import TYPE_CHECKING, Any, cast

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


DEFAULT_DENYLIST: frozenset[str] = frozenset(
    {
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
    }
)

ADDITIONAL_DENYLIST: frozenset[str] = frozenset(
    {
        "kwargs",  # ? do we want ?
        "args",  # ? do we want ?
        # we don't want those, they fill the events
        "translations",
        "t",
        "headers",
        "json",
    }
)

DEFAULT_PII_DENYLIST: frozenset[str] = frozenset(
    {
        "x_forwarded_for",
        "x_real_ip",
        "ip_address",
        "remote_addr",
    }
)

DEFAULT_SCRUB_REGEXP: list[re.Pattern[str]] = [
    re.compile(
        r"((?:https?://)?(?:www\.)?(?:(?:cdn|media)\.)?discordapp\.(?:com|net)/)"
        + r"""([^\s<>"']+?)"""
        + r"""(?=[)\]*.,;:!?]*(?:[\s<>"']|$))""",
        re.IGNORECASE,
    )
]


def deep_walk_dict(d: dict[str, object], application: Callable[[str, object], object]) -> dict[str, object]:
    def walk(key: str, value: object) -> object:
        if isinstance(value, dict):
            return deep_walk_dict(cast("dict[str, object]", value), application)
        if isinstance(value, list):
            return [walk(key, e) for e in cast("list[object]", value)]
        return application(key, value)

    for key, value in d.items():
        d[key] = walk(key, value)
    return d


def iter_frame_vars(event: "Event") -> Iterator[dict[str, object]]:
    """Yield the variables of every stack frame of an event.

    Args:
        event: The Sentry event.

    Yields:
        The ``vars`` dict of each frame from the exception and thread stack traces.

    """
    for container in (event.get("exception"), event.get("threads")):
        for value in (container or {}).get("values", []):
            stacktrace = cast("dict[str, object]", value.get("stacktrace") or {})
            for frame in cast("list[dict[str, object]]", stacktrace.get("frames") or []):
                if frame_vars := frame.get("vars"):
                    yield cast("dict[str, object]", frame_vars)


async def patch(config: dict[str, Any]) -> None:
    sentry_sdk = None
    if (sentry_config := config.get("sentry", {})).get("dsn"):
        import sentry_sdk  # noqa: PLC0415
        from sentry_sdk.integrations.asyncio import AsyncioIntegration  # noqa: PLC0415
        from sentry_sdk.integrations.logging import LoggingIntegration  # noqa: PLC0415

        def regexp_replaces(value: str) -> str:
            """Replace every match of the scrub regexps.

            Args:
                value: The string to scrub.

            Returns:
                The scrubbed string.

            """
            for exp in DEFAULT_SCRUB_REGEXP:
                value = exp.sub("****", value)
            return value

        def before(event: "Event", hint: "Hint") -> "Event | None":  # noqa: ARG001  # pyright: ignore[reportUnusedParameter]
            for frame_vars in iter_frame_vars(event):
                for name in frame_vars.keys() & ADDITIONAL_DENYLIST:
                    frame_vars[name] = "[Filtered]"
            deep_walk_dict(
                cast("dict[str, object]", cast("object", event)),
                lambda _, v: regexp_replaces(v) if isinstance(v, str) else v,
            )
            return event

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
                    "terms": [*DEFAULT_PII_DENYLIST, *DEFAULT_DENYLIST, *(sentry_config.get("denylist") or ())],
                },
            },
            before_send=before,
        )
        logger.success("Sentry SDK initialized")

    CustomBot._run_event = _run_event  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    logger.success("Patched CustomBot._run_event")
