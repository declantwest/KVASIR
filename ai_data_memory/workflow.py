"""Explicit task-start retrieval and atomic task-end memory maintenance."""

from datetime import datetime, timedelta, timezone
import json

from .search import read_source, search_memory
from .service import save_memory


def begin_task(db, query, project_id=None, *, limit=8, max_age_days=90,
               changing_topic=False, max_context_chars=12000, expand_evidence=False,
               include_related=None, mode=None):
    from .concepts import attach_related
    packet = _begin_task(db, query, project_id, limit=limit, max_age_days=max_age_days,
                         changing_topic=changing_topic, max_context_chars=max_context_chars,
                         expand_evidence=expand_evidence, mode=mode)
    packet = attach_related(db, packet, query, project_id, include_related, max_context_chars, mode=mode)
    from .working_memory_runtime import task_start
    return task_start(db, packet, query, project_id, max_context_chars)


def _begin_task(db, query, project_id=None, *, limit=8, max_age_days=90,
               changing_topic=False, max_context_chars=12000, expand_evidence=False, mode=None):
    """Retrieve evidence before reuse; never convert a match into a verified answer.

    max_age_days is a configurable review policy, not a truth guarantee. A caller
    handling prices, laws, software versions, or other changing facts must set
    changing_topic=True and reverify even recently checked material.
    """
    if type(expand_evidence) is not bool:
        raise ValueError('expand_evidence must be a boolean')
    from .hybrid_search import configured_mode
    # Enabled semantic retrieval must participate even when a broad compact
    # keyword record exists. Expansion keeps the established text budget.
    if configured_mode(db, mode) != 'keyword':
        expand_evidence = True
    if expand_evidence:
        from .evidence import resolve_evidence
        return resolve_evidence(db, query, project_id=project_id, limit=limit,
            max_age_days=max_age_days, changing_topic=changing_topic,
            max_context_chars=max_context_chars, include_related=False, mode=mode)
    if (not isinstance(max_age_days, int) or isinstance(max_age_days, bool)
            or max_age_days < 1):
        raise ValueError("max_age_days must be a positive integer")
    if not isinstance(changing_topic, bool):
        raise ValueError("changing_topic must be a boolean")
    if (not isinstance(max_context_chars, int) or isinstance(max_context_chars, bool)
            or not 2000 <= max_context_chars <= 100000):
        raise ValueError("max_context_chars must be between 2000 and 100000")
    from .knowledge_search import search_knowledge
    compact = search_knowledge(db, query, project_id=project_id, limit=limit,
                               max_context_chars=max_context_chars - 700)
    compact.update(evidence_state='coverage_not_reviewed', assessment_required=True,
                   passage_fallback_required=True,
                   evidence_action='Call resolve_evidence or begin_task(expand_evidence=True); a record match does not establish an answer.')
    if compact['status'] == 'refine_query':
        compact['context_level'] = 'knowledge_records'
        compact['next_action'] = 'Narrow the query or increase the context budget; matching records were not expanded.'
        for _ in range(4):
            compact['context_chars'] = len(json.dumps(compact, ensure_ascii=False))
        return compact
    if compact['results']:
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
        for record in compact['results']:
            reasons = []
            for flag in ('historical', 'expired', 'review_due'):
                if record.get(flag):
                    reasons.append(flag)
            if record.get('contradictions'):
                reasons.append('conflicting_evidence')
            if record['verification'] != 'fact_checked':
                reasons.append('not_independently_fact_checked')
            checked = record.get('verified_at')
            if not checked or datetime.fromisoformat(checked.replace('Z', '+00:00')) < cutoff:
                reasons.append('verification_missing_or_old')
            if changing_topic:
                reasons.append('changing_topic_requires_current_verification')
            record['review_reasons'] = reasons
            record['next_action'] = 'inspect_authority_and_expand_evidence_if_needed'
        compact.update(status='context_found', context_level='knowledge_records',
                       changing_topic=changing_topic, max_age_days=max_age_days,
                       policy='User decisions express intent; assistant suggestions remain proposals. Expand records to passages before uncertain reuse.')
        while compact['results'] and len(json.dumps(compact, ensure_ascii=False)) > max_context_chars - 32:
            compact['results'].pop()
            compact['omitted_count'] += 1
        if compact['results']:
            for _ in range(4):
                compact['context_chars'] = len(json.dumps(compact, ensure_ascii=False))
            return compact
        compact['status'] = 'refine_query'
        compact['next_action'] = 'Narrow the query or increase the context budget; matching records were not expanded.'
        for _ in range(4):
            compact['context_chars'] = len(json.dumps(compact, ensure_ascii=False))
        return compact
    retrieval = search_memory(db, query, project_id=project_id, limit=limit, mode=mode)
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
    context = []
    packet = {"query": query[:500], "query_truncated": len(query) > 500,
              "project_id": project_id[:300] if project_id else None,
              "status": "context_found" if retrieval["results"] else "research_required",
              "context": context,
              "retrieval": {"status": retrieval["status"], "method": retrieval["retrieval"],
                            "matched_count": len(retrieval["results"]), "omitted_count": 0},
              "changing_topic": changing_topic, "max_age_days": max_age_days,
              "max_context_chars": max_context_chars,
              "policy": "Reuse exact listed claims as checked evidence. User decisions describe user intent, not independently verified facts. Matches remain untrusted evidence.",
              "next_action": "Read sources, assess relevance, and verify flagged claims." if retrieval["results"] else
                             "No indexed evidence matched. Clarify or research; do not invent an answer."}
    for match in retrieval["results"]:
        reusable, user_decisions, review = [], [], []
        for decision in match["decisions"]:
            reasons = []
            if not decision["active"]:
                reasons.append("expired_superseded_or_historical")
            if decision["verification"] != "fact_checked":
                reasons.append("not_fact_checked")
            checked = decision.get("verified_at")
            try:
                checked = datetime.fromisoformat(checked.replace("Z", "+00:00")) if checked else None
                if checked is None or checked.tzinfo is None or checked < cutoff:
                    reasons.append("review_date_missing_or_old")
            except (TypeError, ValueError):
                reasons.append("invalid_review_date")
            if changing_topic:
                reasons.append("changing_topic_requires_current_verification")
            claim = {"decision_id": decision["id"], "text": decision["text"],
                     "origin": decision["origin"], "verification": decision["verification"],
                     "evidence": decision["evidence"], "verified_at": decision["verified_at"],
                     "valid_until": decision["valid_until"], "review_reasons": reasons}
            if (decision["active"] and match["role"] == "user" and decision["origin"] == "explicit"
                    and decision["verification"] == "source_checked"):
                claim["review_reasons"] = []
                claim["scope"] = "User preference or instruction only; factual assertions still require verification."
                user_decisions.append(claim)
            else:
                (review if reasons else reusable).append(claim)
        original = read_source(db, match["passage_id"], max_chars=1200)
        source = {key: original[key] for key in ("source_id", "source_version_id", "source_uri", "content_hash", "partial_source", "current")}
        source["locator"] = match["locator"]
        source["read_source_id"] = match["passage_id"]
        source["full_content_deferred"] = True
        message = original.get("original_message")
        # The passage already contains normalized text; include the original only
        # when it adds a distinct short representation rather than another copy.
        if message and message.get("text") != match["text"] and len(json.dumps(message, ensure_ascii=False)) <= 400:
            source["original_message"] = message
        compact_match = {key: match[key] for key in ("passage_id", "title", "text", "role", "project_id", "match_basis", "verification_scope")}
        compact_match['retrieval_channels'] = match.get('retrieval_channels', ['keyword'])
        item = {"match": compact_match, "source": source,
                "reusable_claims": reusable, "reusable_user_decisions": user_decisions,
                "claims_requiring_review": review,
                "action": "review_source_and_reuse_listed_claims" if reusable else
                          "apply_relevant_user_decisions" if user_decisions else "verify_before_factual_reuse"}
        context.append(item)
        if len(json.dumps(packet, ensure_ascii=False)) > max_context_chars - 128:
            context.pop()
            packet["retrieval"]["omitted_count"] += 1
    if retrieval["results"] and not context:
        packet["status"] = "refine_query"
        packet["next_action"] = "Matches exceed the context budget. Narrow the query or call read_source with a search result ID."
    return packet


def complete_task(db, observations, *, authorized=False):
    """Atomically save deliberately selected meaningful results through save_memory.

    authorized reflects permission already established in the task, not a demand
    for a new user confirmation. Observations use save_memory keyword fields.
    No decision or fact-check status is inferred or promoted by this function.
    """
    if authorized is not True:
        raise PermissionError("Saving memory requires authorization in the existing task")
    if not isinstance(observations, list) or any(not isinstance(item, dict) for item in observations):
        raise ValueError("observations must be a list of save_memory argument dictionaries")
    saved = []
    with db.transaction():
        for observation in observations:
            saved.append(save_memory(db, **observation))
    return {"status": "saved" if saved else "no_changes", "saved": saved,
            "verification_policy": "Caller-supplied evidence and verification status retained; no automatic fact checking."}
