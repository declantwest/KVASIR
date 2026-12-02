import sqlite3,tempfile,threading,unittest
from contextlib import closing
from pathlib import Path
from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ROOT,ChatInput
from ai_data_memory.project_status import ProjectStatusService
class ProjectStatusTests(unittest.TestCase):
 def setUp(self):
  base=ROOT/'.build/project-status-tests';base.mkdir(parents=True,exist_ok=True);self.tmp=tempfile.TemporaryDirectory(dir=base);self.path=Path(self.tmp.name)/'memory.sqlite';self.db=Database(self.path)
  first=import_chat(self.db,ChatInput('one','Project history',[
   {'role':'user','text':'My end goal is an assistant that remembers project decisions.','created_at':'2026-01-01T12:00:00+00:00'},
   {'role':'assistant','text':'Implemented the local note writer.','created_at':'2026-01-02T12:00:00+00:00'},
   {'role':'assistant','text':'Voice input remains pending.','created_at':'2026-01-03T12:00:00+00:00'},
   {'role':'assistant','text':'I recommend adding a file search tool next.','created_at':'2026-01-04T12:00:00+00:00'}],project_id='alpha',metadata={'partial':True}));self.project=first['project_id']
  import_chat(self.db,ChatInput('other','Other',[{'role':'user','text':'My end goal is secret other-project data.','created_at':'2026-01-05T12:00:00+00:00'}],project_id='beta'));self.db.conn.commit();self.service=ProjectStatusService(self.path)
 def tearDown(self):self.db.close();self.tmp.cleanup()
 def test_sections_citations_original_roles_scope_and_no_writes(self):
  with closing(sqlite3.connect(self.path)) as c:before=c.execute('SELECT count(*) FROM passages').fetchone()[0]
  result=self.service.build(self.project);self.assertTrue(all(result['sections'][k] for k in ('completed','current_decisions','unresolved','proposed_next_steps')));self.assertNotIn('secret other-project',result['answer'])
  for source in result['sources']:
   self.assertEqual(source['project_id'],self.project);self.assertTrue(source['source_version_id']);self.assertTrue(source['partial_source']);self.assertIn('['+source['citation_id']+']',result['answer'])
  self.assertEqual(result['sections']['completed'][0]['authority'],'assistant_report');self.assertEqual(result['sections']['current_decisions'][0]['authority'],'user_statement');self.assertIn('not independently verified',result['answer'])
  with closing(sqlite3.connect(self.path)) as c:self.assertEqual(before,c.execute('SELECT count(*) FROM passages').fetchone()[0])
 def test_date_filters_are_inclusive_and_unknown_project_rejected(self):
  result=self.service.build(self.project,date_from='2026-01-02',date_to='2026-01-02');self.assertTrue(result['sections']['completed']);self.assertFalse(result['sections']['current_decisions']);self.assertEqual(len(result['sources']),1)
  for p in ('','unknown'):
   with self.assertRaises(ValueError):self.service.build(p)
 def test_cancel_and_empty_scope(self):
  e=threading.Event();e.set();r=self.service.build(self.project,cancel_event=e);self.assertTrue(r['cancelled']);self.assertFalse(r['sources']);r=self.service.build(self.project,date_from='2099-01-01');self.assertFalse(r['sources']);self.assertIn('No recorded passages',r['warnings'][-1])
 def test_requests_unfinished_work_and_questions_not_promoted(self):
  import_chat(self.db,ChatInput('request','Instructions',[
   {'role':'user','text':'Please build a project task manager.','created_at':'2026-01-06T12:00:00+00:00'},
   {'role':'assistant','text':'The voice integration is not implemented.','created_at':'2026-01-06T12:01:00+00:00'},
   {'role':'user','text':'What is the current project goal?','created_at':'2026-01-06T12:02:00+00:00'}],project_id='alpha'));self.db.conn.commit();r=self.service.build(self.project)
  self.assertFalse(any('not implemented' in e['text'] for e in r['sections']['completed']));self.assertFalse(any('Please build' in e['text'] for e in r['sections']['current_decisions']));self.assertTrue(any('Please build' in e['text'] for e in r['sections']['proposed_next_steps']));self.assertFalse(any('What is' in e['text'] for v in r['sections'].values() for e in v))
 def test_source_heads_exclude_previous_revision(self):
  import_chat(self.db,ChatInput('one','Project history',[{'role':'assistant','text':'Completed the replacement implementation.','created_at':'2026-02-01T12:00:00+00:00'}],project_id='alpha'));self.db.conn.commit();r=self.service.build(self.project);self.assertNotIn('local note writer',r['answer']);self.assertIn('replacement implementation',r['answer'])
 def test_type_filter_and_invalid_filter(self):
  self.assertFalse(self.service.build(self.project,category='Saved knowledge')['sources']);r=self.service.build(self.project,category='Chats');self.assertTrue(r['sources']);self.assertTrue(all(s['source_kind']=='chat' for s in r['sources']))
  with self.assertRaises(ValueError):self.service.build(self.project,category='bad')

class ClassificationTests(unittest.TestCase):
 def test_test_data_and_request_are_not_current_decisions(self):
  from ai_data_memory.project_status import classify
  self.assertIsNone(classify('For test Cedar, the selected color is amber.',dict(role='user',text='Labeled memory test. Test data, not a real project requirement.')))
  self.assertEqual(classify('Build a status command with unresolved issues.',dict(role='user',text='Build a status command with unresolved issues.')),'proposed_next_steps')
  self.assertEqual(classify('what do you recommend and remember the end goal is a JARVIS assistant',dict(role='user',text='what do you recommend and remember the end goal is a JARVIS assistant')),'current_decisions')

class CompletionClassificationTests(unittest.TestCase):
 def test_fixed_error_is_not_unresolved_and_imperatives_are_proposals(self):
  from ai_data_memory.project_status import classify
  self.assertEqual(classify('I fixed the project-selection error; 58 checks passed.',dict(role='assistant')),'completed')
  self.assertEqual(classify('Build a status command with unresolved issues.',dict(role='assistant')),'proposed_next_steps')
  self.assertEqual(classify('Implemented notes; voice remains pending.',dict(role='assistant')),'unresolved')

class SavedStatusVerificationTests(ProjectStatusTests):
 def test_tampered_missing_and_stale_sources_fail(self):
  import copy
  report=self.service.build(self.project);self.assertTrue(self.service.verify(report)['passed'])
  changed=copy.deepcopy(report);changed['sources'][0]['text']='Invented completion';self.assertFalse(self.service.verify(changed)['passed'])
  changed=copy.deepcopy(report);changed['sections']['completed'][0]['text']='Invented completion';self.assertFalse(self.service.verify(changed)['passed'])
  changed=copy.deepcopy(report);changed['sources'][0]['passage_id']='missing';self.assertFalse(self.service.verify(changed)['passed'])
  import_chat(self.db,ChatInput('one','Project history',[{'role':'assistant','text':'Completed a later revision.'}],project_id='alpha'));self.db.conn.commit();self.assertFalse(self.service.verify(report)['passed'])
 def test_generated_suggestion_prompt_excluded(self):
  import_chat(self.db,ChatInput('suggestions','Generate 0 to 3 hyperpersonalized suggestions',[{'role':'user','text':'Recent tasks have unresolved blockers. Build new suggestions.'}],project_id='alpha'));self.db.conn.commit()
  self.assertNotIn('Recent tasks',self.service.build(self.project)['answer'])
 def test_imperative_with_completion_word_is_proposal(self):
  from ai_data_memory.project_status import classify
  self.assertEqual(classify('Reduce speech delays and speak completed sentences.',{'role':'assistant'}),'proposed_next_steps')
