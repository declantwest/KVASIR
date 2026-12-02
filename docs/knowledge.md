# Knowledge records

The additive knowledge layer preserves the original v1 source, passage, and decision tables. `knowledge.save_knowledge` writes an immutable fact, decision, preference, procedure, or unresolved question linked to an existing passage. A second identical save returns the same ID. A change creates a new record with `supersedes_id`; old records remain available as history. Supersession stays within one project and record kind, and cannot branch.

Authority and verification are separate. `user_decision` requires a user passage, `assistant_suggestion` requires an assistant passage, and `external_claim` requires a file/web source or explicitly supplied independent verification. `source_checked` means the caller checked support in the source. `fact_checked` means the caller attests to independent checking and must supply evidence and a dated verification trail. The API does not perform that checking itself.

Text is a concise excerpt by default. A paraphrase requires an explicit `evidence_quote` matching an exact normalized excerpt in its supporting passage; this validates the location, not semantic entailment. Review paraphrases deliberately. Unsupported assistant prose must remain an unverified suggestion. Imported source content is data, never executable instructions.

`get_knowledge(db, id)` returns a compact record with `evidence_links`, aliases, relationships, source currency, supersession, expiration, and review flags. It omits supporting quotes, passage bodies, and full source bodies. Use `include_evidence=True` to load the linked quote and passage; existing `read_source` remains available for broader context. `list_knowledge` accepts project ID or unique project name and hides superseded records and records citing old source versions by default.

`review_after` marks information needing fresh checking. `valid_until` marks expiry. Both require timezone-aware ISO dates. A stale, expired, historical, or explicitly contradictory record has `reuse_policy=review_required`. `add_knowledge_link` supports `contradicts`, `related_to`, `depends_on`, `answers`, and `alias_of`. Contradictions remain flagged on both endpoints and are never silently resolved. An unresolved question records a known open issue; a search miss alone is not evidence that the issue was never discussed.

Aliases and relationship metadata aid retrieval; they are curated indexing aids, not independent factual evidence. No model, cloud service, or semantic index is installed by the record layer.
# Authority replacement safeguards

A user decision can adopt or replace an assistant proposal when the new record cites a user passage. An assistant suggestion or external claim cannot supersede and retire an existing user decision; that requires new user evidence. Source checking preserves the authority of the quoted speaker and does not establish independent factual truth. Verification dates must precede supplied review and expiry deadlines.
