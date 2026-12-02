import copy,json,unittest
from unittest.mock import patch
from ai_data_memory.answering import AnswerEngine,_evidence,_prompt_evidence,_answer_messages
from tests.test_answering import Manager,source
class PromptPerformanceTests(unittest.TestCase):
    def test_opaque_ids_only(self):
        item=source();item.update(source_uri='codex-thread:opaque',title='Decision',historical=True,source_kind='chat',has_superseded_decisions=True)
        evidence=_evidence(item,'S1','marker');before=copy.deepcopy(evidence);packed=_prompt_evidence([evidence])[0]
        omitted={'passage_id','source_id','source_version_id','via_note_passage_id','source_uri'}
        self.assertEqual(packed,{k:v for k,v in before.items() if k not in omitted});self.assertEqual(evidence,before)
        for key in ('text','citation_id','created_at','role','authority','verification','partial_source','historical','recorded_claims','has_superseded_decisions'):self.assertEqual(packed[key],before[key])
    def test_meaningful_locations_kept(self):
        for uri in ('file:///C:/project/notes.md','https://example.com/paper','note:decision'):
            packed=_prompt_evidence([dict(source_uri=uri,text='example')])[0];self.assertEqual(packed['source_uri'],uri)
    def test_json_unicode_context(self):
        ev=[_evidence(source(text='Choose teal café.'),'S1','teal')];ctx=[dict(role='user',content='Earlier question')]
        messages=_answer_messages(ev,ctx,{'missing_terms':['other']},'What now?');text=messages[1]['content'];a=text.index('\n')+1;b=text.index('\nCONVERSATION_CONTEXT')
        self.assertEqual(json.loads(text[a:b]),_prompt_evidence(ev));self.assertIn('café',text);self.assertIn('Earlier question',text);self.assertIn('missing_terms',text)
    def test_timings_and_navigation(self):
        manager=Manager();engine=AnswerEngine(manager)
        with patch('desktop_search.search_desktop',return_value={'results':[source()]}):events=list(engine.stream('What marker was chosen?'))
        done=events[-1];self.assertEqual(done['sources'][0]['passage_id'],'p1');self.assertEqual(done['sources'][0]['source_version_id'],'v1')
        self.assertIn('timings',done);self.assertGreaterEqual(done['timings']['first_token_seconds'],done['timings']['retrieval_seconds']);self.assertEqual(engine.last_timings['source_count'],1)
    def test_empty_no_model(self):
        manager=Manager();engine=AnswerEngine(manager)
        with patch('desktop_search.search_desktop',return_value={'results':[]}):list(engine.stream('No support'))
        self.assertEqual(manager.calls,[]);self.assertEqual(engine.last_timings['source_count'],0);self.assertNotIn('generation_seconds',engine.last_timings)
if __name__=='__main__':unittest.main()
