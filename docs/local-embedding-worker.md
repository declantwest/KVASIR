# Automatic local indexing worker

Implemented November 4, 2026. `run_embedding_worker.py` runs one automatic
indexer for a confined SQLite path. The operating system holds a lock for the
process lifetime; PID and heartbeat records are diagnostic only. A second worker
exits before loading a model. After a crash, the next lock owner immediately
releases the previous automatic worker's passage leases; manual indexer leases
retain their existing expiry rules.

`ensure_worker(database_path)` starts a hidden process only when the database
has an active embedding configuration. Launchers and ingestion entrypoints call
it after committing. SQLite's passage insertion trigger saves the durable queue
entry in the source transaction, so a crash between commit and worker startup
does not lose work. Each poll reconciles configuration-specific jobs, including
historical source versions, then calls the bounded batch indexer. No write
transaction remains open during model inference.

The worker checks provider availability before claiming jobs. Missing local
model files leave keyword evidence available and vector jobs pending. Progress,
heartbeat, logs and lock files stay under `data/embedding-workers/`. The active
configuration can change without deleting earlier vectors. No global startup
task, service, environment or package is installed.

Five focused tests passed on November 4, 2026:

- Source/queue rollback is atomic; new and corrected sources index on polling.
- Duplicate lock owners cannot spawn or load a second worker.
- A new worker recovers the dead automatic owner's unexpired passage lease.
- Model unavailability leaves pending jobs at zero attempts and preserves text.
- An unconfigured database does not start a process.

Run verification from this directory with the available Python interpreter:
`python -B -m unittest discover -s tests -p test_embedding_worker.py`.

The shared launcher/tools/hooks integration is tracked separately in task 9;
the worker itself does not alter source authority or verification status.
