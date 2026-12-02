import copy,unittest
from unittest.mock import patch
from ai_data_memory.decision_resolution import resolve_decisions,expand_selection_context,is_referential_selection
def item(identity,text,day='2026-01-01',role='user',project='p',version='v'):
    return dict(passage_id=identity,source_id='s',source_version_id=version,project_id=project,source_kind='chat',role=role,text=text,created_at=day+'T12:00:00Z',current=True,decisions=[])
class DecisionResolutionTests(unittest.TestCase):
    def test_correction_over_assistant_echo(self):
        old=item('old','Use copper as Aurora marker');new=item('new','Actually change Aurora marker from copper to teal','2026-02-01');echo=item('echo','Use copper as Aurora marker','2026-03-01','assistant')
        rows,report=resolve_decisions('What marker do I use?',[echo,old,new]);states={i['passage_id']:i['decision_resolution']['status'] for i in rows}
        self.assertEqual(states['old'],'superseded_by_explicit_correction');self.assertEqual(states['new'],'direct_user_candidate');self.assertEqual(states['echo'],'assistant_or_external_statement');self.assertEqual(report['links'][0]['evidence_quote'],'change Aurora marker from copper to teal');self.assertFalse(report['conflicts'])
    def test_history_keeps_original(self):
        rows,report=resolve_decisions('What was the marker before?',[item('old','Use copper as Aurora marker'),item('new','Change Aurora marker from copper to teal','2026-02-01')]);self.assertEqual(report['mode'],'history');self.assertEqual([r['passage_id'] for r in rows],['old','new'])
    def test_conflict_not_newest_wins(self):
        rows,report=resolve_decisions('What marker do I use?',[item('a','Use copper as Aurora marker'),item('b','Use teal as Aurora marker','2026-02-01')]);self.assertEqual(len(report['conflicts']),1);self.assertTrue(all(r['decision_resolution']['status']=='unresolved_conflict' for r in rows))
    def test_recorded_chain(self):
        old=item('a','My marker is copper');new=item('b','My marker is teal','2026-02-01')
        old['decisions']=[dict(id='d1',origin='explicit',active=False,superseded_by='d2')];new['decisions']=[dict(id='d2',origin='explicit',active=True,supersedes_id='d1')]
        rows,report=resolve_decisions('Current marker?',[old,new]);self.assertEqual(rows[0]['decision_resolution']['status'],'recorded_historical');self.assertEqual(rows[1]['decision_resolution']['status'],'recorded_current_candidate');self.assertEqual(report['links'][0]['basis'],'recorded_explicit_supersedes')
    def test_inferred_not_upgraded(self):
        entry=item('a','A possible marker proposal');entry['decisions']=[dict(id='auto',origin='inferred',active=True)];rows,_=resolve_decisions('Current marker?',[entry]);self.assertEqual(rows[0]['decision_resolution']['status'],'unstructured_user_statement');self.assertEqual(entry['decisions'][0]['origin'],'inferred')
    def test_assistant_cannot_override(self):
        user=item('a','Use copper as Aurora marker');assistant=item('b','Change Aurora marker from copper to teal','2026-02-01','assistant');assistant['decisions']=[dict(id='fake',origin='explicit',active=True)]
        rows,report=resolve_decisions('Current marker?',[user,assistant]);self.assertFalse(report['links']);self.assertEqual(rows[1]['decision_resolution']['status'],'assistant_or_external_statement')
    def test_cross_project_no_link(self):
        _,report=resolve_decisions('Current marker?',[item('a','Use copper as Aurora marker'),item('b','Change Aurora marker from copper to teal','2026-02-01',project='other')]);self.assertFalse(report['links'])
    def test_scope_date(self):
        rows,_=resolve_decisions('Earlier marker?',[item('a','Use copper as Aurora marker'),item('b','Change Aurora marker from copper to teal','2026-02-01'),item('c','Use silver as Aurora marker',project='other')],project_id='p',date_to='2026-01-31');self.assertEqual([r['passage_id'] for r in rows],['a'])
    def test_pronoun_correction_unresolved(self):
        _,report=resolve_decisions('Current marker?',[item('a','Use copper as Aurora marker'),item('b','Actually change that from copper to teal','2026-02-01')]);self.assertFalse(report['links'])
    def test_future_declaration_not_superseded(self):
        _,report=resolve_decisions('Current marker?',[item('a','Use copper as Aurora marker','2026-03-01'),item('b','Change Aurora marker from copper to teal','2026-02-01')]);self.assertFalse(report['links'])
    def test_now_replacing(self):
        rows,report=resolve_decisions('Current notebook?',[item('a','For project Birch, the notebook color is gold.'),item('b','Correction for project Birch: notebook color is now red, replacing gold.','2026-02-01')]);self.assertEqual(len(report['links']),1);self.assertEqual(rows[0]['decision_resolution']['status'],'superseded_by_explicit_correction')
    def test_input_immutable(self):
        source=item('a','Use copper as Aurora marker');before=copy.deepcopy(source);resolve_decisions('Current marker?',[source]);self.assertEqual(source,before)
class SelectionContextTests(unittest.TestCase):
    def setUp(self):
        self.anchor=item('anchor','okay lets use that voice now can we give it a personality?','2026-02-03');self.request=item('request','Make that version lighter.','2026-02-01');self.sample=item('sample','Here is the lighter version.','2026-02-02','assistant')
    def expand(self,contexts,**scope):
        with patch('ai_data_memory.decision_resolution._context_sources',return_value=contexts) as reader:rows=expand_selection_context([self.anchor],'unused.sqlite',**scope)
        return rows,reader
    def test_roles_context_flags(self):
        rows,_=self.expand([self.request,self.sample]);self.assertEqual([r['role'] for r in rows],['user','user','assistant']);self.assertEqual(rows[0]['selection_context_passage_ids'],['request','sample']);self.assertFalse(rows[0]['selection_context_missing']);self.assertTrue(rows[2]['context_only']);self.assertEqual(rows[2]['selection_context_for'],['anchor']);resolved,_=resolve_decisions('What version?',[rows[2]]);self.assertEqual(resolved[0]['decision_resolution']['status'],'context_only')
    def test_missing_context(self):
        rows,_=self.expand([]);self.assertTrue(rows[0]['selection_context_missing']);self.assertTrue(rows[0]['selection_requires_context'])
    def test_wrong_revision_project_rejected(self):
        rows,_=self.expand([dict(self.sample,source_version_id='other'),dict(self.sample,project_id='other')]);self.assertEqual(len(rows),1);self.assertTrue(rows[0]['selection_context_missing'])
    def test_context_date_scope(self):
        rows,_=self.expand([self.request,self.sample],date_from='2026-02-03');self.assertEqual(len(rows),1)
    def test_modal_negated_quoted_not_commitment(self):
        for text in ('I might use that version','Do not use that version','For example, use that version','Can you use that version?'):self.assertFalse(is_referential_selection(dict(self.anchor,text=text)))
    def test_zero_context_budget(self):
        rows,reader=self.expand([self.sample],max_context=0);reader.assert_not_called();self.assertTrue(rows[0]['selection_context_missing'])
    def test_sources_immutable(self):
        before=copy.deepcopy(self.anchor);self.expand([self.sample]);self.assertEqual(self.anchor,before);self.assertNotIn('context_only',self.sample)
