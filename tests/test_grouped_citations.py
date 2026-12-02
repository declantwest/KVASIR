import json,sys,unittest,tkinter as tk
from pathlib import Path
from unittest.mock import Mock,patch
from types import SimpleNamespace
R=Path(__file__).resolve().parents[1];sys.path.insert(0,str(R))
from ai_data_memory.citations import citation_spans,citation_warnings
from desktop_ask import AskPanel
class Tests(unittest.TestCase):
 def test_formats(self):
  text='[S1] [ S1 , S2, S3 ] [S1,S1]'
  spans=list(citation_spans(text));self.assertEqual([x[0] for x in spans],['S1','S1','S2','S3','S1','S1'])
  for label,a,b in spans:self.assertEqual(text[a:b],label)
 def test_validation(self):
  sources=[dict(citation_id='S1'),dict(citation_id='S2')]
  self.assertEqual(citation_warnings('[S1, S2]',sources),[])
  w=citation_warnings('[S1, S99]',sources);self.assertEqual(len(w),1);self.assertIn('S99',w[0]);self.assertNotIn('no source',w[0])
  self.assertTrue(citation_warnings('[S1, banana]',sources));self.assertEqual(list(citation_spans('[S1, banana]')),[])
 def test_engine_group_validation(self):
  from ai_data_memory.answering import AnswerEngine
  from test_answering import Manager,source
  for text,invalid in [('[S1, S2]',False),('[S1, S99]',True)]:
   engine=AnswerEngine(Manager([text]))
   with patch('desktop_search.search_desktop',return_value={'results':[source('one'),source('two')]}):
    result=list(engine.stream('Which marker was chosen?',project_id='p'))[-1]
   warnings=result['warnings'];self.assertFalse(any('no source citations' in w for w in warnings))
   self.assertEqual(any('S99' in w for w in warnings),invalid)
 def test_actual_replay_live_and_restored(self):
  report=json.loads((R/'evaluations/correction-test-20261108/report.json').read_text());row=report['cases'][1];event=row['result'];answer=event['answer'];sources=event['sources']
  self.assertEqual(citation_warnings(answer,sources),[])
  w=tk.Tk();w.withdraw()
  class Host:
   def __init__(self):
    self.project=tk.StringVar(w,value='test');self.mode=tk.StringVar(w,value='All memories');self.date_from=tk.StringVar(w);self.date_to=tk.StringVar(w);self.detail_token=0;self.show_passage=Mock();self.status=tk.StringVar(w)
   def selected_project_id(self):return 'synthetic-lantern'
  h=Host();p=AskPanel(w,h);p.speech_controls.enabled.set(False)
  try:
   p._welcome=False;p.transcript.configure(state='normal');p.transcript.delete('1.0','end');p.transcript.configure(state='disabled');p.answer_start='1.0';p.question=row['question'];p.answer=''
   # Replay the actual done event without modifying its text, no archive side effects.
   del p._saved_turns
   p._handle(dict(event));self.assertNotIn('missing',p.model_status.get().lower())
   def verify():
    for source in sources:
     tag=p._citation_tag(source);ranges=p.transcript.tag_ranges(tag)
     self.assertTrue(ranges)
     self.assertEqual(p.transcript.get(ranges[0],ranges[1]),source['citation_id'])
     callback=p.transcript.tk.call(p.transcript._w,'tag','bind',tag,'<Button-1>');self.assertTrue(callback)
     # Invoke the registered Tcl callback directly (hidden windows cannot receive pointer events).
     import re
     callback_name=re.search(r'\[([^\s]+)',callback).group(1)
     p.transcript.tk.call(callback_name,*(['0']*19))
     self.assertEqual(h.show_passage.call_args.args[0]['source_version_id'],source['source_version_id'])
     self.assertEqual(h.show_passage.call_args.args[0]['passage_id'],source['passage_id'])
   verify()
   saved=dict(id='00000000-0000-0000-0000-000000000001',turns=[dict(question=row['question'],answer=answer,sources=sources)])
   with patch('ai_data_memory.conversations.latest',return_value=saved):p.resume_saved()
   verify();self.assertIn(answer,p.transcript.get('1.0','end'))
   # Mixed invalid group with non-BMP text and distinct individual link ranges.
   p.new_conversation();p._append('\U0001f680 [S1, S99] [S2]');end=p.transcript.index('end-1c')
   for source in sources:p._bind_source(p._citation_tag(source),source);p._link_inline(source,'1.0',end)
   for source in sources:
    ranges=p.transcript.tag_ranges(p._citation_tag(source));self.assertEqual(p.transcript.get(ranges[0],ranges[1]),source['citation_id'])
   self.assertIn('S99',p._show_citation_warnings('[S1, S99]',sources)[0])
  finally:p.close();w.destroy()
if __name__=='__main__':unittest.main()
