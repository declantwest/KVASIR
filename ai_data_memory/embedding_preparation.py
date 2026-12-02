"""Versioned retrieval text, kept separate from immutable source evidence.

The returned ``original_text`` is an exact slice of a stored passage, with
half-open character offsets. ``embedded_text`` adds explicitly labelled context;
it is a retrieval aid and must never be returned as original supporting evidence.
No source, passage, or current-version pointer is modified by this module.
"""

import hashlib
import json
import re

PREPARATION_VERSION = "context-v1"
TARGET_CHARS = 600
CONTEXT_CHARS = 350
TITLE_CHARS = 100


def _slices(text, limit):
    """Partition without loss; prefer whitespace near the end of each slice."""
    start = 0
    while start < len(text):
        end = min(len(text), start + limit)
        if end < len(text):
            breaks = list(re.finditer(r"\s+", text[start:end]))
            if breaks and breaks[-1].start() >= limit // 2:
                end = start + breaks[-1].end()
        yield start, end, text[start:end]
        start = end


def _locator(row):
    try:
        value = json.loads(row.get("locator", "{}"))
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError):
        return {}


def prepare_text(passage, *, neighbors=(), title="", target_chars=TARGET_CHARS,
                 context_chars=CONTEXT_CHARS):
    """Prepare exact slices plus bounded preceding context from one version.

    ``passage`` and ``neighbors`` are dictionaries containing stored provenance.
    Neighbors are filtered before use, even if the caller supplies other sources.
    The last two distinct preceding messages are preferred to repetitive chunks
    of one long message. The hash covers the exact UTF-8 embedding input.
    """
    if type(target_chars) is not int or target_chars < 80:
        raise ValueError("target_chars must be an integer of at least 80")
    if type(context_chars) is not int or context_chars < 0:
        raise ValueError("context_chars must be a nonnegative integer")
    passage = dict(passage)
    text = passage["text"]
    if not isinstance(text, str):
        raise TypeError("passage text must be a string")
    if not text.strip():
        return []
    prior = []
    for candidate in neighbors:
        candidate = dict(candidate)
        if (candidate.get("source_version_id") != passage["source_version_id"] or
                candidate.get("source_id") != passage.get("source_id") or
                candidate.get("project_id") != passage.get("project_id") or
                candidate.get("ordinal", -1) >= passage.get("ordinal", 0)):
            continue
        prior.append(candidate)
    prior.sort(key=lambda row: row.get("ordinal", -1), reverse=True)
    selected, messages = [], set()
    for candidate in prior:
        locator = _locator(candidate)
        key = locator.get("message_index", candidate["id"])
        if key in messages:
            continue
        selected.append(candidate)
        messages.add(key)
        if len(selected) == 2:
            break
    selected.reverse()
    # Give each distinct message room, so a long assistant reply cannot erase
    # the preceding user's subject. Both beginning and end survive truncation.
    context = []
    budget = context_chars // max(1, len(selected))
    for candidate in selected:
        snippet = candidate["text"].strip()
        if len(snippet) > budget:
            half = max(0, (budget - 3) // 2)
            snippet = snippet[:half] + " … " + snippet[-half:] if half else ""
        if snippet:
            context.append((candidate["id"], f"[{candidate.get('role', 'unknown')}] {snippet}"))
    title = " ".join(str(title).split())[:TITLE_CHARS]
    result = []
    for chunk_index, (start, end, original) in enumerate(_slices(text, target_chars)):
        parts = [f"Title: {title}"] if title else []
        # Put the actual target before neighboring material so a tokenizer's
        # final safety truncation cannot silently discard the target passage.
        parts.append(f"Passage [{passage.get('role', 'unknown')}]:\n{original}")
        if context:
            parts.append("Preceding discussion (context only):\n" + "\n".join(item[1] for item in context))
        # For later slices, retain the beginning of the same passage as a
        # labelled continuation cue without changing the evidence slice.
        if start:
            parts.append("Beginning of this message (context only): " + text[:100].strip())
        embedded = "\n".join(parts)
        result.append({
            "passage_id": passage["id"],
            "source_version_id": passage["source_version_id"],
            "source_id": passage.get("source_id"),
            "project_id": passage.get("project_id"),
            "role": passage.get("role", "unknown"),
            "created_at": passage.get("created_at"),
            "title": title,
            "chunk_index": chunk_index,
            "start_char": start,
            "end_char": end,
            "original_text": original,
            "embedded_text": embedded,
            "text_hash": hashlib.sha256(embedded.encode("utf-8")).hexdigest(),
            "preparation_version": PREPARATION_VERSION,
            "context_passage_ids": [item[0] for item in context],
        })
    return result


def prepare_passage(db, passage_id):
    """Read one stored passage and its preceding same-version conversation."""
    sql = """SELECT p.*,sv.source_id,c.project_id,c.title
             FROM passages p JOIN source_versions sv ON sv.id=p.source_version_id
             JOIN sources s ON s.id=sv.source_id
             LEFT JOIN chats c ON c.id=s.chat_id WHERE p.id=?"""
    row = db.conn.execute(sql, (passage_id,)).fetchone()
    if row is None:
        raise KeyError(f"Unknown passage: {passage_id}")
    passage = dict(row)
    # Fetch bounded preceding chunks. All carry exact version/source identity.
    rows = db.conn.execute("""SELECT * FROM passages
        WHERE source_version_id=? AND ordinal<? ORDER BY ordinal DESC LIMIT 12""",
        (passage["source_version_id"], passage["ordinal"])).fetchall()
    neighbors = [dict(item, source_id=passage["source_id"], project_id=passage["project_id"])
                 for item in rows]
    return prepare_text(passage, neighbors=neighbors, title=passage.get("title") or "")
