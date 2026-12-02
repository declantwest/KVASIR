"""Explorer contract tests against an isolated, in-memory schema."""
import sqlite3
import unittest
import sys
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from run_explorer import graph, detail, connect, ROOT
from ai_data_memory.database import Database
from ai_data_memory.importer import import_payload
from ai_data_memory.knowledge import save_knowledge

class ExplorerTests(unittest.TestCase):
    def setUp(self):
        self.db=Database(':memory:')
        self.db.conn.execute("INSERT INTO projects VALUES ('p','Test project','','2026-11-03','2026-11-03')")
        for i in range(2):
            import_payload(self.db,{'external_id':str(i),'title':'SQLite evidence explorer '+str(i),
                'project_id':'p','messages':[{'role':'user','text':'Inspect SQLite evidence graph connections'}]},provider='test',source_uri='test:'+str(i))
    def tearDown(self): self.db.close()
    def test_graph_edges_resolve_and_similarity_has_explanation(self):
        result=graph(self.db.conn)
        ids={n['id'] for n in result['nodes']}
        self.assertEqual(len(ids),3)
        self.assertTrue(all(e['source'] in ids and e['target'] in ids for e in result['edges']))
        self.assertTrue(any(e['kind']=='similarity' and 'Shared terms:' in e['reason'] for e in result['edges']))
        self.assertEqual(result['revision'],graph(self.db.conn)['revision'])
    def test_chat_details_and_unknown_record(self):
        node=next(n for n in graph(self.db.conn)['nodes'] if n['type']=='chat')
        self.assertEqual(detail(self.db.conn,node['id'])['passages'][0]['text'],'Inspect SQLite evidence graph connections')
        self.assertIsNone(detail(self.db.conn,'chat:missing'))
        self.assertIsNone(detail(self.db.conn,'arbitrary:missing'))
    def test_new_capture_changes_graph_revision(self):
        before=graph(self.db.conn)['revision']
        import_payload(self.db,{'external_id':'new','title':'New capture','messages':[{'role':'user','text':'New memory'}]},provider='test',source_uri='test:new')
        self.assertNotEqual(before,graph(self.db.conn)['revision'])
    def test_unchanged_inputs_skip_similarity_but_same_row_edit_rebuilds(self):
        before=graph(self.db.conn)
        with patch('run_explorer.re.findall',side_effect=AssertionError('Similarity must be skipped')):
            self.assertEqual(before,graph(self.db.conn,before))
            self.db.conn.execute('CREATE TABLE unrelated_index_progress (progress INTEGER)')
            self.db.conn.execute('INSERT INTO unrelated_index_progress VALUES (1)')
            self.assertEqual(before,graph(self.db.conn,before))
        self.db.conn.execute("UPDATE chats SET title='Changed without timestamp update' WHERE id=(SELECT id FROM chats LIMIT 1)")
        after=graph(self.db.conn,before)
        self.assertNotEqual(before['input_revision'],after['input_revision'])
        self.assertNotEqual(before['revision'],after['revision'])

    def test_link_insert_and_removal_invalidate_cached_graph(self):
        passage=self.db.conn.execute('SELECT id FROM passages LIMIT 1').fetchone()[0]
        a=save_knowledge(self.db,'Inspect SQLite','fact',passage,authority='user_decision')['id']
        b=save_knowledge(self.db,'evidence graph connections','fact',passage,authority='user_decision')['id']
        before=graph(self.db.conn)
        self.db.conn.execute("INSERT INTO knowledge_links VALUES ('link',?,'related_to',?,NULL,'2026-11-04')",(a,b))
        linked=graph(self.db.conn,before)
        self.assertTrue(any(e['kind']=='recorded' for e in linked['edges']))
        self.db.conn.execute("DELETE FROM knowledge_links WHERE id='link'")
        removed=graph(self.db.conn,linked)
        self.assertEqual(before['revision'],removed['revision'])
    def test_old_source_notes_leave_graph_but_remain_readable(self):
        def capture(text):
            import_payload(self.db,{'external_id':'versioned','title':'Course chat',
                'project_id':'p','source_uri':'test:versioned','messages':[{'role':'assistant','text':text}]},
                provider='test',source_uri='test:versioned')
            passage=self.db.conn.execute('''SELECT p.id FROM passages p
                JOIN source_heads h ON h.source_version_id=p.source_version_id
                JOIN sources s ON s.id=h.source_id WHERE s.uri='test:versioned' ''').fetchone()
            return save_knowledge(self.db,'Lesson 23 topic','fact',passage['id'])['id']
        old=capture('Lesson 23 topic')
        cached=graph(self.db.conn)
        current=capture('Lesson 23 topic. More course context.')
        result=graph(self.db.conn,cached)
        ids={n['id'] for n in result['nodes']}
        self.assertNotIn('knowledge:'+old,ids)
        self.assertIn('knowledge:'+current,ids)
        self.assertIsNotNone(detail(self.db.conn,'knowledge:'+old))
        self.assertTrue(all(e['source'] in ids and e['target'] in ids for e in result['edges']))
    def test_live_connection_rejects_writes(self):
        with connect(ROOT/'data'/'memory.sqlite') as db:
            with self.assertRaises(sqlite3.OperationalError): db.execute('CREATE TABLE explorer_must_not_write(x)')
    def test_same_named_files_keep_distinct_paths_and_identities(self):
        for path in ['folder/a.py', 'folder/copy/a.py']:
            import_payload(self.db, {'external_id':path, 'title':'Source: a.py',
                'source_uri':'file:///C:/'+path, 'project_id':'p',
                'messages':[{'role':'user','text':'Source file'}]}, provider='file')
        nodes=[n for n in graph(self.db.conn)['nodes'] if n['title'].startswith('Source: a.py')]
        self.assertEqual(len(nodes),2)
        self.assertEqual(len({n['title'] for n in nodes}),2)
        self.assertTrue(all('C:/folder/' in n['title'] for n in nodes))

if __name__=='__main__': unittest.main()
