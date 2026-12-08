---
packages:
  botkit: minor
---

## Extra database apps can pick their database

Each `db.extra_apps` entry can set `database` to replace the database of its connection URL. Combined with an omitted `url`, the app reuses the host and credentials of `db.url` and only switches database.
