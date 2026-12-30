# SPDX-License-Identifier: MIT
# Copyright: 2024-2026 NiceBots.xyz

from tortoise.backends.base.config_generator import expand_db_url

from src.database.config import apply_params

MAIN_URL = "postgres://user:pass@host:5432/main"


def test_params_database_replaces_url_database() -> None:
    """params.database keeps the URL's credentials but switches database."""
    credentials = expand_db_url(apply_params(MAIN_URL, {"database": "analytics"}))["credentials"]
    assert credentials == expand_db_url(MAIN_URL)["credentials"] | {"database": "analytics"}


def test_params_database_keeps_url_query() -> None:
    """params.database replaces the path while keeping existing query params."""
    url = apply_params(MAIN_URL + "?command_timeout=10", {"database": "analytics"})
    credentials = expand_db_url(url)["credentials"]
    assert credentials == expand_db_url(MAIN_URL)["credentials"] | {
        "database": "analytics",
        "command_timeout": "10",
    }


def test_apply_params_no_params() -> None:
    assert apply_params(MAIN_URL, None) == MAIN_URL


def test_apply_params_empty_params() -> None:
    assert apply_params(MAIN_URL, {}) == MAIN_URL


def test_apply_params_skips_none_values() -> None:
    assert apply_params(MAIN_URL, {"database": None}) == MAIN_URL


def test_apply_params_skips_ssl() -> None:
    """SSL is not appended — TLS is configured via DbSSLConfig."""
    assert apply_params(MAIN_URL, {"ssl": True}) == MAIN_URL


def test_apply_params_multiple_params() -> None:
    url = apply_params(MAIN_URL, {"min_size": 6, "max_size": 20})
    assert "min_size=6" in url
    assert "max_size=20" in url


def test_apply_params_existing_query_string() -> None:
    url = apply_params(MAIN_URL + "?command_timeout=10", {"min_size": 6})
    assert "command_timeout=10" in url
    assert "min_size=6" in url
