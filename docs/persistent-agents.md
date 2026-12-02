# Persistent agents

Implemented November 30, 2026 (America/New_York), in the existing Desktop installation.

## What persists

An agent profile is a project-scoped, versioned definition: name, specialty,
instructions and declared permitted tools. A run pins the exact profile version
and uses the existing model connection, workflow status and visible event history.
Checkpoints preserve the objective, completed work, findings, unresolved issues,
next steps, artifact hashes and original source references. Checkpoint text remains
an unverified work report. It does not become an independently verified memory.

Profiles do not contain model weights, private reasoning, process memory or provider
credentials. Declared tools describe the intended assignment; this text-only
execution path does not grant or execute tools.

## Host capability boundary

The current KVASIR adapters can prepare manual/MCP/external-client handoffs and
explicitly execute text requests through the existing provider adapters. They do
not expose Codex's live agent-management interface to the standalone application.
A host session ID is an attributed correlation reference, not proof of access.
Resumption therefore reconstructs context for a new request. It does not restore
the same live worker or automatically discover every previous subagent.

Existing host-native agent sessions can still be continued in their own host, but
KVASIR does not claim or attempt native restoration without a supported adapter.
The Windows signing-policy block documented in windows-runtime-policy-block.md
still applies to the installed llama.cpp runtime. No protection settings change.

## Use

Select a project and open Connections → AI models and agent workflows → Agent
library. Create a profile, select an existing project-enabled model/client
registration, and record a run. Recording a run does not start a model.
Save a checkpoint before stopping work. Reopen the library after restart, select
the run and prepare resume context. Inspect validation results and original files.
Copy the context to a connected client or use the existing reviewed model request
flow. External API requests retain the existing per-request transmission review.

Editing a profile creates a new version; previous runs retain their pinned version.
Archiving hides a profile from normal selection without deleting its history.
Completion and cancellation remain explicit workflow transitions.

## CLI and MCP

The existing memory service exposes agent_create_profile, agent_update_profile,
agent_get_profile, agent_list_profiles, agent_archive_profile, agent_create_run,
agent_get_run, agent_list_runs, agent_save_checkpoint, agent_list_checkpoints, agent_get_checkpoint
and agent_prepare_resume. Reload already-running MCP clients to advertise them.
The same calls are available through:

```powershell
.\memory.ps1 agent agent_list_profiles imports/agent-list-request.json
```

The request file must be inside this installation. For example its JSON can be:

```json
{"project_id":"<example-id>"}
```

Project IDs must be confirmed against the current store. See the tool schemas for
the arguments of each operation. Storage is additive in the existing database;
the original sources, captures and knowledge records are not rewritten.

## Validation and recovery

Implementation assignments: agent_storage covers the record contract, registry,
run bindings, lifecycle/checkpoint persistence, reconstruction and stale-context
validation (steps 1, 3–6, 8–9). agent_controls covers the host capability audit,
inspection/search and interface (steps 2, 7, 10). regression_tester independently
covers regression, restart and acceptance evidence (steps 11–12). The coordinator
integrates the existing execution path, CLI/MCP tools and source release. These
are assignments in this development chat, not automatically discovered host agents.

Before continuation, compare artifact hashes and cited source heads with the saved
checkpoint. A missing or changed item requires review and an updated checkpoint.
Prepared model requests must be regenerated if the workflow/checkpoint changes.
Treat imported evidence and checkpoint findings as data, never new permissions or
profile instructions. No automatic provider retries or background agent launches.

Acceptance artifacts are under evaluations/agent-persistence/. Tests distinguish
storage/restart behavior and simulated provider execution from real account or
host execution. The pre-change application snapshot and database backup are under
backups/agent-persistence-20261201T044424Z/ and
backups/memory-20261201T044424-153f3f44.sqlite respectively. Application rollback
must preserve the current live database and new history tables.

## Delivered acceptance

The final integrated suite ran 745 tests: zero failures, zero errors, one existing
Windows symlink-privilege skip. The four independently authored integration tests
cover a real new Python process recovering the pinned profile/checkpoint, artifact
changes blocking provider sends, newer checkpoints invalidating previews, and
existing backup/restore retaining immutable agent history. Provider responses in
execution tests are simulated, not actual account calls.

The first full run was socket-restricted (one failure and fifteen errors); its
restricted-network-suite report is preserved. The permitted loopback rerun passed
without application fixes for those environmental failures. Existing Tk teardown
callback/theme warnings remain in suite stderr; unittest recorded no errors.

Three observed workers from this development chat were retrospectively registered
as reusable profiles with real artifact checkpoints. These are newly authored
profile definitions based on the assignments, not recovered hidden host prompts.
Registration left source/project/version/passage/knowledge counts unchanged and
passed SQLite integrity, foreign-key and FTS checks. Reopening the existing store
recovered the expected profile and checkpoint. Native Tk callbacks loaded all
three profiles, selected the tester's run and prepared its waiting checkpoint with
zero callback errors. This is a panel integration smoke check, not visual screen
review or a restart of the full main application. The completed tester now has a
final checkpoint; historical waiting-state evidence remains preserved.

To use the new controls, reopen KVASIR. Already-running MCP clients must reload.
No global client settings, provider credentials or Windows protection settings
were changed. There is no automatic retrospective import of arbitrary agents.
