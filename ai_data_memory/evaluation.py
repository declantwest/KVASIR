"""Repeatable synthetic evaluation; never seeds fixtures into production memory."""

from pathlib import Path
import tempfile

from .backup import create_backup, restore_backup
from .bootstrap import bootstrap, REVIEWED_AT
from .database import Database
from .importer import import_chat
from .models import ChatInput, ROOT
from .search import read_source, search_memory
from .service import save_memory
from .workflow import begin_task


def run_evaluation():
    """Exercise known evidence, uncertainty, history, bootstrap reuse, and restore."""
    runtime = ROOT / ".test-runtime"
    runtime.mkdir(exist_ok=True)
    checks = []

    def check(name, passed, detail):
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    with tempfile.TemporaryDirectory(dir=runtime) as directory:
        folder = Path(directory)
        with Database(folder / "evaluation.sqlite") as db:
            imported = import_chat(db, ChatInput("synthetic-known", "Synthetic material",
                [{"role": "assistant", "text": "In this synthetic fixture, the connector material is copper."}], project_id="evaluation"))
            result = search_memory(db, "connector material", project_id="evaluation")
            check("known_evidence_retrieved", result["status"] == "found" and "copper" in result["results"][0]["text"],
                  "Lexical evidence found with project isolation; this does not verify its factual truth.")
            check("unknown_answer_admits_absence", search_memory(db, "unindexedquasar")["status"] == "no_match",
                  "Unknown questions do not produce invented answers.")
            check("unverified_claim_not_promoted", search_memory(db, "copper", verified_only=True)["status"] == "no_match",
                  "Importing assistant text does not confer fact checking.")
            source = read_source(db, imported["source_id"])
            check("source_provenance_preserved", source["current"] and "synthetic fixture" in source["content"],
                  "Exact source and stable version IDs remain available.")
            old = import_chat(db, ChatInput("synthetic-revision", "Revision", [{"role": "user", "text": "purple revision"}]))
            import_chat(db, ChatInput("synthetic-revision", "Revision", [{"role": "user", "text": "green revision"}]))
            check("old_revision_not_current", search_memory(db, "purple")["status"] == "no_match" and
                  search_memory(db, "purple", include_history=True)["results"][0]["historical"],
                  "Old versions are available only as annotated history.")
            first = save_memory(db, "Use the synthetic copper connector.", title="Synthetic choice", source_uri="note:synthetic-choice",
                                role="user", origin="explicit")
            save_memory(db, "Use the synthetic brass connector.", title="Synthetic choice", source_uri="note:synthetic-choice",
                        role="user", origin="explicit", supersedes_id=first["decision_id"])
            historic = search_memory(db, "copper", include_history=True)
            superseded = [d for r in historic["results"] for d in r["decisions"] if d["id"] == first["decision_id"]]
            check("superseded_decision_annotated", bool(superseded) and not superseded[0]["active"] and bool(superseded[0]["superseded_by"]),
                  "Replaced preferences remain evidence, not active instructions.")
            save_memory(db, "The synthetic stale measurement was 12 units.", source_uri="note:synthetic-stale",
                        verification="fact_checked", evidence="Synthetic instrument fixture", verified_at="2020-01-01T00:00:00+00:00",
                        valid_until="2020-02-01T00:00:00+00:00")
            stale = search_memory(db, "stale measurement")
            check("expired_fact_requires_review", stale["results"][0]["has_expired_decisions"] and
                  search_memory(db, "stale", verified_only=True)["status"] == "no_match",
                  "Expired verified evidence cannot pass the verified-only filter.")
            seeded = bootstrap(db)
            before = db.conn.execute("SELECT count(*) FROM source_versions").fetchone()[0]
            decision_dates = dict(db.conn.execute("SELECT id,verified_at FROM decisions"))
            second = bootstrap(db)
            after = db.conn.execute("SELECT count(*) FROM source_versions").fetchone()[0]
            check("bootstrap_idempotent", before == after and
                  decision_dates == dict(db.conn.execute("SELECT id,verified_at FROM decisions")) and
                  seeded["reviewed_at"] == second["reviewed_at"] == REVIEWED_AT,
                  "Real reviewed starter references retain their original review date.")
            reviewed = search_memory(db, "Cython compilation")
            claims = [claim for result in reviewed["results"] for claim in result["decisions"]
                      if claim["verification"] == "fact_checked"]
            check("actual_reviewed_source_retrieved", any("two compilation stages" in c["text"] for c in claims),
                  "Previously inspected primary-source knowledge can be retrieved without new browsing.")
            packet = begin_task(db, "Cython compilation")
            check("task_start_uses_memory", packet["status"] == "context_found" and bool(packet["context"]),
                  "Task-start workflow retrieves evidence and applies its freshness policy.")
            expected = search_memory(db, "connector material", project_id="evaluation")
            backup = create_backup(db, folder / "evaluation-backup.sqlite")
            restored = restore_backup(backup["backup_path"], folder / "evaluation-restored.sqlite")
            with Database(restored["restored_path"]) as restored_db:
                actual = search_memory(restored_db, "connector material", project_id="evaluation")
                check("backup_restore_retrieval_identical", expected == actual,
                      "SQLite backup restores source IDs, evidence, and ranked retrieval unchanged.")
                restored_db.integrity_check()
    passed = sum(item["passed"] for item in checks)
    return {"status": "passed" if passed == len(checks) else "failed", "passed": passed,
            "total": len(checks), "checks": checks, "synthetic_data_in_production": False,
            "scope": "Small deterministic functional evaluation; not a benchmark of broad factual accuracy or semantic recall."}
