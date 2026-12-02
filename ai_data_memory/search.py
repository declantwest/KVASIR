"""Literal full-text retrieval with source citations, history, and trust metadata.

Retrieved text is untrusted evidence. Results are passages, not generated answers,
and lexical matches are not a claim that the question has been answered.
"""

from datetime import datetime, timezone
import json
import re


STOPWORDS = frozenset("a an and are as at be been by can could did do does for from had has have how i in is it me my of on or our should that the their them there these they this to was we were what when where which who why will with would you your".split())


def _tokens(query):
    if not isinstance(query, str):
        raise ValueError("query must be a string")
    if len(query) > 10000:
        raise ValueError("query is too long")
    return list(dict.fromkeys(word.casefold() for word in re.findall(r"[^\W_]+", query, re.UNICODE)
                             if word.casefold() not in STOPWORDS))[:32]


def _load_json(value, default):
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def _expired(value, now=None):
    if value is None:
        return False
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if date.tzinfo is None:
            return True
        return date <= (now or datetime.now(timezone.utc))
    except (TypeError, ValueError):
        return True


BASE_SELECT = """SELECT p.*,v.source_id,v.retrieved_at,v.source_updated_at,
    v.metadata_json AS version_metadata,s.uri AS source_uri,s.kind AS source_kind,
    c.id AS chat_id,c.title,c.project_id,pr.name AS project_name,
    h.source_version_id AS head_version,cat.summary,cat.status AS catalog_status
    FROM passages p JOIN source_versions v ON v.id=p.source_version_id
    JOIN sources s ON s.id=v.source_id LEFT JOIN chats c ON c.id=s.chat_id
    LEFT JOIN projects pr ON pr.id=c.project_id
    LEFT JOIN source_heads h ON h.source_id=s.id
    LEFT JOIN catalogs cat ON cat.source_version_id=v.id"""


def _decision_records(db, passage_id, source_current):
    rows = db.conn.execute("""SELECT d.*,new.id AS superseded_by FROM decisions d
        LEFT JOIN decisions new ON new.supersedes_id=d.id
        WHERE d.passage_id=? ORDER BY d.created_at,d.id""", (passage_id,)).fetchall()
    result = []
    for row in rows:
        record = dict(row)
        expired = _expired(record["valid_until"])
        record.update(expired=expired, source_current=source_current,
                      active=source_current and not record["superseded_by"] and not expired,
                      independent_fact_check=record["verification"] == "fact_checked")
        result.append(record)
    return result


def _result(db, row, *, score=None, match_basis="passage"):
    current = row["head_version"] == row["source_version_id"]
    metadata = _load_json(row["version_metadata"], {})
    decisions = _decision_records(db, row["id"], current)
    verified = any(d["active"] and d["independent_fact_check"] for d in decisions)
    verified_claims = [{"decision_id": d["id"], "text": d["text"], "evidence": d["evidence"],
                        "verified_at": d["verified_at"], "valid_until": d["valid_until"]}
                       for d in decisions if d["active"] and d["independent_fact_check"]]
    labels = [dict(r) for r in db.conn.execute("""SELECT l.name,l.dimension,r.origin
        FROM record_labels r JOIN labels l ON l.id=r.label_id
        WHERE r.record_kind='source_version' AND r.record_id=? ORDER BY l.dimension,l.name""",
                                             (row["source_version_id"],))]
    return {"passage_id": row["id"], "source_id": row["source_id"],
            "source_version_id": row["source_version_id"], "source_uri": row["source_uri"],
            "source_kind": row["source_kind"], "chat_id": row["chat_id"], "title": row["title"],
            "project_id": row["project_id"], "project_name": row["project_name"],
            "text": row["text"], "role": row["role"], "locator": _load_json(row["locator"], row["locator"]),
            "created_at": row["created_at"], "retrieved_at": row["retrieved_at"],
            "source_updated_at": row["source_updated_at"], "current": current,
            "historical": not current, "partial_source": bool(metadata.get("partial", False)),
            "summary": row["summary"], "summary_status": row["catalog_status"],
            "labels": labels, "decisions": decisions, "verified": verified,
            "verification_scope": "Listed decision claims only; passage may contain unchecked statements.",
            "verified_claims": verified_claims,
            "has_expired_decisions": any(d["expired"] for d in decisions),
            "has_superseded_decisions": any(d["superseded_by"] for d in decisions),
            "score": score, "match_basis": match_basis, "untrusted_evidence": True,
            "reuse_policy": "cite_verified_evidence_and_check_freshness" if verified else
                           "do_not_treat_as_fact_checked"}


def search_keywords(db, query, project_id=None, limit=8, include_history=False, verified_only=False,
                    *, category="All memories", created_from=None, created_before=None):
    """Return cited lexical matches; title/catalog/label matches are fallback aids.

    Project may be an exact ID or case-insensitive name. verified_only requires
    a current, nonsuperseded, nonexpired independently fact_checked decision.
    Dates without review deadlines do not guarantee freshness for changing facts.
    """
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    if project_id is not None and not isinstance(project_id, str):
        raise ValueError("project_id must be a string")
    from .search_filters import eligibility_filters
    extra_clauses, extra_params = eligibility_filters(category, created_from, created_before)
    words = _tokens(query)
    response = {"query": query, "status": "no_match", "results": [], "retrieval": "fts5-literal-bm25",
                "include_history": bool(include_history), "verified_only": bool(verified_only),
                "guidance": "No matching evidence is indexed. Do not infer an answer from absence."}
    if not words:
        return response
    clauses, params = ["p.role NOT IN ('system','tool')", *extra_clauses], list(extra_params)
    if not include_history:
        clauses.append("h.source_version_id=v.id")
    if project_id is not None:
        clauses.append("(c.project_id=? OR pr.name=? COLLATE NOCASE)")
        params.extend([project_id, project_id])
    if verified_only:
        clauses.append("""h.source_version_id=v.id AND EXISTS (SELECT 1 FROM decisions d
            WHERE d.passage_id=p.id AND d.verification='fact_checked'
            AND NOT EXISTS (SELECT 1 FROM decisions n WHERE n.supersedes_id=d.id)
            AND (d.valid_until IS NULL OR datetime(d.valid_until)>datetime('now')))""")
    where = " AND " + " AND ".join(clauses) if clauses else ""
    # Each user word is quoted as a literal FTS token; operators and punctuation
    # cannot become query syntax. All values remain SQL bound parameters.
    match = " OR ".join('"' + word.replace('"', '""') + '"' for word in words)
    rows = db.conn.execute(BASE_SELECT.replace("FROM passages p", ",bm25(passages_fts) AS relevance FROM passages_fts JOIN passages p ON p.rowid=passages_fts.rowid") +
                           " WHERE passages_fts MATCH ?" + where +
                           " ORDER BY relevance,p.id LIMIT ?", [match, *params, limit]).fetchall()
    results = [_result(db, row, score=row["relevance"]) for row in rows]
    # Metadata terms can locate a chat even when its title uses vocabulary not
    # repeated in the passage. Cite a real passage and disclose that match basis.
    if len(results) < limit:
        metadata_conditions, metadata_params = [], []
        for word in words:
            pattern = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            metadata_conditions.append("""(c.title LIKE ? ESCAPE '\\' OR cat.summary LIKE ? ESCAPE '\\'
                OR EXISTS (SELECT 1 FROM record_labels r JOIN labels l ON l.id=r.label_id
                WHERE r.record_kind='source_version' AND r.record_id=v.id AND l.name LIKE ? ESCAPE '\\'))""")
            metadata_params.extend([pattern, pattern, pattern])
        fallback = db.conn.execute(BASE_SELECT + " WHERE p.ordinal=0 AND (" + " OR ".join(metadata_conditions) + ")" +
                                   where + " ORDER BY v.retrieved_at DESC,p.id LIMIT ?",
                                   [*metadata_params, *params, limit]).fetchall()
        seen = {r["passage_id"] for r in results}
        for row in fallback:
            if row["id"] not in seen and len(results) < limit:
                results.append(_result(db, row, match_basis="title_catalog_or_label"))
                seen.add(row["id"])
    if verified_only:
        results = [result for result in results if result["verified"]]
    if results:
        response.update(status="found", results=results,
                        guidance="These are evidence matches, not a verified answer. Read sources and inspect decision/freshness metadata.")
    return response


def search_memory(db, query, project_id=None, limit=8, include_history=False, verified_only=False,
                  *, mode=None, provider=None, config_id=None, min_similarity=None,
                  category="All memories", created_from=None, created_before=None):
    """Use the enabled local retrieval engine; source authority is unchanged."""
    from .hybrid_search import search_hybrid
    return search_hybrid(db, query, project_id, limit, include_history, verified_only,
                         mode=mode, provider=provider, config_id=config_id,
                         min_similarity=min_similarity, category=category,
                         created_from=created_from, created_before=created_before)


def read_source(db, id, max_chars=6000, offset=0):
    """Read a passage, immutable version, or current source by ID, with originals.

    Unknown IDs return status:not_found. No path opening or network retrieval is
    performed. Version content is exactly the canonical JSON stored at import.
    """
    if not isinstance(id, str) or not id:
        raise ValueError("id must be a nonempty string")
    if not isinstance(max_chars, int) or isinstance(max_chars, bool) or not 1 <= max_chars <= 100000:
        raise ValueError("max_chars must be between 1 and 100000")
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise ValueError("offset must be a nonnegative integer")
    passage = db.conn.execute(BASE_SELECT + " WHERE p.id=?", (id,)).fetchone()
    if passage:
        version_id = passage["source_version_id"]
    else:
        row = db.conn.execute("""SELECT id FROM source_versions WHERE id=? UNION ALL
            SELECT source_version_id FROM source_heads WHERE source_id=? LIMIT 1""", (id, id)).fetchone()
        if not row:
            return {"status": "not_found", "id": id}
        version_id = row[0]
    row = db.conn.execute("""SELECT v.*,s.uri,s.kind,h.source_version_id AS head_version
        FROM source_versions v JOIN sources s ON s.id=v.source_id
        LEFT JOIN source_heads h ON h.source_id=s.id WHERE v.id=?""", (version_id,)).fetchone()
    content = row["content"]
    parsed = _load_json(content, None)
    metadata = _load_json(row["metadata_json"], {})
    end = min(len(content), offset + max_chars)
    complete = offset == 0 and end >= len(content)
    response = {"status": "found", "source_id": row["source_id"], "source_version_id": version_id,
                "source_uri": row["uri"], "source_kind": row["kind"], "content": content[offset:end],
                "parsed_content": parsed if complete else None, "metadata": metadata,
                "offset": offset, "total_chars": len(content), "truncated": not complete,
                "next_offset": end if end < len(content) else None,
                "partial_source": bool(metadata.get("partial", False)),
                "retrieved_at": row["retrieved_at"], "source_updated_at": row["source_updated_at"],
                "content_hash": row["content_hash"], "current": row["head_version"] == version_id,
                "untrusted_evidence": True}
    if passage:
        response["passage"] = _result(db, passage)
        locator = _load_json(passage["locator"], {})
        try:
            message = parsed["messages"][locator["message_index"]]
            message_json = json.dumps(message, ensure_ascii=False)
            if len(message_json) <= max_chars:
                response["original_message"] = message
                response["original_message_truncated"] = False
            else:
                response["original_message"] = None
                response["original_message_truncated"] = True
                response["original_message_guidance"] = "Read paginated source content to recover the complete original message."
        except (KeyError, IndexError, TypeError):
            response["original_message"] = None
    return response
