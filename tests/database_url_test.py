# SPDX-License-Identifier: MIT
# Copyright: 2024-2026 NiceBots.xyz

from src.database.config import apply_params, parse_postgres_url

MAIN_URL = "postgres://user:pass@host:5432/main"


def test_params_database_replaces_url_database() -> None:
    """Test that `params.database` keeps the URL's credentials but switches database."""
    credentials = parse_postgres_url(apply_params(MAIN_URL, {"database": "analytics", "ssl": True}))
    assert credentials == parse_postgres_url(MAIN_URL) | {"database": "analytics"}


def test_params_database_keeps_url_query() -> None:
    """Test that `params.database` is appended after the query of the URL."""
    url = apply_params(MAIN_URL + "?command_timeout=10", {"database": "analytics"})
    assert parse_postgres_url(url) == parse_postgres_url(MAIN_URL) | {"database": "analytics", "command_timeout": 10}
