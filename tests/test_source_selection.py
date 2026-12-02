import unittest
from ai_data_memory.source_selection import select_original_statements

def item(id,text,role='user',date='2026-01-01'):
 return dict(passage_id=id,text=text,role=role,source_kind='chat',created_at=date)

class SelectionTests(unittest.TestCase):
 def test_correction_and_history_keep_originals(self):
  old=item('old','For project Birch, the notebook color is gold.')
  new=item('new','Correction for project Birch: notebook color is now red, replacing gold.',date='2026-02-01')
  echo=item('echo','Acknowledged: project Birch notebook color is red.','assistant')
  quote=item('quote','This was the response: project Birch notebook color is red.')
  guide=item('guide','1. Project Birch notebook color should be red.')
  for q in ['What is the current notebook color for project Birch?','What was the previous notebook color for project Birch, and what replaced it?']:
   self.assertEqual([i['passage_id'] for i in select_original_statements(q,[echo,quote,old,guide,new])],['new','old'])
 def test_no_original_does_not_invent_one(self):
  entries=[item('echo','Acknowledged: project Birch notebook color is red.','assistant')]
  self.assertEqual(select_original_statements('What notebook color for Birch?',entries),entries)
 def test_explanation_keeps_assistant_and_unrelated_user_cannot_displace(self):
  entries=[item('a','Explanation of notebook color for Birch.','assistant'),item('u','For project Oak, the shipping address is pending.')]
  self.assertEqual(select_original_statements('Why notebook color for Birch?',entries),entries)
  self.assertEqual(select_original_statements('What notebook color for Birch?',entries),entries)
