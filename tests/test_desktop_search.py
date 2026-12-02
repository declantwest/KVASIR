import unittest
from unittest.mock import patch
from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput
from ai_data_memory.search import search_memory
from ai_data_memory.knowledge import save_knowledge
from ai_data_memory.embedding_indexer import run_indexing
from ai_data_memory.embedding_store import activate_config
import desktop_search as ui

class Provider:
    config={'model_id':'desktop-filter-test','model_revision':'fixed','dimensions':3,'options':{}}
    def encode(self,texts):return [[1,0,0] for text in texts]

class DesktopSearchTests(unittest.TestCase):
    def setUp(self):self.db=Database(':memory:')
    def tearDown(self):self.db.close()
    def chat(self,name,text='copper formula',stamp='2026-11-05T12:00:00+00:00',project='alpha'):
        imported=import_chat(self.db,ChatInput(name,'Data '+name,[{'role':'user','text':text,'created_at':stamp}],project_id=project))
        return self.db.conn.execute('SELECT id FROM passages WHERE source_version_id=?',(imported['source_version_id'],)).fetchone()[0]
    def test_filters_precede_keyword_limit(self):
        for i in range(55):self.chat('old'+str(i),'copper copper copper','2026-11-04T12:00:00+00:00')
        wanted=self.chat('target');self.chat('other',project='beta')
        packet=search_memory(self.db,'copper',project_id='alpha',limit=1,mode='keyword',created_from='2026-11-05T05:00:00+00:00',created_before='2026-11-06T05:00:00+00:00')
        self.assertEqual([r['passage_id'] for r in packet['results']],[wanted])
    def test_local_day_utc_boundaries_and_unknown_dates(self):
        self.chat('before',stamp='2026-11-05T04:59:59+00:00')
        first=self.chat('first',stamp='2026-11-05T05:00:00+00:00')
        last=self.chat('last',stamp='2026-11-06T04:59:59+00:00')
        self.chat('after',stamp='2026-11-06T05:00:00+00:00');self.chat('unknown',stamp=None)
        result=search_memory(self.db,'copper',mode='keyword',created_from='2026-11-05T05:00:00+00:00',created_before='2026-11-06T05:00:00+00:00')
        self.assertEqual({r['passage_id'] for r in result['results']},{first,last})
    def test_saved_knowledge_excludes_superseded_records(self):
        first=self.chat('one');second=self.chat('two','copper changed formula')
        old=save_knowledge(self.db,'copper formula','fact',first,authority='user_decision')['id']
        save_knowledge(self.db,'copper changed formula','fact',second,authority='user_decision',supersedes_id=old)
        result=search_memory(self.db,'copper',category='Saved knowledge',mode='keyword')
        self.assertEqual([r['passage_id'] for r in result['results']],[second])
    def test_vector_and_hybrid_obey_filters(self):
        self.chat('old',stamp='2026-11-04T12:00:00+00:00');wanted=self.chat('new');self.chat('other',project='beta')
        provider=Provider();indexed=run_indexing(self.db,provider);activate_config(self.db,indexed['config_id'],'hybrid')
        for mode in ('vector','hybrid'):
            result=search_memory(self.db,'copper',project_id='alpha',mode=mode,provider=provider,limit=1,created_from='2026-11-05T05:00:00+00:00')
            self.assertEqual([r['passage_id'] for r in result['results']],[wanted])
    def test_validation(self):
        for start,end in [('2026-02-30',''),('11/05/2026',''),('2026-11-06','2026-11-05')]:
            with self.assertRaises(ValueError):ui.date_bounds(start,end)
        with self.assertRaises(ValueError):search_memory(self.db,'copper',category='invalid',mode='keyword')
    def test_literal_spans_and_excerpt(self):
        self.assertEqual(ui.highlight_spans('A copper formula; copperplate','the copper'),[(2,8)])
        self.assertEqual(ui.highlight_spans('İ copper','copper'),[(2,8)])
        text='lead '*100+'copper formula '+'tail '*100
        excerpt=ui.excerpt(text,'copper')
        self.assertIn('copper',excerpt);self.assertLessEqual(len(excerpt),240)
    def test_adapter_passes_filters_and_enriches_result(self):
        result={'results':[{'text':'copper formula','project_id':'alpha','created_at':'2026-11-05T12:00:00+00:00'}]}
        with patch.object(ui,'search_local',return_value=result) as search:
            packet=ui.search_desktop('copper','unused',project_id='alpha',category='Chats',date_from='2026-11-05',date_to='2026-11-05')
        args=search.call_args.kwargs
        self.assertEqual(args['category'],'Chats');self.assertEqual(args['project_id'],'alpha')
        self.assertTrue(args['created_from']);self.assertTrue(args['created_before'])
        self.assertEqual(packet['results'][0]['match_spans'],[(0,6)])
    def test_chat_scope_excludes_files(self):
        pid=self.chat('file')
        self.db.conn.execute("UPDATE sources SET kind='file' WHERE id=(SELECT v.source_id FROM source_versions v JOIN passages p ON p.source_version_id=v.id WHERE p.id=?)",(pid,))
        self.assertFalse(search_memory(self.db,'copper',category='Chats',mode='keyword')['results'])
    def test_saved_knowledge_excludes_stale_evidence_even_with_history(self):
        pid=self.chat('versioned')
        save_knowledge(self.db,'copper formula','fact',pid,authority='user_decision')
        self.chat('versioned','copper changed')
        self.assertFalse(search_memory(self.db,'copper',category='Saved knowledge',mode='keyword',include_history=True)['results'])

if __name__=='__main__':unittest.main()
