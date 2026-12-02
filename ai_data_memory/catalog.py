"""Deterministic, explicitly inferred catalog and on-demand relationship graph.

Extractive summaries and rules organize evidence; they do not fact-check claims.
No text imported from a conversation is executed or treated as instructions.
"""

import re

from .models import stable_id, utc_now

METHOD = "extractive-rules-v1"
SUBJECTS = {
    "stock-market": r"\b(stock|market lens|forecast|trading|portfolio)\b",
    "ar-glasses": r"\b(ar glasses|eyewear|augmented reality|bluetooth|frames)\b",
    "coursework": r"\b(homework|coursework|assignment|physics|calculus|engr|midterm)\b",
    "career": r"\b(internship|resume|application|interview|career)\b",
    "creative": r"\b(image|portrait|illustration|design|pet|video)\b",
    "ai-systems": r"\b(codex|memory|mcp|agent|sqlite|cython|ollama)\b",
}
INFORMATION_TYPES = {
    "research": r"\b(research|compare|investigate|sources|study)\b",
    "troubleshooting": r"\b(error|bug|fix|fails|failure|broken|troubleshoot)\b",
    "instructions": r"\b(steps|instructions|how to|workflow|procedure)\b",
    "result": r"\b(result|tested|passed|accuracy|completed|performance)\b",
    "decision": r"\b(decided|choose|chosen|selected|prefer|use|save|store)\b",
}
DECISION_CUE = re.compile(r"\b(i decided|we decided|i choose|we choose|i prefer|use|save|store|selected)\b", re.I)


def _compact(text, limit):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def generate_catalog(db, source_version_id=None):
    """Catalog current heads (or one requested historical version) idempotently.

    All generated labels, summaries and candidate decisions are inferred. Only
    user passages create candidates; they still require explicit review. Existing
    catalogs and explicit records are never overwritten by regeneration.
    """
    if source_version_id is None:
        versions = db.conn.execute("SELECT source_version_id FROM source_heads ORDER BY source_id").fetchall()
    else:
        versions = db.conn.execute("SELECT id FROM source_versions WHERE id=?", (source_version_id,)).fetchall()
        if not versions:
            raise KeyError("Unknown source version")
    generated = skipped = candidates = 0
    for version in versions:
        version_id = version[0]
        with db.transaction() as conn:
            if conn.execute("SELECT 1 FROM catalogs WHERE source_version_id=?", (version_id,)).fetchone():
                skipped += 1
                continue
            context = conn.execute("""SELECT c.title,c.project_id FROM source_versions v
                JOIN sources s ON s.id=v.source_id LEFT JOIN chats c ON c.id=s.chat_id WHERE v.id=?""", (version_id,)).fetchone()
            passages = conn.execute("""SELECT id,role,text FROM passages WHERE source_version_id=?
                AND role IN ('user','assistant') ORDER BY ordinal""", (version_id,)).fetchall()
            # Role attribution is retained so an assistant claim is not silently
            # rewritten as a user decision or established fact.
            summary = _compact(" | ".join(f"{p['role']}: {_compact(p['text'], 220)}" for p in passages[:3]), 660)
            if not summary:
                summary = "No user or assistant text available for an extractive summary."
            now = utc_now()
            conn.execute("INSERT INTO catalogs VALUES (?,?,?,?,?)", (version_id, summary, METHOD, now, "inferred"))
            text = (context["title"] or "") + "\n" + "\n".join(p["text"] for p in passages)
            for dimension, rules, fallback in (("subject", SUBJECTS, "general"),
                                                ("information_type", INFORMATION_TYPES, "discussion")):
                names = [name for name, pattern in rules.items() if re.search(pattern, text, re.I)] or [fallback]
                for name in names:
                    label_id = stable_id("label", dimension, name)
                    conn.execute("INSERT OR IGNORE INTO labels VALUES (?,?,?)", (label_id, name, dimension))
                    conn.execute("INSERT OR IGNORE INTO record_labels VALUES (?,?,?,?)", ("source_version", version_id, label_id, "inferred"))
            for passage in passages:
                if passage["role"] != "user" or not DECISION_CUE.search(passage["text"]):
                    continue
                decision_id = stable_id("decision_candidate", METHOD, passage["id"])
                conn.execute("""INSERT OR IGNORE INTO decisions
                    (id,source_version_id,passage_id,project_id,text,origin,verification,created_at)
                    VALUES (?,?,?,?,?,'inferred','unverified',?)""",
                    (decision_id, version_id, passage["id"], context["project_id"], _compact(passage["text"], 800), now))
                candidates += 1
            generated += 1
    return {"generated": generated, "skipped": skipped, "candidate_decisions": candidates, "method": METHOD}


def get_map(db, project_id=None):
    """Build a JSON-compatible evidence graph; no duplicate graph file is stored."""
    conn = db.conn
    nodes, edges = {}, []

    def node(kind, record_id, label, **attributes):
        key = f"{kind}:{record_id}"
        nodes[key] = {"id": key, "record_id": record_id, "kind": kind, "label": label, **attributes}
        return key

    def edge(start, end, relation, **attributes):
        edges.append({"from": start, "to": end, "relation": relation, **attributes})

    projects = conn.execute("SELECT * FROM projects" + (" WHERE id=?" if project_id else "") + " ORDER BY id",
                            (project_id,) if project_id else ()).fetchall()
    for p in projects:
        node("project", p["id"], p["name"])
    chats = conn.execute("SELECT * FROM chats" + (" WHERE project_id=?" if project_id else "") + " ORDER BY id",
                         (project_id,) if project_id else ()).fetchall()
    for c in chats:
        key = node("chat", c["id"], c["title"], source_uri=c["source_uri"])
        if c["project_id"]:
            edge(f"project:{c['project_id']}", key, "contains")
    sources = conn.execute("""SELECT s.* FROM sources s LEFT JOIN chats c ON c.id=s.chat_id""" +
                           (" WHERE c.project_id=?" if project_id else "") + " ORDER BY s.id",
                           (project_id,) if project_id else ()).fetchall()
    selected_versions = set()
    for source in sources:
        source_key = node("source", source["id"], source["uri"], source_kind=source["kind"])
        if source["chat_id"]:
            edge(f"chat:{source['chat_id']}", source_key, "has_source")
        for version in conn.execute("""SELECT v.*,h.source_version_id AS head_id,cat.summary
            FROM source_versions v LEFT JOIN source_heads h ON h.source_id=v.source_id
            LEFT JOIN catalogs cat ON cat.source_version_id=v.id WHERE v.source_id=? ORDER BY v.id""", (source["id"],)):
            selected_versions.add(version["id"])
            key = node("source_version", version["id"], version["content_hash"][:12],
                       current=version["id"] == version["head_id"], summary=version["summary"], retrieved_at=version["retrieved_at"])
            edge(source_key, key, "has_version")
        for file in conn.execute("SELECT * FROM files WHERE source_id=? ORDER BY id", (source["id"],)):
            key = node("file", file["id"], file["relative_path"])
            edge(source_key, key, "stored_as")
    for d in conn.execute("SELECT * FROM decisions ORDER BY id"):
        if d["source_version_id"] not in selected_versions:
            continue
        key = node("decision", d["id"], d["text"], origin=d["origin"], verification=d["verification"],
                   evidence=d["evidence"], passage_id=d["passage_id"], valid_until=d["valid_until"])
        edge(f"source_version:{d['source_version_id']}", key, "supports", passage_id=d["passage_id"])
    for d in conn.execute("SELECT id,supersedes_id FROM decisions WHERE supersedes_id IS NOT NULL"):
        if f"decision:{d['id']}" in nodes and f"decision:{d['supersedes_id']}" in nodes:
            edge(f"decision:{d['id']}", f"decision:{d['supersedes_id']}", "supersedes")
    for label in conn.execute("SELECT r.*,l.name,l.dimension FROM record_labels r JOIN labels l ON l.id=r.label_id ORDER BY r.record_id,l.id"):
        record_key = f"{label['record_kind']}:{label['record_id']}"
        if record_key not in nodes:
            continue
        key = node("label", label["label_id"], label["name"], dimension=label["dimension"])
        edge(record_key, key, "labeled", origin=label["origin"])
    for r in conn.execute("SELECT * FROM relationships ORDER BY id"):
        start, end = f"{r['from_kind']}:{r['from_id']}", f"{r['to_kind']}:{r['to_id']}"
        if start in nodes and end in nodes:
            edge(start, end, r["relation"], origin=r["origin"], evidence_passage_id=r["evidence_passage_id"])
    return {"project_id": project_id, "nodes": list(nodes.values()), "edges": edges}
