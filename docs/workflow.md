# Task maintenance workflow

The package provides explicit workflow functions. It does not install global assistant behavior, read other chats automatically, schedule background work, or replace verification requirements for changing subjects. Existing task authorization is sufficient for saving useful results; no extra confirmation dialog is required by this workflow.

```python
from ai_data_memory.database import Database
from ai_data_memory.workflow import begin_task, complete_task

with Database() as db:
    packet = begin_task(db, "prototype connector", project_id=None)
    # Read each match and source citation; use read_source for full originals.
    # Use only the exact reusable_claims as previously checked factual evidence.
    # Treat other passages as research leads or explicit user preferences.
    complete_task(db, [{
        "text": "Use a copper connector for the prototype.",
        "title": "Prototype connector decision",
        "source_uri": "note:prototype-review-2026-11-02",
        "origin": "explicit",
        "role": "user",
    }], authorized=True)
```

Call `begin_task` at task start. It returns compact passage excerpts, source citations, reviewable decisions, and exact reusable claims. Full canonical source JSON and parsed duplicates are deferred to `read_source`, using `source.read_source_id`; a short original message is included only when its representation differs from the passage. Retrieval metadata contains counts and method, not a second results array. The default serialized context budget is 12,000 characters (`max_context_chars`); omitted matches are counted. Narrow the query or request individual sources when the budget excludes material.

It never treats the whole passage as verified merely because one claim is checked. `reusable_claims` requires active, fact-checked claims within the review interval. `reusable_user_decisions` separately contains active, explicit, source-checked user instructions/preferences; those may be followed as user intent without independent factual verification, even when old. Their factual assertions remain unverified. No verification level is promoted by this classification.

The default review interval for factual evidence is 90 days; `max_age_days` changes that policy. For laws, prices, product availability, current software behavior, or other changing facts, set `changing_topic=True`; existing research then serves as a starting point requiring current verification. Expired, superseded, historical, unverified, and old claims are flagged. An unmatched query returns `status='research_required'`, not a fabricated answer or an assertion that nothing exists elsewhere.

After meaningful progress, select concise decisions, corrected facts, source references, working results, and open questions. Call `complete_task(db, observations, authorized=True)` when the user has authorized storing them in this task. Each observation accepts the exact `service.save_memory` fields; the entire batch is atomic. Empty observations return `no_changes`. Unverified is the default, and assistant-written notes stay inferred unless the caller has an explicit decision to cite. `source_checked` only confirms that wording is supported by the source. Set `fact_checked` only after actually checking supplied evidence and recording `verified_at`; the database records that caller attestation rather than independently performing research.

To replace an old decision, pass its `decision_id` as `supersedes_id` on the new observation, retaining its project. Existing history remains queryable. To refresh an imported source, reimport its stable external ID; identical content is unchanged and new content creates an immutable version. Retrieve again after refresh. Do not overwrite source records or import a generated summary as if it were original evidence.

The MCP `search_memory`, `read_source`, and `save_memory` tools expose the underlying operations. A connected assistant must deliberately invoke them. Workflow integration here is local Python orchestration; enabling it in every future chat requires an assistant configuration that is outside this folder and is not changed by this project.
