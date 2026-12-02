import copy
import unittest
from unittest.mock import patch

from ai_data_memory.live_answer_evaluation import freeze, attach_answers, blind_review, score


class LiveAnswerTests(unittest.TestCase):
    def setup_run(self):
        questions = {'author_type': 'user', 'author': 'Synthetic test user',
                     'previously_used_for_tuning': False, 'cases': [
                         {'id': 'q1', 'question': 'Synthetic question?', 'project_id': 'synthetic',
                          'gold': 'SECRET_GOLD'}]}
        with patch('ai_data_memory.live_answer_evaluation.resolve_evidence', return_value={'evidence': 'visible quote'}):
            experiment = freeze(None, questions, 'test-model-v1', {'temperature': 0})
        answers = {'model': 'test-model-v1', 'settings': {'temperature': 0},
                   'isolated_fresh_runs': True, 'no_extra_tools_or_memory': True,
                   'rows': [{'id': r['id'], 'prompt_sha256': r['prompt_sha256'],
                             'text': 'Synthetic ' + r['condition'], 'run_reference': 'synthetic-run',
                             'actual_token_usage': None} for r in experiment['rows']]}
        return experiment, answers

    def test_gold_never_enters_prompts_and_control_is_empty(self):
        experiment, _ = self.setup_run()
        for row in experiment['rows']:
            self.assertNotIn('SECRET_GOLD', row['prompt'])
        self.assertEqual(experiment['rows'][0]['packet_chars'], 0)
        self.assertNotIn('visible quote', experiment['rows'][0]['prompt'])
        self.assertIn('visible quote', experiment['rows'][1]['prompt'])

    def test_frozen_changes_isolation_and_incomplete_outputs_rejected(self):
        experiment, answers = self.setup_run()
        changed = copy.deepcopy(experiment)
        changed['rows'][0]['prompt'] += 'mutation'
        with self.assertRaises(ValueError):
            attach_answers(changed, answers)
        answers['isolated_fresh_runs'] = False
        with self.assertRaises(ValueError):
            attach_answers(experiment, answers)
        answers['isolated_fresh_runs'] = True
        answers['rows'].pop()
        with self.assertRaises(ValueError):
            attach_answers(experiment, answers)

    def test_blind_score_requires_human_and_reports_requested_metrics(self):
        experiment, answers = self.setup_run()
        generated = attach_answers(experiment, answers)
        review, key = blind_review(experiment, generated)
        self.assertNotIn('condition', str(review))
        with self.assertRaises(ValueError):
            score(experiment, generated, review, key)
        review.update(reviewer='Synthetic test reviewer', reviewed_at='2026-11-04T12:00:00Z')
        for row in review['rows']:
            is_memory = key['mapping'][row['id']].endswith(':memory')
            row['correctness'] = 4 if is_memory else 1
            row['material_claims'] = [{'text': 'Audited test claim',
                'support': 'supported' if is_memory else 'unsupported',
                'evidence_refs': ['synthetic-passage'], 'rationale': 'Synthetic fixture judgment'}]
            row['required_decisions'] = [{'text': 'Test decision', 'included': is_memory,
                                          'evidence_refs': ['synthetic-passage']}]
        report = score(experiment, generated, review, key)
        self.assertEqual(report['conditions']['memory']['mean_correctness_0_to_4'], 4)
        self.assertEqual(report['conditions']['no_memory']['unsupported_claims'], 1)
        self.assertEqual(report['conditions']['no_memory']['missed_decisions'], 1)
        review['rows'][0]['answer'] += ' tampered'
        with self.assertRaises(ValueError):
            score(experiment, generated, review, key)

    def test_authorship_and_prior_tuning_attestation_required(self):
        with self.assertRaises(ValueError):
            freeze(None, {'author_type': 'assistant', 'author': 'test'}, 'test', {})


if __name__ == '__main__':
    unittest.main()
