<!--
SPDX-License-Identifier: MIT
Copyright: 2024-2026 NiceBots.xyz
-->

# Database (optional)

Botkit works without a database. Enable **`db`** when you need PostgreSQL persistence
with **Tortoise ORM** and its built-in migrations.

## Enable

```yaml
db:
  enabled: true
  url: "postgres://user:pass@host:5432/dbname"
  params: {}
  extra_apps: {}
```

| Key          | Default  | Role                                        |
| ------------ | -------- | ------------------------------------------- |
| `enabled`    | `false`  | Turn on database at startup                 |
| `url`        | `""`     | PostgreSQL connection URL                   |
| `params`     | optional | Extra query parameters passed to the driver |
| `ssl`        | optional | SSL/TLS configuration (see SSL)             |
| `extra_apps` | `{}`     | Additional databases / model packages       |
| `s3`         | optional | S3 storage for the main app (see S3)        |

On each start, Botkit applies pending **migrations** automatically, then connects. If
migration or connection fails, the bot does not start.

## SSL

For providers that require verified TLS, configure **`ssl`**:

```yaml
db:
  url: "postgres://user:pass@host:5432/dbname"
  ssl:
    enabled: true
    cert_path: "/path/to/ca.crt" # optional: custom CA certificate
    system_certs: false # default: only trust cert_path, not system CAs
```

| Key            | Default | Role                                                  |
| -------------- | ------- | ----------------------------------------------------- |
| `enabled`      | `false` | Turn on verified TLS for the connection               |
| `cert_path`    | `null`  | Path to a custom CA certificate file                  |
| `system_certs` | `false` | Also trust the system CA bundle alongside `cert_path` |

When `cert_path` is set and `system_certs` is `false` (the default), **only** the custom
certificate is trusted — system CAs are ignored. Set `system_certs: true` to trust both.
If `cert_path` is omitted, `system_certs` must be `true` (otherwise there is nothing to
trust).

Each entry in **`extra_apps`** can set its own **`ssl`** to override this per
connection. When it is omitted, the connection follows the top-level **`ssl`**.

```yaml
db:
  url: "postgres://user:pass@haproxy:5000/main"
  ssl:
    enabled: true
    cert_path: "/certs/main-ca.crt"
  extra_apps:
    analytics:
      url: "postgres://user:pass@other-host:5432/analytics"
      ssl:
        enabled: true
        cert_path: "/certs/analytics-ca.crt"
        system_certs: true
```

## S3

Columns declared with **`S3Field`** from
[tortoise-extensions](https://docs.nicebots.xyz/tortoise-extensions/) store their
content in S3-compatible storage. Each Tortoise app gets its own storage: the main app
uses **`db.s3`**, and each entry in **`extra_apps`** uses its own **`s3`**, falling back
to **`db.s3`**.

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
        ssl: false
```

| Key                         | Default              | Role                                                              |
| --------------------------- | -------------------- | ----------------------------------------------------------------- |
| `type`                      | `s3`                 | `s3`, `memory` (in-process, for tests) or `local` (files on disk) |
| `path`                      | required for `local` | Directory holding the objects                                     |
| `endpoint`                  | required for `s3`    | Host and optional port, without scheme                            |
| `bucket`                    | required for `s3`    | Bucket holding the objects                                        |
| `access_key` / `secret_key` | required for `s3`    | Credentials                                                       |
| `region`                    | optional             | Signing region                                                    |
| `ssl`                       | `true`               | `https` when `true`, plain `http` when `false`                    |

Secrets can come from the environment, e.g. **`BOTKIT__DB__S3__SECRET_KEY`**. Setting
**`BOTKIT__DB__S3__TYPE=memory`** swaps a storage for an in-memory one, e.g. in tests.

## Models

Define models in **`src/database/models/`** and extend the included stubs (`Guild`,
`User`, etc.) as needed.

Create migrations during development with the **Tortoise CLI** (configured in
**`pyproject.toml`**):

```bash
tortoise makemigrations   # generate a new migration from model changes
tortoise migrate          # apply pending migrations manually
```

Botkit only **applies** migrations at runtime — it does not generate new migration files
for you.

## Multiple databases

Register extra Tortoise apps with different URLs:

```yaml
db:
  enabled: true
  url: "postgres://user:pass@localhost:5432/main"
  extra_apps:
    analytics:
      url: "postgres://user:pass@localhost:5432/analytics"
      models:
        - my_project.analytics.models
```

Extra apps without **`url`** connect with the main **`url`**. Set **`params.database`**
to keep its host and credentials but use another database on the same server:

```yaml
db:
  enabled: true
  url: "postgres://user:pass@localhost:5432/main"
  extra_apps:
    analytics:
      params:
        database: analytics
      models:
        - my_project.analytics.models
```

Extra apps inherit the top-level **`params`**, with app-level **`params`** taking
priority on conflict. The top-level **`ssl`** is also inherited unless the extra app
defines its own. Incompatible combinations (e.g. `min_size` > `max_size`) are validated
at startup.

## Optional field types

For typed JSON columns, UUID v6+ primary keys or S3 columns, see
**[tortoise-extensions](https://docs.nicebots.xyz/tortoise-extensions/)** — add it as a
dependency and use its fields in your models like any other library.
