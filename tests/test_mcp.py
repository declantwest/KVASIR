import json
from pathlib import Path
import subprocess
import sys
import unittest

from ai_data_memory.database import Database
from ai_data_memory.service import save_memory


class MemoryServiceTests(unittest.TestCase):
    def test_defaults_idempotence_and_atomic_validation(self):
        with Database(":memory:") as db:
            args = {"text": "Use SQLite for durable memory.", "source_uri": "note:test", "title": "Architecture"}
            first = save_memory(db, **args)
            second = save_memory(db, **args)
            self.assertEqual(first["decision_id"], second["decision_id"])
            self.assertEqual(first["verification"], "unverified")
            with self.assertRaises(ValueError):
                save_memory(db, args["text"], passage_id=first["passage_id"], source_uri="note:misattributed")
            before = db.conn.execute("SELECT count(*) FROM source_versions").fetchone()[0]
            with self.assertRaises(ValueError):
                save_memory(db, "Unverified claim", source_uri="note:bad", verification="fact_checked")
            self.assertEqual(db.conn.execute("SELECT count(*) FROM source_versions").fetchone()[0], before)
            with self.assertRaises(ValueError):
                save_memory(db, "Replacement", source_uri="note:x", supersedes_id="missing")
            self.assertEqual(db.conn.execute("SELECT count(*) FROM source_versions").fetchone()[0], before)

    def test_actual_stdio_subprocess(self):
        proc = subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve().parents[1] / "run_memory.py"), "--db", ":memory:", "serve"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8")
        def send(method, params=None, id=1):
            value = {"jsonrpc": "2.0", "method": method}
            if id is not None:
                value["id"] = id
            if params is not None:
                value["params"] = params
            proc.stdin.write(json.dumps(value) + "\n")
            proc.stdin.flush()
            return json.loads(proc.stdout.readline()) if id is not None else None
        try:
            init = send("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}})
            self.assertEqual(init["result"]["protocolVersion"], "2025-11-25")
            send("notifications/initialized", id=None)
            send("unknown/notification", id=None)
            self.assertEqual({tool["name"] for tool in send("tools/list")["result"]["tools"]},
                             {"begin_task", "search_memory", "read_source", "get_memory_map", "save_memory",
                              "search_knowledge", "read_knowledge", "save_knowledge", "link_knowledge",
                              "maintain_knowledge", "review_knowledge", "resolve_evidence",
                              "save_concept", "search_concepts", "link_concepts", "assign_concept",
                              "review_concept_assignment", "list_concept_assignments", "queue_concept_candidates",
                              "configure_concept_policy", "search_related", "maintain_automatic_index",
                              "get_project_brief", "get_task_context", "list_working_memory", "maintain_working_memory",
                              "list_work_outcomes", "capture_work_outcome", "maintain_work_outcomes",
                              "ai_register_connection", "ai_list_connections", "ai_create_workflow", "ai_get_workflow",
                              "ai_list_workflows", "ai_transition_workflow", "ai_prepare_handoff", "ai_execute_workflow",
                              "agent_create_profile", "agent_update_profile", "agent_get_profile", "agent_list_profiles",
                              "agent_archive_profile", "agent_create_run", "agent_get_run", "agent_list_runs", "agent_save_checkpoint",
                              "agent_list_checkpoints", "agent_get_checkpoint", "agent_prepare_resume"})
            saved = send("tools/call", {"name": "save_memory", "arguments": {"text": "Copper wiring carries current.", "source_uri": "note:physics"}})["result"]["structuredContent"]
            result = send("tools/call", {"name": "search_memory", "arguments": {"query": "copper"}})["result"]["structuredContent"]
            self.assertEqual(result["status"], "found")
            context = send("tools/call", {"name": "begin_task", "arguments": {"query": "copper", "changing_topic": False}})["result"]["structuredContent"]
            self.assertEqual(context["status"], "context_found")
            self.assertTrue(context["context"])
            evidence = send("tools/call", {"name": "resolve_evidence", "arguments": {
                "query": "copper", "required_claims": ["Copper wiring carries current."]}})["result"]["structuredContent"]
            self.assertTrue(evidence['retrieval']['passage_fallback_searched'])
            self.assertTrue(evidence['assessment_required'])
            self.assertEqual(evidence['assessment_scope'], 'literal_checklist_only')
            self.assertEqual(evidence['evidence'][0]['passage_id'], saved['passage_id'])
            source = send("tools/call", {"name": "read_source", "arguments": {"id": saved["passage_id"]}})["result"]["structuredContent"]
            self.assertIn("Copper", source["original_message"]["text"])
            concept=send('tools/call',{'name':'save_concept','arguments':{
                'name':'electrical conductor','topic':'physics','sense':'conductivity',
                'definition':'Carries electric current.','aliases':['copper wiring']}})['result']['structuredContent']
            assignment=send('tools/call',{'name':'assign_concept','arguments':{
                'concept_id':concept['id'],'passage_id':saved['passage_id'],
                'quote':'Copper wiring carries current.'}})['result']['structuredContent']
            review=send('tools/call',{'name':'review_concept_assignment','arguments':{
                'assignment_id':assignment['id'],'status':'accepted','rationale':'Exact source checked.'}})['result']['structuredContent']
            self.assertEqual(review['status'],'accepted')
            matches=send('tools/call',{'name':'search_concepts','arguments':{'query':'copper wiring'}})['result']['structuredContent']
            self.assertEqual(matches['concepts'][0]['id'],concept['id'])
            record = send("tools/call", {"name": "save_knowledge", "arguments": {
                "text": "Copper wiring carries current.", "kind": "fact", "passage_id": saved["passage_id"],
                "aliases": ["electrical conductor"]}})["result"]["structuredContent"]
            found = send("tools/call", {"name": "search_knowledge", "arguments": {
                "query": "electrical conductor"}})["result"]["structuredContent"]
            self.assertEqual(found["results"][0]["id"], record["id"])
            progressive = send("tools/call", {"name": "begin_task", "arguments": {"query": "electrical conductor"}})["result"]["structuredContent"]
            self.assertEqual(progressive["context_level"], "knowledge_records")
            expanded = send("tools/call", {"name": "read_knowledge", "arguments": {
                "record_id": record["id"], "level": "passages"}})["result"]["structuredContent"]
            self.assertIn("Copper", expanded["content"])
            invalid = send("tools/call", {"name": "save_knowledge", "arguments": {
                "text": "Copper", "kind": "fact", "passage_id": saved["passage_id"], "aliases": [False]}})
            self.assertEqual(invalid["error"]["code"], -32602)
            self.assertEqual(send("tools/call", {"name": "search_memory", "arguments": {"query": "x", "limit": True}})["error"]["code"], -32602)
            proc.stdin.write("not-json\n")
            proc.stdin.flush()
            self.assertEqual(json.loads(proc.stdout.readline())["error"]["code"], -32700)
            proc.stdin.close()
            self.assertEqual(proc.wait(timeout=10), 0)
            self.assertEqual(proc.stderr.read(), "")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream and not stream.closed:
                    stream.close()


if __name__ == "__main__":
    unittest.main()
