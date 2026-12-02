# Source version history

KVASIR source releases live under versions/<version>/. Each immutable release contains source.zip and release.json with every file hash, a release summary, previous release, and added/modified/removed paths. The desktop header displays the latest committed release version after restarting.

Run from the Desktop installation using runtime/python/python.exe with -B:

```powershell
runtime/python/python.exe -B -m ai_data_memory.version_history create --version 1.0.0 --summary "Initial tracked source baseline"
runtime/python/python.exe -B -m ai_data_memory.version_history list
runtime/python/python.exe -B -m ai_data_memory.version_history show 1.0.0
runtime/python/python.exe -B -m ai_data_memory.version_history verify 1.0.0
```

Record each completed change with a new version and a concise summary. Use a patch number for fixes, a minor number for added compatible features, and a major number for breaking changes. Existing versions are never overwritten. Source collection rejects concurrent edits before publication. The immutable release directory is authoritative; version.json and CHANGELOG.md are convenience views. If publication succeeds but a convenience file write fails, list/show/verify and the header still recognize the committed release.

The source allowlist covers root scripts, ai_data_memory, tests, docs, explorer web source, browser-extension source and named app icons. It excludes live databases, import copies, logs, caches, model weights, runtimes, environment/credential configuration and earlier version archives. Recovery backups separately preserve live memory and required configuration. Source history does not automatically restore code or data. Inspect the selected archive before any deliberate rollback.

The first version records current source as a baseline. It does not reconstruct versions from before history was introduced. Hashes detect accidental changes; they are not cryptographic signatures of authorship.
