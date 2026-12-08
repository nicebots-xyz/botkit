# SPDX-License-Identifier: MIT
# Copyright: 2024-2026 NiceBots.xyz
# ruff: noqa: S105

import asyncio
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any, cast, override

import pytest
import sentry_sdk
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

from src.custom import CustomBot
from src.extensions.nice_errors.patch import (
    ADDITIONAL_DENYLIST,
    DEFAULT_SCRUB_REGEXP,
    deep_walk_dict,
    iter_frame_vars,
    patch,
)

if TYPE_CHECKING:
    from sentry_sdk.types import Event

DSN = "https://public@o0.ingest.sentry.io/0"
CDN_URL = "https://cdn.discordapp.com/attachments/1/2/file.png?ex=a&hm=b"


class _MemoryTransport(Transport):
    """Transport that keeps the sent events in memory instead of sending them."""

    events: list[dict[str, object]] = []  # noqa: RUF012

    @override
    def capture_envelope(self, envelope: Envelope) -> None:
        """Store every event of the envelope.

        Args:
            envelope: The envelope sent by the client.

        """
        for item in envelope.items:
            if item.type == "event" and item.payload.json is not None:
                self.events.append(cast("dict[str, object]", item.payload.json))


@pytest.fixture
def sentry_events(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[dict[str, object]], list[dict[str, object]]]]:
    """Provide a function that runs `patch` with a Sentry DSN and returns the sent events.

    Args:
        monkeypatch: The pytest monkeypatch fixture.

    Yields:
        A function taking the sentry config and returning the list the sent events are added to.

    """
    _MemoryTransport.events = []
    original_init = sentry_sdk.init

    def init(**kwargs: Any) -> object:  # pyright: ignore[reportExplicitAny]
        return original_init(transport=_MemoryTransport, **kwargs)

    monkeypatch.setattr(sentry_sdk, "init", init)
    # `patch` replaces it, let monkeypatch restore the original after the test.
    monkeypatch.setattr(CustomBot, "_run_event", CustomBot._run_event)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]

    def run(sentry_config: dict[str, object]) -> list[dict[str, object]]:
        asyncio.run(patch({"sentry": {"dsn": DSN, **sentry_config}}))
        return _MemoryTransport.events

    yield run

    sentry_sdk.get_client().close()
    sentry_sdk.get_global_scope().set_client(None)


def _last_frame_vars(event: dict[str, object]) -> dict[str, object]:
    exception = cast("dict[str, list[dict[str, Any]]]", event["exception"])  # pyright: ignore[reportExplicitAny]
    return cast("dict[str, object]", exception["values"][0]["stacktrace"]["frames"][-1]["vars"])


def _capture(func: Callable[[], None]) -> None:
    try:
        func()
    except RuntimeError:
        sentry_sdk.capture_exception()
    sentry_sdk.flush(timeout=5)


def _upper(_: str, value: object) -> object:
    return value.upper() if isinstance(value, str) else value


def test_deep_walk_dict_applies_to_every_leaf() -> None:
    """Test that nested dicts, lists and lists of lists are all walked."""
    d: dict[str, object] = {"a": "x", "b": {"c": "y", "d": [["z"], {"e": "w"}]}, "n": 1}

    result = deep_walk_dict(d, _upper)

    assert result is d
    assert d == {"a": "X", "b": {"c": "Y", "d": [["Z"], {"e": "W"}]}, "n": 1}


def test_deep_walk_dict_passes_list_key_to_items() -> None:
    """Test that list items are given the key of their list."""
    seen: list[tuple[str, object]] = []

    def record(key: str, value: object) -> object:
        seen.append((key, value))
        return value

    deep_walk_dict({"items": [1, [2]], "other": 3}, record)

    assert seen == [("items", 1), ("items", 2), ("other", 3)]


def test_iter_frame_vars_yields_exception_and_thread_frames() -> None:
    """Test that frame vars come from both exception and thread stack traces, skipping frames without vars."""
    exception_vars = {"a": 1}
    thread_vars = {"b": 2}
    event = cast(
        "Event",
        cast(
            "object",
            {
                "exception": {"values": [{"stacktrace": {"frames": [{"vars": exception_vars}, {"lineno": 1}]}}]},
                "threads": {"values": [{"stacktrace": {"frames": [{"vars": thread_vars}]}}, {"id": 1}]},
            },
        ),
    )

    assert list(iter_frame_vars(event)) == [exception_vars, thread_vars]


def test_iter_frame_vars_handles_event_without_stack_traces() -> None:
    """Test that an event without exception or threads yields nothing."""
    assert list(iter_frame_vars(cast("Event", cast("object", {"message": "hello"})))) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (CDN_URL, "****"),
        (f"see {CDN_URL} now", "see **** now"),
        (f"({CDN_URL}).", "(****)."),
        ("https://media.discordapp.net/a/b.png?ex=1&hm=2, next", "****, next"),
        ("cdn.discordapp.com/a/b", "****"),
        ("https://example.com/a", "https://example.com/a"),
        ("https://discordapp.com/", "https://discordapp.com/"),
    ],
)
def test_scrub_regexp(text: str, expected: str) -> None:
    """Test which Discord URLs the scrub regexp replaces.

    Args:
        text: The input string.
        expected: The scrubbed string.

    """
    for exp in DEFAULT_SCRUB_REGEXP:
        text = exp.sub("****", text)
    assert text == expected


def test_before_send_filters_exact_denylist_names_only(
    sentry_events: Callable[[dict[str, object]], list[dict[str, object]]],
) -> None:
    """Test that `ADDITIONAL_DENYLIST` filters exact variable names and not names containing them."""
    events = sentry_events({})

    def boom(*args: object, **kwargs: object) -> None:
        t = "translation"
        event_name = "on_message"
        json_data = "data"
        _ = (args, kwargs, t, event_name, json_data)
        raise RuntimeError

    _capture(lambda: boom(1, key=2))

    frame_vars = _last_frame_vars(events[0])
    for name in ("args", "kwargs", "t"):
        assert name in ADDITIONAL_DENYLIST
        assert frame_vars[name] == "[Filtered]"
    assert frame_vars["event_name"] == "'on_message'"
    assert frame_vars["json_data"] == "'data'"


def test_before_send_keeps_partial_sentry_terms(
    sentry_events: Callable[[dict[str, object]], list[dict[str, object]]],
) -> None:
    """Test that the default and configured denylists still filter by partial name."""
    events = sentry_events({"denylist": ["custom"]})

    def boom() -> None:
        api_token = "secret"
        my_custom_var = "hidden"
        harmless = "shown"
        _ = (api_token, my_custom_var, harmless)
        raise RuntimeError

    _capture(boom)

    frame_vars = _last_frame_vars(events[0])
    assert frame_vars["api_token"] == "'[Filtered]'"
    assert frame_vars["my_custom_var"] == "'[Filtered]'"
    assert frame_vars["harmless"] == "'shown'"


def test_before_send_scrubs_urls_everywhere(
    sentry_events: Callable[[dict[str, object]], list[dict[str, object]]],
) -> None:
    """Test that Discord URLs are scrubbed from frame vars, the exception message and breadcrumbs."""
    events = sentry_events({})

    def boom() -> None:
        url = f"see {CDN_URL} now"
        nested = {"a": [url, {"b": url}, [[url]]]}
        _ = nested
        raise RuntimeError(f"failed on {CDN_URL}")

    sentry_sdk.add_breadcrumb(message=f"fetched {CDN_URL}")
    _capture(boom)

    event = events[0]
    frame_vars = _last_frame_vars(event)
    scrubbed = "'see **** now'"
    assert frame_vars["url"] == scrubbed
    assert frame_vars["nested"] == {"a": [scrubbed, {"b": scrubbed}, [[scrubbed]]]}
    assert "cdn.discordapp.com" not in str(event)


def test_patch_without_dsn_skips_sentry(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that `patch` does not initialize Sentry without a DSN but still patches `_run_event`."""
    monkeypatch.setattr(CustomBot, "_run_event", CustomBot._run_event)  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
    original = CustomBot._run_event  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]

    asyncio.run(patch({"sentry": {}}))

    assert not sentry_sdk.get_client().is_active()
    assert CustomBot._run_event is not original  # noqa: SLF001  # pyright: ignore[reportPrivateUsage]
