# Recovery bundles and recurring drills

Implemented November 4, 2026. `ai_data_memory.recovery_bundle` packages the
existing SQLite database with its snapshot manifest, capture journals, Python /
SQL / Cython source, launchers, connection registry and project hook/MCP
configuration. Configuration is archived under `configuration/`, never an
active `.codex/` directory. Restore does not install hooks or run imported code.
The implementation copy also includes the explorer/review pages, their launchers
and desktop assets so the local interfaces can be reconstructed after recovery.

All writes stay in AI_Data_Memory. SQLite is a committed online snapshot;
journals and configuration are individual filesystem copies taken afterward.
This is not a transaction across the entire application. The manifest records
whether the journal directory existed and how many files were copied. An absent
directory is visible; a file declared but missing from an archive is an error.

Run from AI_Data_Memory with the bundled Python interpreter and `-B`:

```powershell
& "$env:USERPROFILE\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" -B -m ai_data_memory.recovery_bundle create
& "$env:USERPROFILE\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" -B -m ai_data_memory.recovery_bundle drill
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
python -B -m ai_data_memory.recovery_bundle restore backups/recovery/ACTUAL.zip data/recovery-NEW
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

Prior evidence: source `<example-id>`, passage
`<example-id>`, user statement November 2, 2026,
explicitly allowed source code, database and backups. The current November 4
request additionally authorizes this recovery work. Previous documentation
`docs/task1-baseline.md` establishes the known gap that external capture
journals were outside SQLite snapshots. New execution artifacts, rather than
that earlier description, establish bundle restoration success.

Verification: five focused recovery-bundle tests cover roundtrip preservation,
inert config, overwrite refusal, tampering, path traversal, duplicate filenames,
missing journal directory, missing declared journal and retention capacity.
Actual production bundle/drill report paths are recorded in the integration
delivery report after execution.

## Actual production recovery drill

At `2026-11-04T13:51:01Z`, a production read-only snapshot was packaged as
`backups/recovery/recovery-2026-11-04T135059.733284_0000-b06fda0e.zip`, SHA256
`452bdedb3efc2a42f218af6fd591768c9b7877547b1dfe244d72a6c193541159`.
The archive contains 75 payload files, including all 32 capture journal files
present during copying. Snapshot counts were five projects, 533 chats/sources,
700 source versions, 3,569 passages and 119 decision rows. These are dated
snapshot counts, not a claim about the current live corpus.

The subsequent disposable restoration passed all payload hashes and SQLite
integrity, foreign-key and FTS checks. All table counts, including knowledge,
review, hook and concept tables, were recorded in
`evaluations/recovery-drills/drill-2026-11-04T135110.817492_0000.json`.
The temporary restore was removed and production was never overwritten.
Configuration remained inert. Source/package hashes in this archive reflect
the files at creation time; later concurrent implementation edits require a new
bundle to include their final bytes.


