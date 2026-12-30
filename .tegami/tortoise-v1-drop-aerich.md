---
packages:
  botkit: minor
---

### Upgrade to Tortoise ORM 1.x, drop Aerich, restructure SSL config

Botkit now runs on Tortoise ORM 1.x, which ships with a native migrations framework that replaces Aerich. See the [Tortoise ORM 1.0 migration guide](https://tortoise.github.io/migration_guide.html) for the full list of upstream breaking changes.

What this means in practice:

- **Aerich is gone.** The `[tool.aerich]` section in `pyproject.toml` is replaced by `[tool.tortoise]`. Generate migrations with `tortoise makemigrations` instead of `aerich migrate`. Pending migrations are still applied automatically on startup.
- **SSL configuration moved.** The old `db.params.ssl: true` + `.postgres/root.crt` file convention is replaced by an explicit `db.ssl` block:
  ```yaml
  db:
    ssl:
      enabled: true
      cert_path: "/path/to/ca.crt"  # or system_certs: true
  ```
  Extra apps can override SSL per-connection via `db.extra_apps.<app>.ssl`.
- **Migration files renamed.** Aerich-style timestamped migrations (e.g. `0_20241224165004_init.py`) are replaced by Tortoise native sequential migrations (e.g. `0001_initial.py`). Existing databases with Aerich's `aerich_version` table may need manual cleanup.
- **Connection URLs passed through.** When no SSL is configured, the database URL string is handed directly to Tortoise instead of being parsed into discrete credentials. The `yarl` package was added as a direct dependency for URL manipulation.

Breaking changes:

- `aerich` dependency removed; use `tortoise makemigrations` / `tortoise migrate` CLI commands.
- `db.params.ssl` no longer works — migrate to the `db.ssl` configuration block.
- The `.postgres/root.crt` auto-discovery is removed — set `db.ssl.cert_path` explicitly.
- `tortoise-extensions` bumped to `~0.1.0` (required for Tortoise 1.x compatibility).
