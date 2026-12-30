---
packages:
  botkit: minor
---

### SQLite support for testing

Database URLs with the `sqlite://` scheme are now supported, enabling in-memory (`sqlite://:memory:`) and file-backed SQLite databases for testing and local development. SSL configuration is ignored with a warning for SQLite connections, since SQLite does not support TLS. SQLite is not recommended for production workloads.
