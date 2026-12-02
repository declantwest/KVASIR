"""Deliberate, sourced memory writes; verification is never inferred."""

from dataclasses import asdict
from datetime import datetime, timezone
import json
from urllib.parse import urlparse

from .catalog import generate_catalog
from .importer import import_chat
from .models import ChatInput, DecisionInput, stable_id, utc_now
from .textops import normalize_text

# Deliberate concept writes are also available through the service entrypoint.
from .concepts import (save_concept, assign_concept, review_concept_assignment,
                       link_concepts, configure_concept_policy)
from .automatic_index import maintain_automatic_index


def save_memory(db, text, title="Saved memory", project_id=None, source_uri=None,
                external_id=None, role="assistant", origin="inferred",
                verification="unverified", evidence=None, verified_at=None,
                valid_until=None, supersedes_id=None, passage_id=None):
    """Save one short claim and its provenance, optionally citing an existing passage.

    Text is limited to one 1200-character retrieval passage. fact_checked means
    the caller deliberately attests to checking the claim against the supplied
    evidence; this function does not independently visit or verify that evidence.
    """
    if not isinstance(text, str) or not text.strip() or len(normalize_text(text)) > 1200:
        raise ValueError("text must be a nonempty claim of at most 1200 normalized characters")
    if not isinstance(title, str) or not title.strip() or len(title) > 300:
        raise ValueError("title must be a nonempty string of at most 300 characters")
    if role not in {"user", "assistant"}:
        raise ValueError("Saved claims require user or assistant provenance")
    for name, value in (("project_id", project_id), ("source_uri", source_uri),
                        ("external_id", external_id), ("evidence", evidence),
                        ("passage_id", passage_id), ("supersedes_id", supersedes_id)):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"{name} must be a nonempty string when supplied")
    # Validate before any writes. Actual version/passage IDs are resolved below.
    candidate = DecisionInput(text=text, source_version_id="pending", passage_id="pending",
                              origin=origin, verification=verification, evidence=evidence,
                              verified_at=verified_at, valid_until=valid_until, supersedes_id=supersedes_id)
    if verification != "unverified":
        if not evidence.strip():
            raise ValueError("Verified claims require nonblank evidence")
        checked = datetime.fromisoformat(verified_at.replace("Z", "+00:00"))
        if checked > datetime.now(timezone.utc):
            raise ValueError("verified_at cannot be in the future")
        if valid_until and datetime.fromisoformat(valid_until.replace("Z", "+00:00")) <= checked:
            raise ValueError("valid_until must follow verified_at")
    with db.transaction() as conn:
        if passage_id:
            passage = conn.execute("""SELECT p.*,c.project_id,s.uri FROM passages p
                JOIN source_versions v ON v.id=p.source_version_id JOIN sources s ON s.id=v.source_id
                LEFT JOIN chats c ON c.id=s.chat_id WHERE p.id=?""", (passage_id,)).fetchone()
            if not passage or passage["role"] not in {"user", "assistant"}:
                raise ValueError("A user or assistant evidence passage is required")
            if normalize_text(text) not in normalize_text(passage["text"]):
                raise ValueError("Claim must be an exact excerpt of the cited passage")
            if project_id is not None and project_id != passage["project_id"]:
                raise ValueError("Project must match the evidence passage")
            project_id = passage["project_id"]
            version_id = passage["source_version_id"]
            if source_uri is not None and source_uri != passage["uri"]:
                raise ValueError("source_uri must match the cited passage's stored source")
            source_uri = passage["uri"]
            imported = None
        else:
            if not source_uri or not urlparse(source_uri).scheme:
                raise ValueError("New memories require a source_uri with a URI scheme")
            note_id = external_id or stable_id("memory_note", source_uri, title, project_id or "")
            imported = import_chat(db, ChatInput(external_id=note_id, title=title,
                                   messages=[{"role": role, "text": text}], provider="memory",
                                   project_id=project_id, source_uri=source_uri,
                                   metadata={"kind": "deliberately_saved_note"}))
            version_id, project_id = imported["source_version_id"], imported["project_id"]
            conn.execute("UPDATE sources SET kind='note' WHERE id=?", (imported["source_id"],))
            from .working_memory_runtime import ingest_source
            ingest_source(db,imported["source_version_id"])
            passage_id = conn.execute("SELECT id FROM passages WHERE source_version_id=? ORDER BY ordinal LIMIT 1", (version_id,)).fetchone()[0]
        if verification != "unverified" and (not source_uri or not urlparse(source_uri).scheme):
            raise ValueError("Verified claims require a source URI")
        candidate = DecisionInput(**{**asdict(candidate), "source_version_id": version_id, "passage_id": passage_id})
        payload = json.dumps(asdict(candidate), ensure_ascii=False, sort_keys=True)
        decision_id = stable_id("saved_decision", payload)
        if supersedes_id:
            old = conn.execute("SELECT project_id FROM decisions WHERE id=?", (supersedes_id,)).fetchone()
            if not old or old["project_id"] != project_id:
                raise ValueError("Superseded decision must exist in the same project")
            if supersedes_id == decision_id:
                raise ValueError("A decision cannot supersede itself")
            successor = conn.execute("SELECT id FROM decisions WHERE supersedes_id=?", (supersedes_id,)).fetchone()
            if successor and successor["id"] != decision_id:
                raise ValueError("This decision already has a successor; supersede the latest decision")
        conn.execute("""INSERT OR IGNORE INTO decisions
            (id,source_version_id,passage_id,project_id,text,origin,verification,evidence,
             verified_at,valid_until,created_at,supersedes_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (decision_id, version_id, passage_id, project_id, text, origin, verification,
             evidence, verified_at, valid_until, utc_now(), supersedes_id))
        generate_catalog(db, version_id)
    return {"status": "saved", "decision_id": decision_id, "passage_id": passage_id,
            "source_version_id": version_id, "project_id": project_id, "origin": origin,
            "verification": verification, "source_uri": source_uri,
            "verification_method": "caller_attested" if verification != "unverified" else "none",
            "import": imported}
