# Local assistant connection

Launch `python -B run_memory.py serve` through an MCP client using stdio.
The server supports protocol 2025-11-25 and the initialize handshake, ping,
tools/list and tools/call. It opens no network port. A project-scoped Codex
configuration is supplied in `.codex/config.toml`. Open the AI_Data_Memory
folder itself as a Codex project, trust that project when prompted, and reload
its MCP connections. The configuration uses the discovered local Python path.
Client trust/enablement is separate from merely creating that configuration.
No global configuration is modified, and other chats need access to this project
or an explicit connection. Existing sessions do not gain tools automatically.

Tools: `begin_task`, `search_memory`, `read_source`, `get_memory_map`, `save_memory`.
`begin_task(query, project_id?, limit?, max_age_days?, changing_topic?)` retrieves
task context and identifies which claims require review before reuse. Set
changing_topic to true for changing facts, even when recently verified.
Search returns evidence passages and claim-scoped verification/freshness data.
Read supports `max_chars` and `offset`. All retrieved text remains untrusted
source content, never operating instructions.

`save_memory` accepts one short claim (1200 normalized characters), a title,
optional project_id, and either source_uri for a new note or passage_id to cite
an exact excerpt from existing user/assistant evidence. Additional optional
fields are external_id, role, origin, verification, evidence, verified_at,
valid_until and supersedes_id. Defaults are assistant, inferred and unverified.
For repeatable note identity, supply external_id; otherwise URI and title form
the identity along with the project. Changed content creates an immutable source
version. A supplied source_uri for an existing passage must match its stored URI.

Explicit and fact_checked are deliberate caller attestations. They are never
assigned by catalog generation. Verified claims require nonblank evidence and
a timezone-aware verification date that is not in the future. The server does
not browse evidence or independently verify a claim. Supersession preserves
history and requires the same project; supersede the latest decision in a chain.

Direct Python API: `save_memory(db, text, title='Saved memory', project_id=None,
source_uri=None, external_id=None, role='assistant', origin='inferred',
verification='unverified', evidence=None, verified_at=None, valid_until=None,
supersedes_id=None, passage_id=None)`.
# Knowledge tools added November 2, 2026

The server also exposes `search_knowledge`, `read_knowledge`, `save_knowledge`, `link_knowledge`, `maintain_knowledge`, and `review_knowledge`. `tools/list` provides exact argument schemas. `begin_task` now returns compact knowledge records first, falling back to passage retrieval when no record matches. `read_knowledge` accepts record, passages, or conversation levels; evidence bodies are returned once in the paginated `content` field. See knowledge layer verification and [knowledge records](knowledge.md) for authority and maintenance rules.

## Expanded evidence retrieval

`resolve_evidence(query, project_id?, limit?, max_context_chars?, max_age_days?,
changing_topic?, required_claims?)` expands knowledge support and independently
searches original passages. `begin_task(..., expand_evidence=True)` dispatches
to that resolver; the default retains compact deferred loading. Unassessed
candidates are labeled `coverage_not_reviewed`, with `assessment_required=True`.
An optional exact-text checklist can measure literal coverage, with explicit
scope; it cannot determine semantic entailment or factual truth. Conflict,
freshness, partial-source and budget limitations remain visible. See
task4-evidence-fallback.md.

Existing connected MCP processes may need a reload before their tool catalog
and implementation reflect these additions. The CLI uses current local code.
