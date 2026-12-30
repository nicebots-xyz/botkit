---
packages:
  botkit: patch
---

### Remove unused cachetools dependency

The `cachetools` package was listed as a direct dependency but was never imported or used anywhere in the codebase. It has been removed from `pyproject.toml` and the lock file.
