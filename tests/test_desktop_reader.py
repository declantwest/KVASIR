import sqlite3
import unittest
from unittest.mock import Mock
from desktop_reader import ReaderMixin, conversation_passages

class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:'); self.db.row_factory=sqlite3.Row
        self.db.executescript('CREATE TABLE sources(id,chat_id); CREATE TABLE source_versions(id,source_id); CREATE TABLE passages(id,source_version_id,role,text,created_at,ordinal); INSERT INTO sources VALUES ("s","chat"); INSERT INTO source_versions VALUES ("old","s"),("new","s"); INSERT INTO passages VALUES ("a","old","user","before",NULL,0),("b","old","assistant","needle",NULL,1),("c","new","assistant","replacement",NULL,0);')
        self.result={'passage_id':'b','source_version_id':'old','chat_id':'chat','title':'Title','text':'needle','partial_source':True}
    def tearDown(self):self.db.close()
    def test_exact_revision_and_source_ownership(self):
        self.assertEqual([p['id'] for p in conversation_passages(self.db,self.result)],['a','b'])
        for changed in ({'chat_id':'another'},{'source_version_id':'new'},{'passage_id':'missing'}):
            with self.assertRaises(ValueError):conversation_passages(self.db,{**self.result,**changed})
    def app(self,query='needle'):
        app=ReaderMixin();app.info=Mock();app.query=Mock();app.query.get.return_value=query
        app.conversation_button=Mock();app.passage_button=Mock();app.status=Mock();app.detail_token=0
        app.write=Mock();return app
    def test_passage_provenance_partial_capture_and_highlight(self):
        app=self.app();app.show_passage(self.result)
        shown=''.join(text for text,tag in app.write.call_args.args[0])
        self.assertIn('Partial capture',shown);self.assertIn('Revision: old',shown);self.assertIn('Passage: b',shown)
        app.info.tag_add.assert_called();app.conversation_button.configure.assert_called_with(state='normal')
        app.show_passage({**self.result,'chat_id':None});app.conversation_button.configure.assert_called_with(state='disabled')
    def test_inactive_claims_are_labeled(self):
        app=self.app();app.show_passage({**self.result,'decisions':[{'text':'Old claim','origin':'explicit','verification':'fact_checked','active':False,'expired':True,'superseded_by':'new','source_current':False}]})
        shown=''.join(text for text,tag in app.write.call_args.args[0])
        for state in ('expired','superseded','historical source'):self.assertIn(state,shown)

    def test_semantic_only_match_still_scrolls_to_exact_passage(self):
        app=self.app('unrelated paraphrase');passages=conversation_passages(self.db,self.result)
        app.show_conversation(self.result,passages)
        app.info.mark_set.assert_called_once();app.info.see.assert_called_once_with('matched_passage')
        self.assertEqual(app.info.tag_add.call_args.args[0],'selected_passage')
        app.passage_button.configure.assert_called_with(state='normal')
        app.return_to_passage();self.assertEqual(app.detail_token,1)
        app.passage_button.configure.assert_called_with(state='disabled')

if __name__=='__main__':unittest.main()
