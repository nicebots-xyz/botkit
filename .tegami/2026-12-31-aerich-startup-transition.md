---
packages:
  botkit: patch
---

### Add opt-in Aerich startup transition

The new `db.migrate_from_aerich` option helps existing Aerich databases move to Tortoise 1.x migrations. When enabled and the legacy `aerich` table is present, Botkit fake-applies only the `0001_initial` baseline, drops the legacy table, and applies any later migrations normally. The default remains disabled, and fresh or already-transitioned databases are unchanged.
