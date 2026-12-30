# SPDX-License-Identifier: MIT
# Copyright: 2024-2026 NiceBots.xyz

from tortoise.migrations.migration import Migration as BaseMigration
from tortoise.migrations.operations import Operation, RunSQL


class Migration(BaseMigration):
    dependencies: list[tuple[str, str]] = []
    operations: list[Operation] = [
        RunSQL(
            sql="""
                CREATE TABLE IF NOT EXISTS "guild" (
                    "id" BIGSERIAL NOT NULL PRIMARY KEY
                );
                COMMENT ON TABLE "guild" IS 'User model.';
                CREATE TABLE IF NOT EXISTS "user" (
                    "id" BIGSERIAL NOT NULL PRIMARY KEY
                );
                COMMENT ON TABLE "user" IS 'User model.';
                DROP TABLE IF EXISTS "aerich";
            """,
            reverse_sql="""
                CREATE TABLE IF NOT EXISTS "aerich" (
                    "id" SERIAL NOT NULL PRIMARY KEY,
                    "version" VARCHAR(255) NOT NULL,
                    "app" VARCHAR(100) NOT NULL,
                    "content" JSONB NOT NULL
                );
                DROP TABLE IF EXISTS "guild";
                DROP TABLE IF EXISTS "user";
            """,
        ),
    ]
