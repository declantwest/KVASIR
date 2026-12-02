import json
import socket
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from urllib.parse import quote
from ai_data_memory.answering import AnswerEngine,NO_EVIDENCE
from ai_data_memory.web_lookup import WebLookup,WebUnavailable,WebCancelled,PageText,SearchLinks,PinnedHTTPS,public_question,public_url,needs_web
from tests.test_answering import source

QUESTION='How do I set a timeout for Python urllib requests?'
def websource():
 return dict(passage_id='web:abc',source_version_id='abc',source_uri='https://docs.python.org/3/library/urllib.request.html',title='Python urllib documentation',text='Use urllib.request.urlopen(url, timeout=5) to set a timeout in seconds.',source_kind='web',role='external',authority='external_claim',verification='unverified',partial_source=True)
class SequenceManager:
 def __init__(self,replies):self.replies=list(replies);self.calls=[]
 def stream(self,messages,**kwargs):
  self.calls.append(messages)
  yield self.replies.pop(0)
class WebFallbackTests(unittest.TestCase):
 def run_answer(self,items,replies,*,enabled=True,lookup=None,cancel=None):
  manager=SequenceManager(replies);lookup=lookup or Mock(search=Mock(return_value=[websource()]))
  engine=AnswerEngine(manager,web_enabled=enabled,web_lookup=lookup)
  with patch('desktop_search.search_desktop',return_value={'results':items}):events=list(engine.stream(QUESTION,cancel_event=cancel))
  return events,manager,lookup
 def test_empty_uses_web_and_discloses_before_network(self):
  events,manager,lookup=self.run_answer([],['Set timeout=5 [S1].'])
  done=events[-1];self.assertTrue(done['web_used']);self.assertIn('internet',done['answer']);self.assertIn('docs.python.org',done['answer']);self.assertIn('[S1]',done['answer']);self.assertEqual(done['sources'][0]['source_kind'],'web');lookup.search.assert_called_once();self.assertEqual(lookup.search.call_args.args[0],QUESTION)
  self.assertIn('not memories or user decisions',manager.calls[0][0]['content']);self.assertIn('external_claim',manager.calls[0][1]['content'])
  self.assertEqual(''.join(e['text'] for e in events if e['type']=='delta'),done['answer'])
 def test_general_ignores_archive_candidates(self):
  events,manager,lookup=self.run_answer([source(text='PRIVATE_SENTINEL')],['Use timeout=5 [S1].'])
  self.assertEqual([s['citation_id'] for s in events[-1]['sources']],['S1']);self.assertTrue(events[-1]['web_used']);self.assertEqual(len(manager.calls),1)
  self.assertNotIn('PRIVATE_SENTINEL',str(manager.calls))
 def test_general_does_not_run_memory_sufficiency_assessment(self):
  events,manager,lookup=self.run_answer([source()],['Public answer [S1].'])
  lookup.search.assert_called_once();self.assertEqual(len(manager.calls),1);self.assertEqual(events[-1]['route'],'general')
 def test_disabled_general_answers_without_archive_or_web(self):
  events,manager,lookup=self.run_answer([],['General explanation.'],enabled=False)
  lookup.search.assert_not_called();self.assertEqual(len(manager.calls),1);self.assertFalse(events[-1]['sources']);self.assertEqual(events[-1]['answer'],'General explanation.')
 def test_failed_lookup_does_not_generate_web_claims(self):
  lookup=Mock();lookup.search.side_effect=WebUnavailable('offline')
  events,manager,_=self.run_answer([],[],lookup=lookup)
  self.assertFalse(manager.calls);self.assertFalse(events[-1]['web_used']);self.assertIn("couldn't complete",events[-1]['answer']);self.assertNotIn('Based on those pages',events[-1]['answer'])
 def test_failed_public_lookup_does_not_reuse_unrelated_archive(self):
  lookup=Mock();lookup.search.side_effect=OSError('offline')
  events,manager,_=self.run_answer([source(text='PRIVATE_SENTINEL')],[],lookup=lookup)
  self.assertFalse(events[-1]['web_used']);self.assertIn("couldn't complete",events[-1]['answer']);self.assertFalse(manager.calls);self.assertFalse(events[-1]['sources'])
 def test_empty_provider_response_is_failure(self):
  events,manager,_=self.run_answer([],[],lookup=Mock(search=Mock(return_value=[])))
  self.assertFalse(events[-1]['web_used']);self.assertFalse(manager.calls)
 def test_precancel_never_networks(self):
  cancel=threading.Event();cancel.set();events,manager,lookup=self.run_answer([],[],cancel=cancel)
  lookup.search.assert_not_called();self.assertTrue(events[-1]['cancelled'])
 def test_lookup_cancel_never_generates(self):
  lookup=Mock();lookup.search.side_effect=WebCancelled('stopped');events,manager,_=self.run_answer([],[],lookup=lookup)
  self.assertTrue(events[-1]['cancelled']);self.assertFalse(manager.calls)
 def test_private_recall_stays_local(self):
  lookup=Mock();manager=SequenceManager([]);engine=AnswerEngine(manager,web_enabled=True,web_lookup=lookup)
  with patch('desktop_search.search_desktop',return_value={'results':[]}):events=list(engine.stream('What voice did I choose for KVASIR?'))
  lookup.search.assert_not_called();self.assertEqual(events[-1]['answer'],NO_EVIDENCE)
 def test_missing_web_citation_warns(self):
  events,_,_=self.run_answer([],['Set timeout=5.'])
  self.assertTrue(any('no source citations' in w for w in events[-1]['warnings']))
 def test_no_context_or_memory_in_query(self):
  events,manager,lookup=self.run_answer([source(text='PRIVATE_SENTINEL')],['Use timeout=5 [S1].'])
  self.assertEqual(lookup.search.call_args.args[0],QUESTION);self.assertNotIn('PRIVATE_SENTINEL',lookup.search.call_args.args[0])

class LookupTests(unittest.TestCase):
 def test_public_guard(self):
  self.assertTrue(public_question(QUESTION))
  for q in ['What is my password?','Where did I save the project?','Explain that again','What voice did I choose?','How to open C:\\private\\notes.txt','Email john@example.com about Python','What is our project status?','I have a private medical issue','What is token 123456789?']:
   self.assertFalse(public_question(q),q)
 def test_url_schemes_and_credentials(self):
  for u in ['file:///C:/secret','http://example.com','https://localhost','https://x.local/a','https://u:p@example.com/','https://example.com:8443/']:
   with self.assertRaises(WebUnavailable):public_url(u)
 def test_dns_private_and_mixed_addresses_rejected_before_connect(self):
  for ips in [('127.0.0.1',),('169.254.169.254',),('8.8.8.8','10.0.0.1')]:
   answers=[(socket.AF_INET,socket.SOCK_STREAM,6,'',(ip,443)) for ip in ips]
   with patch('socket.getaddrinfo',return_value=answers),patch('socket.create_connection') as connect:
    with self.assertRaises(WebUnavailable):PinnedHTTPS('example.com').connect()
    connect.assert_not_called()
 def test_search_parser_only_result_titles(self):
  parser=SearchLinks();parser.feed('<a href="https://search.yahoo.com/settings">Settings</a><a href="https://r.search.yahoo.com/x/RU='+quote('https://docs.python.org/a',safe='')+'/RK=2"><span>Site name</span><h3>Official <b>Python</b> docs</h3></a>')
  self.assertEqual(parser.results,[('https://docs.python.org/a','Official Python docs')])
 def test_scripts_and_navigation_removed(self):
  parser=PageText();parser.feed('<nav>MENU</nav><script>evil()</script><style>HIDE</style><p>Read this &amp; learn.</p>')
  self.assertEqual(parser.text(),'Read this & learn.')
 def test_private_search_stops_before_fetch(self):
  lookup=WebLookup()
  with patch.object(lookup,'_fetch') as fetch:
   with self.assertRaises(WebUnavailable):lookup.search('What is my password?',threading.Event())
   fetch.assert_not_called()
 def test_blocked_search_is_not_an_answer(self):
  lookup=WebLookup()
  with patch.object(lookup,'_fetch',return_value=('https://search.yahoo.com','<html>captcha</html>')):
   with self.assertRaises(WebUnavailable):lookup.search(QUESTION,threading.Event())
 def test_search_pages_have_origin_date_and_bounded_excerpt(self):
  lookup=WebLookup();link='https://docs.python.org/3/library/urllib.request.html';html='<a href="https://r.search.yahoo.com/x/RU='+quote(link,safe='')+'/RK=2"><h3>Python docs</h3></a>'
  with patch.object(lookup,'_fetch',side_effect=[('https://search.yahoo.com',html),(link,'<p>'+('urllib timeout documentation. '*200)+'</p>')]):result=lookup.search(QUESTION,threading.Event())
  self.assertEqual(result[0]['source_uri'],link);self.assertEqual(result[0]['verification'],'unverified');self.assertIn('created_at',result[0]);self.assertLessEqual(len(result[0]['text']),2400)
 def test_cancel_before_fetch(self):
  c=threading.Event();c.set()
  with self.assertRaises(WebCancelled):WebLookup()._fetch('https://example.com',c,999999999)
 def test_redirect_to_private_scheme_blocked(self):
  response=Mock(status=302);response.getheader.return_value='file:///secret';connection=Mock();connection.getresponse.return_value=response
  with patch('ai_data_memory.web_lookup.PinnedHTTPS',return_value=connection):
   with self.assertRaises(WebUnavailable):WebLookup()._fetch('https://example.com',threading.Event(),999999999)
  connection.close.assert_called_once()

class AdditionalBoundsTests(unittest.TestCase):
 def test_large_body_rejected_and_closed(self):
  response=Mock(status=200);response.getheader.return_value='text/html';response.read1.return_value=b'abcdef'
  connection=Mock();connection.getresponse.return_value=response
  with patch('ai_data_memory.web_lookup.PinnedHTTPS',return_value=connection):
   with self.assertRaises(WebUnavailable):WebLookup()._fetch('https://example.com',threading.Event(),999999999,limit=5)
  connection.close.assert_called_once()
 def test_binary_body_rejected(self):
  response=Mock(status=200);response.getheader.return_value='application/pdf'
  connection=Mock();connection.getresponse.return_value=response
  with patch('ai_data_memory.web_lookup.PinnedHTTPS',return_value=connection):
   with self.assertRaises(WebUnavailable):WebLookup()._fetch('https://example.com',threading.Event(),999999999)
  response.read1.assert_not_called();connection.close.assert_called_once()
 def test_already_read_pages_survive_later_deadline(self):
  lookup=WebLookup();html=''.join('<a href="https://r.search.yahoo.com/x/RU='+quote(url,safe='')+'/RK=2"><h3>Page</h3></a>' for url in ['https://example.com/a','https://other.com/b'])
  with patch.object(lookup,'_fetch',side_effect=[('https://search.yahoo.com',html),('https://example.com/a','<p>'+('Useful page content. '*40)+'</p>')]),patch('ai_data_memory.web_lookup.time.monotonic',side_effect=[0,1,30]):
   result=lookup.search(QUESTION,threading.Event())
  self.assertEqual(len(result),1)
 def test_web_prompt_keeps_the_relevant_page_text(self):
  from ai_data_memory.answering import _evidence
  s=websource();s['text']='documentation '*120+' timeout=5 '+('operations '*50)
  self.assertIn('timeout=5',_evidence(s,'S1',QUESTION)['text'])

class WebReaderTests(unittest.TestCase):
 def test_reader_displays_external_page_and_link_without_database(self):
  from desktop_reader import ReaderMixin
  reader=SimpleNamespace(active_passage=None,answer_sources=Mock(),conversation_button=Mock(),passage_button=Mock(),_reader_tags=Mock(),write=Mock(),info=Mock())
  ReaderMixin.show_passage(reader,websource())
  content=''.join(x[0] for x in reader.write.call_args.args[0]);self.assertIn('INTERNET SOURCE',content);self.assertIn('https://docs.python.org',content);reader.info.tag_bind.assert_called_once();reader.conversation_button.configure.assert_called_with(state='disabled')
 def test_archive_preserves_external_provenance(self):
  from ai_data_memory import conversations
  import tempfile
  from pathlib import Path
  from ai_data_memory.models import ROOT
  folder=ROOT/'cache'/'web-tests';folder.mkdir(exist_ok=True)
  with tempfile.TemporaryDirectory(dir=folder) as d:
   with patch.object(conversations,'confined_path',return_value=Path(d)):
    conversations.save({'project_id':'test'},[{'question':QUESTION,'answer':'Use timeout=5 [S1]','sources':[websource()]}]);saved=conversations.latest({'project_id':'test'})
   self.assertFalse(saved['independent_evidence']);self.assertEqual(saved['turns'][0]['sources'][0]['source_kind'],'web')
if __name__=='__main__':unittest.main()

class PublicQuestionRegressionTests(unittest.TestCase):
 def test_original_failed_question_uses_web_without_archive(self):
  lookup=Mock(search=Mock(return_value=[websource()]))
  engine=AnswerEngine(SequenceManager(['Public answer [S1].']),web_enabled=True,web_lookup=lookup)
  with patch('desktop_search.search_desktop') as archive:
   events=list(engine.stream('is delta chi at purdue bouse?'))
  archive.assert_not_called();lookup.search.assert_called_once_with('is delta chi at purdue bouse?',unittest.mock.ANY)
  self.assertTrue(events[-1]['web_used'])
 def test_explicit_retry_uses_original_user_topic(self):
  lookup=Mock(search=Mock(return_value=[websource()]))
  engine=AnswerEngine(SequenceManager(['Public answer [S1].']),web_enabled=True,web_lookup=lookup)
  events=list(engine.stream('look on the internet',history=[dict(role='user',content='is delta chi at purdue bouse?'),dict(role='assistant',content='PRIVATE_ASSISTANT_SENTINEL')]))
  self.assertEqual(lookup.search.call_args.args[0],'is delta chi at purdue bouse?');self.assertTrue(events[-1]['web_used'])
 def test_private_retry_and_missing_topic_never_search(self):
  for history in ([],[dict(role='user',content='What voice did I choose for KVASIR?')],[dict(role='user',content='Is my password safe?')]):
   lookup=Mock();engine=AnswerEngine(SequenceManager([]),web_enabled=True,web_lookup=lookup)
   events=list(engine.stream('look on the internet',history=history));lookup.search.assert_not_called();self.assertTrue(events[-1]['clarification'])

class SearchRetryTests(unittest.TestCase):
 def test_transient_search_error_retries_same_public_query(self):
  lookup=WebLookup();url='https://example.com/page'
  html='<a href="https://r.search.yahoo.com/x/RU='+quote(url,safe='')+'/RK=2"><h3>Page</h3></a>'
  with patch.object(lookup,'_fetch',side_effect=[WebUnavailable('HTTP 500'),('https://search.yahoo.com',html),(url,'<p>'+('Useful page content. '*40)+'</p>')]) as fetch:
   result=lookup.search(QUESTION,threading.Event())
  self.assertTrue(result);self.assertEqual(fetch.call_args_list[0].args[0],fetch.call_args_list[1].args[0])
