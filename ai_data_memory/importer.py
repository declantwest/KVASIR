"""Audited, idempotent import of normalized exports and active ChatGPT branches.

No network access or automatic chat discovery occurs. Export files must be placed
inside AI_Data_Memory before importing. Stored source content retains the original
message text; normalized passage chunks are retrieval aids, not source evidence.
"""

from datetime import datetime, timezone
import json
import sqlite3
from uuid import uuid4

from .models import ChatInput, confined_path, content_hash, stable_id, utc_now
from .textops import chunk_text


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _date(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc).isoformat()
    return str(value)


def _parts(content):
    if isinstance(content, str):
        return content
    if not isinstance(content, dict):
        return ""
    if isinstance(content.get("text"), str):
        return content["text"]
    parts = content.get("parts", [])
    return "\n".join(p if isinstance(p, str) else p.get("text", "")
                     for p in parts if isinstance(p, str) or isinstance(p, dict))


def _chatgpt(record):
    mapping = record["mapping"]
    current = record.get("current_node")
    if not current:
        # Choosing a random leaf risks indexing an abandoned conversation branch.
        raise ValueError("ChatGPT export requires current_node for active-branch import")
    branch, seen = [], set()
    while current is not None:
        if current in seen or current not in mapping:
            raise ValueError("Invalid or cyclic ChatGPT conversation ancestry")
        seen.add(current)
        node = mapping[current]
        branch.append((current, node.get("message")))
        current = node.get("parent")
    messages = []
    for node_id, message in reversed(branch):
        if not message:
            continue
        text = _parts(message.get("content"))
        if not text:
            continue
        role = message.get("author", {}).get("role", "unknown")
        messages.append({"id": message.get("id", node_id), "node_id": node_id,
                         "role": role if role in {"user", "assistant", "system", "tool"} else "unknown",
                         "text": text, "created_at": _date(message.get("create_time")),
                         "original_content": message.get("content")})
    external_id = str(record.get("id") or record.get("conversation_id") or "")
    return ChatInput(external_id=external_id, title=record.get("title", "Untitled"),
                     messages=messages, provider="chatgpt", project_id=record.get("project_id"),
                     source_uri="https://chatgpt.com/c/" + external_id,
                     updated_at=_date(record.get("update_time")),
                     metadata={"format": "chatgpt-export", "current_node": record["current_node"],
                               "unindexed_nodes": len(mapping) - len(branch)})


def _snapshot(record):
    thread = record["thread"]
    turns = record.get("turns", [])
    if record.get("page", {}).get("order") == "newest_first":
        turns = list(reversed(turns))
    messages = []
    for turn in turns:
        for item in turn.get("items", []):
            kind = item.get("type")
            if kind not in {"userMessage", "agentMessage"}:
                continue
            text = item.get("text")
            if text is None:
                content = item.get("content", [])
                text = "\n".join(p.get("text", "") for p in content if p.get("type") == "text")
            if text:
                messages.append({"id": item.get("id", str(len(messages))),
                                 "role": "user" if kind == "userMessage" else "assistant",
                                 "text": text, "turn_id": turn.get("id"),
                                 "created_at": _date(item.get("createdAt") or item.get("created_at")
                                                     or turn.get("startedAt"))})
    return ChatInput(external_id=str(thread["id"]), title=thread.get("title", "Untitled"),
                     provider=thread.get("kind", "codex"), messages=messages,
                     project_id=thread.get("projectId"),
                     source_uri="codex-thread:" + str(thread["id"]),
                     updated_at=_date(thread.get("updatedAt")),
                     metadata={"format": "read_thread", "partial": True,
                               "text_turn_pagination_complete": not record.get("page", {}).get("hasMore", False),
                               "next_cursor": record.get("page", {}).get("nextCursor"),
                               "limitations": [
                                   "Connected text snapshot; images, attachments, and tool outputs are not imported.",
                                   "Connector can truncate oversized items; pagination completion does not guarantee full source coverage."]})


def normalize_chat(record, *, provider="export"):
    """Accept ChatInput, normalized dictionaries, ChatGPT exports, read_thread snapshots."""
    if isinstance(record, ChatInput):
        return record
    if not isinstance(record, dict):
        raise ValueError("Each conversation must be an object")
    if "mapping" in record:
        return _chatgpt(record)
    if "thread" in record and "turns" in record:
        return _snapshot(record)
    allowed = {"external_id", "title", "messages", "provider", "project_id", "source_uri", "updated_at", "metadata"}
    values = {key: value for key, value in record.items() if key in allowed}
    values.setdefault("provider", provider)
    for field in ("external_id", "title", "provider"):
        if field in values and not isinstance(values[field], str):
            raise ValueError(f"{field} must be a string")
    if not isinstance(values.get("messages", []), list):
        raise ValueError("messages must be a list")
    if values.get("project_id") is not None and not isinstance(values["project_id"], str):
        raise ValueError("project_id must be a string")
    if not isinstance(values.get("metadata", {}), dict):
        raise ValueError("metadata must be an object")
    return ChatInput(**values)


def import_chat(db, chat):
    """Import one normalized conversation atomically; return IDs and change status.

    Call import_payload for a durable import ledger. Existing content is reused,
    including an A->B->A reversion, with source_heads indicating the current view.
    """
    chat = normalize_chat(chat)
    now = utc_now()
    chat_id = stable_id("chat", chat.provider, chat.external_id)
    source_id = stable_id("source", chat_id)
    uri = chat.source_uri or f"{chat.provider}:chat:{chat.external_id}"
    canonical = _json({"title": chat.title, "messages": chat.messages, "metadata": chat.metadata})
    digest = content_hash(canonical)
    version_id = stable_id("source_version", source_id, digest)
    project_id = None
    with db.transaction() as conn:
        previous = conn.execute("SELECT source_version_id FROM source_heads WHERE source_id=?", (source_id,)).fetchone()
        previous_date = conn.execute("SELECT source_updated_at FROM source_import_state WHERE source_id=?", (source_id,)).fetchone()
        stale = bool(chat.updated_at and previous_date and previous_date[0] and
                     datetime.fromisoformat(chat.updated_at.replace("Z", "+00:00")) <
                     datetime.fromisoformat(previous_date[0].replace("Z", "+00:00")))
        if chat.project_id:
            existing = conn.execute("SELECT id FROM projects WHERE id=?", (chat.project_id,)).fetchone()
            project_id = existing[0] if existing else stable_id("project", chat.provider, chat.project_id)
            conn.execute("INSERT OR IGNORE INTO projects VALUES (?,?,?,?,?)",
                         (project_id, chat.project_id, "Imported project identifier", now, now))
        conn.execute("""INSERT INTO chats VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO NOTHING""" if stale else """INSERT INTO chats VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET project_id=excluded.project_id,title=excluded.title,
            source_uri=excluded.source_uri,updated_at=excluded.updated_at,metadata_json=excluded.metadata_json""",
                     (chat_id, chat.provider, chat.external_id, project_id, chat.title, uri, now,
                      chat.updated_at or now, _json(chat.metadata)))
        conn.execute("INSERT OR IGNORE INTO sources VALUES (?,?,?,?,?)", (source_id, chat_id, uri, "chat", now))
        exists = conn.execute("SELECT id FROM source_versions WHERE id=?", (version_id,)).fetchone()
        if not exists:
            conn.execute("INSERT INTO source_versions VALUES (?,?,?,?,?,?,?)",
                         (version_id, source_id, digest, canonical, now, chat.updated_at, _json(chat.metadata)))
            ordinal = 0
            for index, message in enumerate(chat.messages):
                for chunk_index, text in enumerate(chunk_text(message["text"])):
                    passage_id = stable_id("passage", version_id, str(ordinal))
                    locator = _json({"message_index": index, "message_id": message.get("id"),
                                     "chunk_index": chunk_index})
                    conn.execute("INSERT INTO passages VALUES (?,?,?,?,?,?,?)",
                                 (passage_id, version_id, ordinal, message.get("role", "unknown"),
                                  text, locator, message.get("created_at")))
                    ordinal += 1
        if not stale:
            conn.execute("""INSERT INTO source_heads VALUES (?,?,?) ON CONFLICT(source_id)
                DO UPDATE SET source_version_id=excluded.source_version_id,observed_at=excluded.observed_at""",
                         (source_id, version_id, now))
            conn.execute("""INSERT INTO source_import_state VALUES (?,?) ON CONFLICT(source_id)
                DO UPDATE SET source_updated_at=excluded.source_updated_at""", (source_id, chat.updated_at))
            from .automatic_index import index_source_automatically
            index_source_automatically(db, version_id)
            from .working_memory_runtime import ingest_source
            ingest_source(db, version_id)
    return {"chat_id": chat_id, "source_id": source_id, "source_version_id": version_id,
            "project_id": project_id, "stale_observation": stale, "promoted_to_current": not stale,
            "status": "unchanged" if exists and (stale or (previous and previous[0] == version_id)) else "imported"}


def import_payload(db, payload, *, provider="export", source_uri="memory:payload"):
    """Import records with per-item rollback and a persistent success/error ledger."""
    if isinstance(payload, dict) and "conversations" in payload:
        records = payload["conversations"]
    elif isinstance(payload, list):
        records = payload
    else:
        records = [payload]
    if not isinstance(records, list):
        raise ValueError("conversations must be a list")
    run_id, now = str(uuid4()), utc_now()
    with db.transaction() as conn:
        conn.execute("INSERT INTO import_runs(id,provider,source_uri,started_at,status) VALUES (?,?,?,?,?)",
                     (run_id, provider, source_uri, now, "running"))
    results, errors, counts, seen = [], [], {"imported": 0, "unchanged": 0}, {}
    for index, record in enumerate(records):
        candidate_id = str(record.external_id if isinstance(record, ChatInput) else
                           (record.get("external_id") or record.get("id") or f"item:{index}")
                           if isinstance(record, dict) else f"item:{index}")
        seen[candidate_id] = seen.get(candidate_id, 0) + 1
        ledger_id = candidate_id if seen[candidate_id] == 1 else f"{candidate_id}#item:{index}"
        try:
            chat = normalize_chat(record, provider=provider)
            with db.transaction() as conn:
                result = import_chat(db, chat)
                conn.execute("INSERT INTO import_items VALUES (?,?,?,?,?)",
                             (run_id, ledger_id, result["source_version_id"], result["status"], None))
            counts[result["status"]] += 1
            results.append(result)
        except (ValueError, TypeError, KeyError, OverflowError, sqlite3.IntegrityError) as exc:
            error = f"{type(exc).__name__}: {exc}"
            with db.transaction() as conn:
                conn.execute("INSERT INTO import_items VALUES (?,?,?,?,?)", (run_id, ledger_id, None, "failed", error))
            errors.append({"external_id": ledger_id, "error": error})
    status = "partial" if errors and results else "failed" if errors else "success"
    with db.transaction() as conn:
        conn.execute("""UPDATE import_runs SET completed_at=?,status=?,imported_count=?,unchanged_count=?,error=? WHERE id=?""",
                     (utc_now(), status, counts["imported"], counts["unchanged"], _json(errors) if errors else None, run_id))
    return {"run_id": run_id, "status": status, **counts, "failed": len(errors), "items": results, "errors": errors}


def import_file(db, path, *, provider="export"):
    """Read a UTF-8 JSON export inside the root; record parse failures in the ledger."""
    path = confined_path(path)
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        now, run_id = utc_now(), str(uuid4())
        with db.transaction() as conn:
            conn.execute("""INSERT INTO import_runs(id,provider,source_uri,started_at,completed_at,status,error)
                            VALUES (?,?,?,?,?,'failed',?)""", (run_id, provider, path.as_uri(), now, now, str(exc)))
        return {"run_id": run_id, "status": "failed", "imported": 0, "unchanged": 0,
                "failed": 1, "items": [], "errors": [{"error": str(exc)}]}
    return import_payload(db, payload, provider=provider, source_uri=path.as_uri())
