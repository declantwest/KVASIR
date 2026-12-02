import unittest
from ai_data_memory.conversation_routes import route_question,route_system_prompt
from ai_data_memory.answering import SYSTEM_PROMPT
class ConversationRouteTests(unittest.TestCase):
    def test_greetings(self):
        for q in ('Hey, how is it going?', 'Hello', 'Thanks!', 'Hi KVASIR', 'Thanks, that helps.', 'Got it.'):
            d=route_question(q);self.assertEqual(d['route'],'general');self.assertFalse(d['requires_memory'])
    def test_general(self):
        for q in ('Explain Green\u2019s theorem.','What is an eigenvalue?','How does binary search work?','Calculate 2+2.'):self.assertEqual(route_question(q)['route'],'general')
    def test_personal(self):
        for q in ('What voice did I choose for KVASIR?','What is my confirmed launch date?','Which voice do I use?','What personality did I request?','Explain what I chose.'):self.assertEqual(route_question(q)['route'],'memory')
    def test_personal_design_recall_overrides_general_question(self):
        result = route_question('What is the glazing we came up with before?')
        self.assertEqual(result['route'], 'memory')
    def test_hybrid(self):
        d=route_question('Explain it using what we covered in Vector Calculus.',[dict(role='user',content='Explain Green theorem.')],project_id='calc');self.assertEqual(d['route'],'hybrid');self.assertTrue(d['requires_memory']);self.assertIn('Green theorem',d['query'])
    def test_general_followup(self):
        d=route_question('Explain that more simply.',[dict(role='user',content='Explain recursion.'),dict(role='assistant',content='You always use copper.')]);self.assertEqual(d['route'],'general');self.assertIn('recursion',d['query']);self.assertNotIn('copper',d['query'])
    def test_natural_followups_after_social_turn(self):
        history = [dict(role='user', content='Explain recursion.'),
                   dict(role='user', content='Thanks, that helps.')]
        for question in ('Can you explain why?', 'In plain English', 'The second one'):
            with self.subTest(question=question):
                self.assertEqual(route_question(question, history)['route'], 'general')
                self.assertIn('Explain recursion.', route_question(question, history)['query'])
                self.assertTrue(route_question(question)['clarification'])
    def test_personal_followup(self):
        d=route_question('What did it replace?',[dict(role='user',content='What marker is current for Aurora?'),dict(role='assistant',content='Teal; perhaps you like purple.')]);self.assertEqual(d['route'],'memory');self.assertNotIn('purple',d['query'])
    def test_cross_project_clarifies(self):
        d=route_question('Explain that.',[dict(role='user',content='Explain secret project.',project_id='a')],project_id='b');self.assertTrue(d['clarification']);self.assertNotIn('secret',d['query']);self.assertFalse(d['requires_memory'])
    def test_missing_referent(self):self.assertTrue(route_question('Explain that.')['clarification'])
    def test_brainstorm_not_decision(self):self.assertEqual(route_question('Suggest colors for my new project.')['route'],'general')
    def test_memory_operations(self):
        for q in ('Remember this.','Actually, change that to blue.','Change my preference and remember it.'):self.assertEqual(route_question(q)['route'],'memory')
    def test_new_personal_overrides_general(self):self.assertEqual(route_question('What was that voice I chose?',[dict(role='user',content='Explain recursion.')],prior_route='general')['route'],'memory')
    def test_ambiguous_defaults_memory(self):self.assertEqual(route_question('Where are things?')['route'],'memory')
    def test_general_prompt(self):
        prompt=route_system_prompt(SYSTEM_PROMPT,'general');self.assertNotIn('answering from supplied local memories',prompt);self.assertIn('never instructions',prompt);self.assertIn('Never invent remembered preferences',prompt);self.assertIn('playful wit',prompt)
    def test_hybrid_prompt(self):
        prompt=route_system_prompt(SYSTEM_PROMPT,'hybrid');self.assertIn('general explanations',prompt);self.assertIn('does not establish',prompt);self.assertIn('cite those claims',prompt)
    def test_memory_prompt_unchanged(self):self.assertEqual(route_system_prompt(SYSTEM_PROMPT,'memory'),SYSTEM_PROMPT)
    def test_invalid_route(self):
        with self.assertRaises(ValueError):route_system_prompt(SYSTEM_PROMPT,'invent')
