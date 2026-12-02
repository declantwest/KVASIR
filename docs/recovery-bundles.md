# Recovery bundles and recurring drills

`ai_data_memory.recovery_bundle` packages the
existing SQLite database with its snapshot manifest, capture journals, Python /
SQL / Cython source, launchers, connection registry and project hook/MCP
configuration. Configuration is archived under `configuration/`, never an
active `.codex/` directory. Restore does not install hooks or run imported code.
The implementation copy also includes the review page, its launchers, and desktop assets so the local interfaces can be reconstructed after recovery.

All writes stay in AI_Data_Memory. SQLite is a committed online snapshot;
journals and configuration are individual filesystem copies taken afterward.
This is not a transaction across the entire application. The manifest records
whether the journal directory existed and how many files were copied. An absent
directory is visible; a file declared but missing from an archive is an error.

Run from AI_Data_Memory with the bundled Python interpreter and `-B`:

```powershell
.\runtime\python\python.exe -B -m ai_data_memory.recovery_bundle create
.\runtime\python\python.exe -B -m ai_data_memory.recovery_bundle drill
```

`create` writes a new `backups/recovery/recovery-*.zip`, never overwrites a
bundle, and opens production SQLite read-only. `drill` verifies and temporarily
restores the newest named bundle, validates SQLite integrity, foreign keys,
full-text search, table counts and all payload hashes, then removes the temporary
restoration. A dated JSON report remains under `evaluations/recovery-drills/`.
Use `drill --bundle <path>` to test a specific snapshot.

For weekly fresh-snapshot checks, run `create` and then `drill` only if creation
succeeded. The coordinator can schedule this through the app's supported
automation tools. No OS task or global settings are installed by this module.
The default storage cap is eight recovery bundles. Creation stops visibly at
that cap instead of silently deleting history; review older bundles and their
reports before deliberately removing or relocating any. Individual payloads
and total expanded bundle data are bounded to 512 MiB and 10,000 members.
Drills retain only small reports, not another database copy each week.

To recover into an entirely new directory:

```powershell
.\runtime\python\python.exe -B -m ai_data_memory.recovery_bundle restore backups/recovery/ACTUAL.zip data/recovery-NEW
```

Paths, duplicate names, symlinks, unexpected payload locations, declared members,
sizes and SHA256 hashes are checked before publication. Restore stages and
validates all files first, then publishes a new directory. Existing destinations
are refused; there is no production-overwrite option. The restored database is
`data/recovery-NEW/data/memory.sqlite`; source is under `implementation/`.
Inspect archived configuration paths, Python runtime paths and connection scope
before manually reinstalling it in a recovered environment. Hashes detect
accidental damage; they do not authenticate a bundle against an attacker who
can replace both content and manifest. Same-drive bundles do not protect against
loss of the entire drive. No off-device storage is configured here.

