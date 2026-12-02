import hashlib
import unittest

from ai_data_memory.answer_evaluation import (prepare_experiment, generate_answers,
    review_template, summarize, CONDITIONS, DIMENSIONS)
from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput
from ai_data_memory.knowledge import save_knowledge


class AnswerEvaluationTests(unittest.TestCase):
    def prepare(self):
        with Database(':memory:') as db:
            imported = import_chat(db, ChatInput('answer-test', 'Synthetic answer evidence',
                [{'role': 'assistant', 'text': 'I suggest copper for the beacon.'}], project_id='synthetic'))
            pid = db.conn.execute('SELECT id FROM passages WHERE source_version_id=?',
                                  (imported['source_version_id'],)).fetchone()[0]
            save_knowledge(db, 'I suggest copper for the beacon.', 'fact', pid,
                           authority='assistant_suggestion', project_id='synthetic')
            return prepare_experiment(db, {'split': 'development', 'cases': [{
                'id': 'q1', 'question': 'What beacon material was suggested?',
                'project_id': 'synthetic', 'expected_answer': 'SECRET_GOLD',
                'expected_passage_ids': [pid]}]})

    def test_conditions_gold_separation_and_expansion(self):
        experiment = self.prepare()
        self.assertEqual([r['condition'] for r in experiment['rows']], list(CONDITIONS))
        for row in experiment['rows']:
            self.assertNotIn('SECRET_GOLD', row['prompt'])
            self.assertIsNone(row['actual_token_usage'])
        self.assertEqual(experiment['rows'][0]['packet_chars'], 0)
        expanded = experiment['rows'][2]['prompt']
        self.assertIn('supporting_passages', expanded)
        self.assertIn('assistant_suggestion', expanded)
        self.assertIn('source_version_id', expanded)

    def test_locked_questions_refused(self):
        with self.assertRaises(ValueError):
            prepare_experiment(None, {'split': 'locked', 'cases': []})

    def test_missing_and_stale_review_cannot_produce_quality_score(self):
        experiment = generate_answers(self.prepare(), lambda *a, **k: {'text': 'Insufficient evidence.'},
                                      model='synthetic-test-only', settings={'temperature': 0})
        review = review_template(experiment)
        with self.assertRaises(ValueError):
            summarize(experiment, review)
        review.update(reviewer='synthetic reviewer fixture', reviewed_at='2026-11-03T00:00:00Z')
        for row in review['rows']:
            row['judgments'] = {d: 'pass' for d in DIMENSIONS}
            row['material_claims'] = [{'text': 'Insufficient evidence.', 'supported': 'abstention', 'passage_ids': []}]
        report = summarize(experiment, review)
        self.assertEqual(report['conditions']['passages']['all_applicable_dimensions_pass'], 1)
        self.assertEqual(report['conditions']['passages']['actual_token_usage'], [None])
        experiment['rows'][0]['answer'] = 'Changed answer'
        with self.assertRaises(ValueError):
            summarize(experiment, review)

    def test_actual_usage_not_derived_and_invalid_values_rejected(self):
        experiment = self.prepare()
        result = generate_answers(experiment, lambda *a, **k: {'text': 'A', 'usage': {'input_tokens': 37}},
                                  model='synthetic-test-only', settings={})
        self.assertEqual(result['rows'][0]['actual_token_usage'], {'input_tokens': 37})
        with self.assertRaises(ValueError):
            generate_answers(experiment, lambda *a, **k: {'text': 'A', 'usage': {'input_tokens': -1}},
                             model='synthetic-test-only', settings={})

    def test_mutated_prompt_with_stale_hash_rejected(self):
        experiment = self.prepare()
        experiment['rows'][0]['prompt'] += ' changed after freezing'
        with self.assertRaisesRegex(ValueError, 'Frozen prompt'):
            generate_answers(experiment, lambda *a, **k: {'text': 'A'}, model='synthetic', settings={})
        with self.assertRaisesRegex(ValueError, 'Frozen prompt'):
            summarize(experiment, review_template(experiment))


if __name__ == '__main__':
    unittest.main()
