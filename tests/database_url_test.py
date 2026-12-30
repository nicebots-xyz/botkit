# SPDX-License-Identifier: MIT
# Copyright: 2024-2026 NiceBots.xyz

from tortoise.backends.base.config_generator import expand_db_url

from src.database.config import apply_params

MAIN_URL = "postgres://user:pass@host:5432/main"


def test_params_database_replaces_url_database() -> None:
    """Test that `params.database` keeps the URL's credentials but switches database."""
    credentials = expand_db_url(apply_params(MAIN_URL, {"database": "analytics"}))["credentials"]
    assert credentials == expand_db_url(MAIN_URL)["credentials"] | {"database": "analytics"}


def test_params_database_keeps_url_query() -> None:
    """Test that `params.database` replaces the path while keeping existing query params."""
    url = apply_params(MAIN_URL + "?command_timeout=10", {"database": "analytics"})
    credentials = expand_db_url(url)["credentials"]
    # command_timeout stays a string: Tortoise's expand_db_url does not cast it.
    assert credentials == expand_db_url(MAIN_URL)["credentials"] | {
        "database": "analytics",
        "command_timeout": "10",
    }


def test_apply_params_no_params() -> None:
    """Test that apply_params is a no-op when params is None."""
    assert apply_params(MAIN_URL, None) == MAIN_URL


def test_apply_params_empty_params() -> None:
    """Test that apply_params is a no-op when params is empty."""
    assert apply_params(MAIN_URL, {}) == MAIN_URL


def test_apply_params_skips_none_values() -> None:
    """Test that None values are not appended to the URL."""
    assert apply_params(MAIN_URL, {"database": None}) == MAIN_URL
