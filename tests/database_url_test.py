# SPDX-License-Identifier: MIT
# Copyright: 2024-2026 NiceBots.xyz

import pytest
from tortoise.backends.base.config_generator import expand_db_url

from src.database.config import apply_params, merge_params, validate_params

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


def test_apply_params_skips_ssl() -> None:
    """Test that the ssl param is not appended (handled via DbSSLConfig)."""
    assert apply_params(MAIN_URL, {"ssl": True}) == MAIN_URL


# --- merge_params ---


def test_merge_params_both_none() -> None:
    assert merge_params(None, None) is None


def test_merge_params_base_only() -> None:
    assert merge_params({"a": 1}, None) == {"a": 1}


def test_merge_params_override_only() -> None:
    assert merge_params(None, {"b": 2}) == {"b": 2}


def test_merge_params_override_wins() -> None:
    """App-level params override top-level params on conflict."""
    assert merge_params({"a": 1, "b": 2}, {"b": 3, "c": 4}) == {"a": 1, "b": 3, "c": 4}


def test_merge_params_both_empty() -> None:
    assert merge_params({}, {}) is None


def test_merge_params_cascading_database() -> None:
    """Top-level database is overridden by app-level database."""
    merged = merge_params({"database": "main", "min_size": 6}, {"database": "analytics"})
    assert merged == {"database": "analytics", "min_size": 6}
    url = apply_params(MAIN_URL, merged)
    credentials = expand_db_url(url)["credentials"]
    assert credentials["database"] == "analytics"


# --- validate_params ---


def test_validate_params_none() -> None:
    validate_params(None, "test")


def test_validate_params_empty() -> None:
    validate_params({}, "test")


def test_validate_params_valid_pool_sizes() -> None:
    validate_params({"min_size": 2, "max_size": 10}, "test")


def test_validate_params_equal_pool_sizes() -> None:
    validate_params({"min_size": 5, "max_size": 5}, "test")


def test_validate_params_incompatible_pool_sizes() -> None:
    with pytest.raises(ValueError, match="min_size=10 exceeds max_size=2"):
        validate_params({"min_size": 10, "max_size": 2}, "test")


def test_validate_params_incompatible_mysql_pool_sizes() -> None:
    with pytest.raises(ValueError, match="minsize=10 exceeds maxsize=2"):
        validate_params({"minsize": 10, "maxsize": 2}, "test")


def test_validate_params_only_min() -> None:
    validate_params({"min_size": 10}, "test")


def test_validate_params_only_max() -> None:
    validate_params({"max_size": 2}, "test")


def test_validate_params_cascaded_incompatible() -> None:
    """Inherited min_size clashes with app-level max_size."""
    merged = merge_params({"min_size": 6}, {"max_size": 2})
    with pytest.raises(ValueError, match="min_size=6 exceeds max_size=2"):
        validate_params(merged, "extra_apps.analytics")
