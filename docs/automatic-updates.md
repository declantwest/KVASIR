# Automatic memory and topic updates

Implemented November 4, 2026 after the user's correction that the purpose is
automatic saving and updating as new information arrives. This supersedes the
reviewed-only shared-concept pilot; no manual tagging or acceptance is required
for normal ingestion and retrieval.

## Normal operation

1. The existing prompt/reply hooks save newly observed messages as immutable
   source versions. File/web imports keep their original source provenance.
2. In the same import transaction, automatic_index.py saves a memory card for
   every eligible passage, containing an exact excerpt, source role, topic IDs,
   extractor version, and timestamp.
3. Existing unambiguous concepts and aliases are matched. New literal phrases
   are automatically added to the shared catalog, with bounded phrase extraction
   per passage. Marked technical identifiers are also supported.
   New vocabulary immediately links earlier matching passages too, updating their
   memory cards without requiring a manual rescan.
4. Source-to-topic assignments are searchable immediately as automatic_literal
   mentions. New projects can participate without manually updating a fixed list.
5. Changed source versions are indexed immediately. Retrieval uses current source
   heads; old cards, source text, assignments, and card revisions remain history.
6. Manual catalog/alias changes advance an index epoch. Normal hook activity
   reconciles a bounded batch of older sources automatically. Repeated identical
   imports do not create duplicate cards or reviews.

For example, new text mentioning quaternion interpolation can add that phrase
and its source links automatically. A later question containing the same phrase
in another indexed project can retrieve it without a person approving a tag.
This example is covered by isolated tests; it is not claimed as a historical
conversation in the user's actual projects.

New file snapshots also receive automatic cards after their external source kind
is set. Unknown external roles stay unknown; file content is not mislabeled as
the user's decision or an assistant statement. Imported system/tool instructions
are not automatically indexed as source claims.

## What automatic means

Automatic here covers information received through connected lifecycle hooks or
an existing importer. It does not imply access to unconnected chats or a new
filesystem watcher. Back Memory's existing capture is active. Other project
identities and imported sources can be searched from this store; this change
does not install hooks or change global settings in other workspaces.

The index extracts literal wording, not unrestricted semantic knowledge. It does
not independently verify facts, decide whether an assistant proposal was adopted,
or invent a causal relationship. Each automatic connection is labeled as shared
wording and carries original source references and role. Arbitrary paraphrases
and synonyms without a matching term/alias are not guaranteed matches.

Ambiguous curated aliases remain ambiguous. Curated senses take priority over an
automatically generated label for the same wording. Deliberate rejected tags
override automatic links for that concept and passage, including after reindexing.
Reviewed examples outrank automatic literal matches; indexing never promotes
verification or overwrites project decisions.

## Retrieval and controls

begin_task, resolve_evidence, and the existing hooks automatically attach related
evidence when a specific concept matches. No special word such as `explain` is
required. The existing local evidence is retained; at most two related passages
fit into the remaining context budget. If it fills, a budget_exhausted marker
directs the assistant to search_related for a separate bounded packet.

Strict searches remain available: search/knowledge with a project filter, or
begin/evidence with `--no-related` / include_related=false. Explicit eligible
project lists are honored. Projects with no policy discover other indexed
projects by default. A policy can set automatic_projects=true for dynamic project
discovery or false for a fixed eligible list. The earlier pilot policies have
been changed to discovery mode.

The existing CLI and hook processes load the new behavior immediately on launch.
Already-running MCP processes need reload to expose the new code/catalog.
No manual synchronization command is needed for newly ingested source text.

The `maintain_automatic_index` tool is available for maintenance/backfill and
recovery, not as a required user step. CLI form:
`memory.ps1 concept maintain_automatic_index imports/automatic-maintenance.json`.
Its bounded, transactional batches can be retried safely. A batch stops on a real
error rather than claiming that an incomplete save succeeded.

## Implementation and evidence

Automatic cards and history: automatic_memories, automatic_memory_versions.
New phrases: automatic_concepts. Fast normalized term lookup: concept_terms.
Incremental checkpoints: automatic_index_runs and concept_index_epoch. The base
database schema stays v1; concept_migrations records additive extensions 1 and 2.
All data, snapshots, validation artifacts and backups remain in AI_Data_Memory.

The activation reports are immutable timestamped JSON files under
evaluations/shared-concepts/automatic-activation-*.json. They record current
source coverage, counts, previous policies, backups and successful restoration.
Reports from the earlier pilot remain as historical evidence of that narrower
implementation and are not a benchmark of unrestricted automatic relevance.

Validation includes novel topics, immediate retrieval without review, prompt and
reply hooks, source corrections and history, newly introduced projects, curated
alias updates, rejection overrides, retry idempotence, external file text, and
rollback of a failed import. The full suite passes 125 tests in the latest observed run. Automatic linking
is an indexing aid; deciding which retrieved passage helps still requires reading
the evidence in the context of the task.
