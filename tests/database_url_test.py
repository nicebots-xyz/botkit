# SPDX-License-Identifier: MIT
# Copyright: 2024-2026 NiceBots.xyz

from tortoise.backends.base.config_generator import expand_db_url

from src.database.config import apply_params, is_sqlite_url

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


def test_is_sqlite_url() -> None:
    """SQLite URL detection."""
    assert is_sqlite_url("sqlite://:memory:")
    assert is_sqlite_url("sqlite://test.db")
    assert is_sqlite_url("sqlite:///abs/path/test.db")
    assert not is_sqlite_url("postgres://user:pass@host:5432/db")
    assert not is_sqlite_url("postgresql://user:pass@host:5432/db")
    assert not is_sqlite_url("")


def test_expand_db_url_sqlite_memory() -> None:
    """Tortoise natively expands SQLite in-memory URLs."""
    db_info = expand_db_url("sqlite://:memory:")
    assert db_info["engine"] == "tortoise.backends.sqlite"
    assert db_info["credentials"]["file_path"] == ":memory:"


def test_expand_db_url_sqlite_file() -> None:
    """Tortoise natively expands SQLite file URLs."""
    db_info = expand_db_url("sqlite://test.db")
    assert db_info["engine"] == "tortoise.backends.sqlite"
    assert db_info["credentials"]["file_path"] == "test.db"


def test_apply_params_sqlite_url_unchanged() -> None:
    """apply_params with no params leaves SQLite URLs untouched."""
    assert apply_params("sqlite://:memory:", None) == "sqlite://:memory:"
    assert apply_params("sqlite://:memory:", {}) == "sqlite://:memory:"
