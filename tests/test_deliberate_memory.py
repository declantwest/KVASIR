from contextlib import closing
from pathlib import Path
import sqlite3,tempfile,threading,unittest
from ai_data_memory.models import ROOT,utc_now
from ai_data_memory.database import Database
from ai_data_memory.deliberate_memory import handle_memory_request
class DeliberateMemoryTests(unittest.TestCase):
    def setUp(self):
        cache=ROOT/'cache/tests';cache.mkdir(parents=True,exist_ok=True);self.temp=tempfile.TemporaryDirectory(prefix='deliberate-memory-',dir=cache);self.path=Path(self.temp.name)/'isolated.sqlite';self.scope=dict(project_id='fixture-a',category='All memories',date_from='',date_to='')
        with Database(self.path) as db:
            with db.transaction() as conn:
                for project in ('fixture-a','fixture-b'):conn.execute('INSERT INTO projects VALUES (?,?,?,?,?)',(project,project,'Isolated fixture',utc_now(),utc_now()))
    def tearDown(self):self.temp.cleanup()
    def command(self,text,identity,scope=None):return handle_memory_request(text,scope=scope or self.scope,database_path=self.path,request_id=identity)
    def rows(self):
        with closing(sqlite3.connect(self.path)) as conn:conn.row_factory=sqlite3.Row;return [dict(r) for r in conn.execute('SELECT * FROM decisions ORDER BY created_at,id')]
    def test_exact_user_source_reopen(self):
        result=self.command('Remember that my Aurora marker is copper.','one');self.assertTrue(result['memory_result']['readback_verified']);self.assertEqual(result['sources'][0]['role'],'user');self.assertTrue(result['sources'][0]['created_at']);self.assertEqual(result['sources'][0]['text'],'Remember that my Aurora marker is copper.')
        explicit=[r for r in self.rows() if r['origin']=='explicit'];self.assertEqual(len(explicit),1);self.assertEqual(explicit[0]['text'],'my Aurora marker is copper.');self.assertEqual(explicit[0]['verification'],'source_checked')
    def test_correction_preserves_history(self):
        old=self.command('Remember that my Aurora marker is copper.','old')['memory_result']['decision_id'];result=self.command('Actually change my Aurora marker from copper to teal and remember that.','new');self.assertEqual(result['memory_result']['supersedes_id'],old);rows={r['id']:r for r in self.rows()};self.assertEqual(rows[old]['text'],'my Aurora marker is copper.');self.assertEqual(rows[result['memory_result']['decision_id']]['supersedes_id'],old)
    def test_old_value_in_current_correction_not_match(self):
        self.command('Remember that my Aurora marker is copper.','old');self.command('Actually change my Aurora marker from copper to teal and remember that.','new');before=len(self.rows());result=self.command('Actually change my Aurora marker from copper to gold and remember that.','wrong-old');self.assertTrue(result['clarification']);self.assertEqual(len(self.rows()),before)
    def test_negations_not_positive_target(self):
        for index,claim in enumerate(('my Aurora marker is not copper.','my Aurora marker is teal; copper is bad.')):self.command('Remember that '+claim,'negative'+str(index))
        before=len(self.rows());result=self.command('Actually change my Aurora marker from copper to teal and remember that.','unsafe');self.assertTrue(result['clarification']);self.assertEqual(len(self.rows()),before)
    def test_assistant_guess_not_written(self):
        before=len(self.rows());result=handle_memory_request('Remember this.',history=[dict(role='assistant',content='You probably prefer purple.')],scope=self.scope,database_path=self.path);self.assertTrue(result['clarification']);self.assertEqual(len(self.rows()),before);self.assertIsNone(self.command('Suggest some marker colors.','brainstorm'));self.assertEqual(len(self.rows()),before)
    def test_cross_project_correction_rejected(self):
        self.command('Remember that my Aurora marker is copper.','a');before=len(self.rows());result=self.command('Actually change my Aurora marker from copper to teal and remember that.','b',dict(self.scope,project_id='fixture-b'));self.assertTrue(result['clarification']);self.assertEqual(len(self.rows()),before)
    def test_historical_no_write(self):
        before=len(self.rows());result=self.command('Remember that my Aurora marker is copper.','dated',dict(self.scope,date_to='2026-11-01'));self.assertTrue(result['clarification']);self.assertEqual(len(self.rows()),before)
    def test_retry_not_reactivate(self):
        self.command('Remember that my Aurora marker is copper.','old');self.command('Actually change my Aurora marker from copper to teal and remember that.','new');before=len(self.rows());result=self.command('Remember that my Aurora marker is copper.','old');self.assertTrue(result['memory_result']['already_saved']);self.assertFalse(result['sources'][0]['decisions'][0]['active']);self.assertEqual(len(self.rows()),before)
    def test_replacement_declaration_can_be_corrected(self):
        self.command('Remember that my Aurora casing is copper.','base')
        # An exact imported user replacement remains a declaration of its new value.
        from ai_data_memory.deliberate_memory import _declaration
        self.assertEqual(_declaration('Replace the Aurora casing material: use glass instead of ceramic.'),('the Aurora casing','glass'))
    def test_precancel_no_write(self):
        event=threading.Event();event.set();before=len(self.rows());result=handle_memory_request('Remember that my Aurora marker is copper.',scope=self.scope,database_path=self.path,cancel_event=event);self.assertTrue(result['cancelled']);self.assertEqual(len(self.rows()),before)
