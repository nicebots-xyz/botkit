<!--
SPDX-License-Identifier: MIT
Copyright: 2024-2026 NiceBots.xyz
-->

# Database

Botkit works fine without a database. Turn it on when your bot needs to remember things
between restarts — user preferences, guild settings, that kind of stuff.

## Getting started

```yaml
db:
  enabled: true
  url: "postgres://user:pass@host:5432/dbname"
```

That's it. On startup, Botkit applies any pending migrations and connects. If the
database is unreachable, the bot won't start — better to fail fast than serve stale
data.

## SQLite (testing only)

For tests or local development, you can use SQLite instead of Postgres. Both in-memory
and file-backed databases are supported:

```yaml
db:
  enabled: true
  url: "sqlite://:memory:" # in-memory (ephemeral)
  # url: "sqlite://test.db"       # relative file path
  # url: "sqlite:///tmp/test.db"  # absolute file path
```

!!! warning "SQLite is for testing only"
    SQLite is **not recommended for production workloads**. It lacks
    connection pooling, has limited concurrency, and doesn't support the Postgres-specific
    features Botkit may use. Use it only for testing and local development.

SQLite URLs are passed directly to Tortoise ORM, which handles them natively. If SSL
configuration is provided for a SQLite URL, it is ignored with a warning log since
SQLite doesn't support TLS.

## SSL / TLS

Some Postgres providers (Supabase, Neon, managed hosting) require verified TLS
connections. If yours does, you'll need to tell Botkit which certificate to trust.

The simplest case — your provider gives you a CA certificate file:

```yaml
db:
  url: "postgres://user:pass@host:5432/dbname"
  ssl:
    enabled: true
    cert_path: "/path/to/ca.crt"
```

By default, **only** that certificate is trusted. System CAs are ignored. This is
deliberate: if you're pinning a specific CA, you probably don't want some random system
cert silently being accepted too.

If you also want to trust system CAs alongside your custom cert:

```yaml
db:
  ssl:
    enabled: true
    cert_path: "/path/to/ca.crt"
    system_certs: true
```

And if you just want to use the system CA bundle (no custom cert):

```yaml
db:
  ssl:
    enabled: true
    system_certs: true
```

## Multiple databases

Need to split data across databases? Register extra apps:

```yaml
db:
  url: "postgres://user:pass@localhost:5432/main"
  extra_apps:
    analytics:
      url: "postgres://user:pass@localhost:5432/analytics"
      models:
        - my_project.analytics.models
```

Each extra app gets its own connection. Apps pointing at the same database share one.

### Same server, different database

If the extra app is on the same Postgres server, you don't need to repeat the whole URL.
Just override the database name:

```yaml
db:
  url: "postgres://user:pass@localhost:5432/main"
  extra_apps:
    analytics:
      params:
        database: analytics
      models:
        - my_project.analytics.models
```

### How params and SSL inherit

Extra apps inherit the top-level `params` and `ssl`. Anything you set at the app level
overrides the top-level value for that key. So this:

```yaml
db:
  url: "postgres://user:pass@localhost:5432/main"
  params:
    min_size: 2
    max_size: 20
  extra_apps:
    analytics:
      params:
        max_size: 10 # overrides top-level max_size, inherits min_size: 2
      models:
        - my_project.analytics.models
```

gives the analytics app `min_size: 2, max_size: 10`. The main app keeps
`min_size: 2, max_size: 20`.

!!! warning "Parameter inheritance can create invalid combinations"
    If the top level sets `min_size: 6` and an app overrides `max_size: 5`, you get
    `min_size: 6, max_size: 5` — which the driver will reject at connection time.
    Always check that inherited values still make sense together.

Same deal with SSL — set it once at the top level and every app uses it, unless an app
needs something different.

## S3 file storage

Want to store files (avatars, attachments, exports) in S3-compatible storage instead of
the database? Use `S3Field` from
[tortoise-extensions](https://docs.nicebots.xyz/tortoise-extensions/):

```yaml
db:
  s3:
    endpoint: "s3.example.com"
    bucket: "my-bot-files"
    access_key: "..."
    secret_key: "..."
```

The database column stores a key; the actual bytes live in S3. Each app can have its own
storage, or share the top-level one:

```yaml
db:
  s3:
    endpoint: "s3.example.com"
    bucket: "main"
    access_key: "..."
    secret_key: "..."
  extra_apps:
    analytics:
      s3:
        endpoint: "minio:9000"
        bucket: "analytics"
        access_key: "..."
        secret_key: "..."
        ssl: false # plain http for local minio
```

For tests, swap in an in-memory storage — no S3 needed:

```yaml
db:
  s3:
    type: memory
```

Or use a local directory:

```yaml
db:
  s3:
    type: local
    path: "./test-objects"
```

Secrets can come from the environment, e.g. `BOTKIT__DB__S3__SECRET_KEY`.

## Models and migrations

Define models in `src/database/models/`. Two stubs are included (`Guild`, `User`) —
extend them or add your own.

When you change a model, generate a migration:

```bash
tortoise makemigrations
```

Botkit applies migrations automatically on startup. It never generates them for you —
that's a development-time task.

### Migrating from Aerich

Databases created by older Botkit versions already contain their tables and an `aerich`
table, while Tortoise 1.x tracks migrations separately in `tortoise_migrations`. To
transition such a database, back it up, make sure its schema matches the `0001_initial`
baseline, and opt in for startup:

```yaml
db:
  enabled: true
  url: "postgres://user:pass@host:5432/dbname"
  migrate_from_aerich: true
```

When Botkit finds the `aerich` table, it marks only the affected app's `0001_initial`
baseline as applied without executing that migration's SQL, drops the `aerich` table,
and then runs migrations normally. Any `0002+` migrations included in the same deploy
therefore still apply. The check uses `information_schema` on PostgreSQL and
`sqlite_master` on SQLite.

This option defaults to `false`. Fresh databases and databases without the `aerich`
table follow the normal migration path. After a successful transition you can remove
the option or set it back to `false`; leaving it enabled is also safe because the
removed table is the sentinel, but it is intended as a one-time migration aid.

## Optional field types

[tortoise-extensions](https://docs.nicebots.xyz/tortoise-extensions/) provides extra
field types: validated JSON columns (`PydanticJSONField`), UUID v7 primary keys
(`FutureUUIDField`), and S3-backed columns (`S3Field`). Install it and use them like any
other Tortoise field.
