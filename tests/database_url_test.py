# SPDX-License-Identifier: MIT
# Copyright: 2024-2026 NiceBots.xyz

from src.config.models import DbConfig, DbExtraApp
from src.database.config import get_app_url, parse_postgres_url, replace_database

MAIN_URL = "postgres://user:pass@host:5432/main?command_timeout=10"


def test_replace_database_keeps_url_without_database() -> None:
    """Test that the URL is unchanged when no database is given."""
    assert replace_database(MAIN_URL, None) == MAIN_URL


def test_replace_database_keeps_credentials_and_query() -> None:
    """Test that only the database of the URL is replaced."""
    credentials = parse_postgres_url(replace_database(MAIN_URL, "analytics"))
    assert credentials == parse_postgres_url(MAIN_URL) | {"database": "analytics"}


def test_extra_app_reuses_main_url_with_database() -> None:
    """Test that an extra app without `url` connects to its database on the main server."""
    db = DbConfig(url=MAIN_URL, params={"ssl": True})
    url, ssl = get_app_url(DbExtraApp(database="analytics"), db)
    assert url == "postgres://user:pass@host:5432/analytics?command_timeout=10"
    assert ssl


def test_extra_app_database_overrides_own_url() -> None:
    """Test that `database` also replaces the database of the app's own URL."""
    db = DbConfig(url=MAIN_URL)
    app = DbExtraApp(url="postgres://other:secret@other-host/base", database="analytics", params={"ssl": False})
    assert get_app_url(app, db) == ("postgres://other:secret@other-host/analytics", False)


def test_extra_app_without_database_keeps_main_url() -> None:
    """Test that an extra app without `url` nor `database` shares the main database."""
    db = DbConfig(url=MAIN_URL)
    assert get_app_url(DbExtraApp(), db) == (MAIN_URL, False)
