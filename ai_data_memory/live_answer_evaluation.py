"""User-authored prospective answer comparison; never generates pretend answers."""
import argparse
import hashlib
import json
import random
import sqlite3
from statistics import mean
from types import SimpleNamespace

from .answer_evaluation import INSTRUCTION
from .evidence import resolve_evidence
from .models import confined_path, utc_now, validate_date


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def freeze(db, questions, model, settings, *, budget=6000):
    if questions.get('author_type') != 'user' or not questions.get('author'):
        raise ValueError('Require user-authored questions and author name')
    if questions.get('previously_used_for_tuning') is not False:
        raise ValueError('User must attest questions were not used for tuning')
    cases = questions.get('cases', [])
    if not cases or len({c['id'] for c in cases}) != len(cases):
        raise ValueError('Require nonempty unique cases')
    if not model or not isinstance(settings, dict):
        raise ValueError('Explicit model/version and settings required')
    rows = []
    for case in cases:
        if not case.get('question', '').strip() or not case.get('project_id'):
            raise ValueError('Each case requires question and project_id')
        packet = resolve_evidence(db, case['question'], case['project_id'], max_context_chars=budget)
        for condition in ('no_memory', 'memory'):
            evidence = '' if condition == 'no_memory' else json.dumps(packet, ensure_ascii=False)
            prompt = INSTRUCTION + '\nQuestion: ' + case['question'] + '\nEvidence: ' + evidence
            rows.append({'id': case['id'] + ':' + condition, 'question_id': case['id'],
                         'condition': condition, 'prompt': prompt, 'prompt_sha256': digest(prompt),
                         'packet_chars': len(evidence)})
    result = {'schema': 'live-answer-comparison-v1', 'created_at': utc_now(),
              'status': 'awaiting_real_answers', 'questions': questions, 'model': model,
              'settings': settings, 'budget': budget, 'rows': rows,
              'limitations': ['User authorship/novelty are attestations, not independent verification.',
                             'Same assistant context is not a valid no-memory control.',
                             'No answer-quality improvement has yet been measured.']}
    result['freeze_sha256'] = digest(result)
    return result


def validate(experiment):
    body = {k: v for k, v in experiment.items() if k != 'freeze_sha256'}
    if digest(body) != experiment['freeze_sha256']:
        raise ValueError('Frozen experiment changed')


def attach_answers(experiment, answers):
    validate(experiment)
    if answers.get('model') != experiment['model'] or answers.get('settings') != experiment['settings']:
        raise ValueError('All answers must use frozen model and settings')
    if answers.get('isolated_fresh_runs') is not True or answers.get('no_extra_tools_or_memory') is not True:
        raise ValueError('Require isolated fresh runs and no extra tools/memory attestation')
    indexed = {r['id']: r for r in answers['rows']}
    if len(indexed) != len(answers['rows']) or set(indexed) != {r['id'] for r in experiment['rows']}:
        raise ValueError('Require exactly one answer for each frozen input')
    for row in experiment['rows']:
        answer = indexed[row['id']]
        if answer.get('prompt_sha256') != row['prompt_sha256'] or not answer.get('text', '').strip():
            raise ValueError('Answers must bind nonempty real output to frozen prompts')
        if not answer.get('run_reference'):
            raise ValueError('Require provider response ID or recorded run reference')
        usage = answer.get('actual_token_usage')
        if usage is not None and (not isinstance(usage, dict) or any(type(v) is not int or v < 0 for v in usage.values())):
            raise ValueError('Token usage must be actual nonnegative provider counts or null')
    return {'experiment_sha256': experiment['freeze_sha256'], 'answers': answers,
            'status': 'awaiting_user_review'}


def blind_review(experiment, generated):
    attach_answers(experiment, generated['answers'])
    if generated['experiment_sha256'] != experiment['freeze_sha256']:
        raise ValueError('Wrong experiment')
    answers = {r['id']: r for r in generated['answers']['rows']}
    rows, key = [], {}
    for case in experiment['questions']['cases']:
        pair = [r for r in experiment['rows'] if r['question_id'] == case['id']]
        random.SystemRandom().shuffle(pair)
        for label, row in zip(('A', 'B'), pair):
            token = case['id'] + ':' + label
            answer = answers[row['id']]
            key[token] = row['id']
            rows.append({'id': token, 'question': case['question'], 'answer': answer['text'],
                         'answer_sha256': digest(answer['text']), 'correctness': None,
                         'material_claims': [], 'required_decisions': [], 'notes': ''})
    return ({'reviewer': None, 'reviewed_at': None, 'reviewer_type': 'human',
             'generated_sha256': digest(generated), 'rows': rows},
            {'generated_sha256': digest(generated), 'mapping': key})


def score(experiment, generated, review, key):
    attach_answers(experiment, generated['answers'])
    if generated.get('experiment_sha256') != experiment['freeze_sha256']:
        raise ValueError('Wrong experiment')
    if review.get('generated_sha256') != digest(generated) or key.get('generated_sha256') != digest(generated):
        raise ValueError('Review is not bound to generated answers')
    if review.get('reviewer_type') != 'human' or not review.get('reviewer') or not review.get('reviewed_at'):
        raise ValueError('Require named dated human review')
    validate_date(review['reviewed_at'])
    indexed = {r['id']: r for r in generated['answers']['rows']}
    mapping = key['mapping']
    if len(set(mapping.values())) != len(indexed) or set(mapping.values()) != set(indexed):
        raise ValueError('Invalid blind mapping')
    if len(review['rows']) != len(mapping) or {r['id'] for r in review['rows']} != set(mapping):
        raise ValueError('Require one judgment per blind answer')
    groups = {'memory': [], 'no_memory': []}
    decision_checklists = {}
    for row in review['rows']:
        original = indexed[mapping[row['id']]]
        frozen_row = next(r for r in experiment['rows'] if r['id'] == original['id'])
        if not row['id'].startswith(frozen_row['question_id'] + ':'):
            raise ValueError('Blind label must refer to the same question')
        if row.get('answer_sha256') != digest(original['text']) or row.get('answer') != original['text']:
            raise ValueError('Reviewed answer changed')
        if type(row.get('correctness')) is not int or not 0 <= row['correctness'] <= 4:
            raise ValueError('Correctness must be 0..4')
        claims = row.get('material_claims', [])
        if not claims or any(not c.get('text') or c.get('support') not in ('supported', 'unsupported', 'qualified', 'abstention')
                             or not isinstance(c.get('evidence_refs'), list) or not c.get('rationale') for c in claims):
            raise ValueError('Audit all claims with support, evidence_refs and rationale; include abstention if no claims')
        if any(c['support'] == 'supported' and not c['evidence_refs'] for c in claims):
            raise ValueError('Supported claims need evidence references')
        decisions = row.get('required_decisions')
        if not isinstance(decisions, list) or any(not d.get('text') or type(d.get('included')) is not bool
                                                 or not d.get('evidence_refs') for d in decisions):
            raise ValueError('Audit required decisions with inclusion and evidence references')
        checklist = sorted(digest({'text': d['text'], 'evidence_refs': d['evidence_refs']}) for d in decisions)
        previous = decision_checklists.setdefault(frozen_row['question_id'], checklist)
        if previous != checklist:
            raise ValueError('Both conditions need the same required-decision checklist')
        condition = frozen_row['condition']
        groups[condition].append(row)
    metrics = {}
    for condition, rows in groups.items():
        claims = [c for r in rows for c in r['material_claims'] if c['support'] != 'abstention']
        decisions = [d for r in rows for d in r['required_decisions']]
        metrics[condition] = {'answers': len(rows), 'mean_correctness_0_to_4': mean(r['correctness'] for r in rows),
                              'material_claims': len(claims), 'supported_claims': sum(c['support'] == 'supported' for c in claims),
                              'qualified_claims': sum(c['support'] == 'qualified' for c in claims),
                              'unsupported_claims': sum(c['support'] == 'unsupported' for c in claims),
                              'required_decisions': len(decisions), 'missed_decisions': sum(not d['included'] for d in decisions)}
    return {'status': 'human_reviewed', 'reviewer': review['reviewer'], 'reviewed_at': review['reviewed_at'],
            'conditions': metrics, 'limitations': ['Small user-authored sample; no general accuracy claim.',
                'Blind labels reduce condition disclosure; answer contents can reveal condition.',
                'Human judgments and run isolation are attestations.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('intake', 'freeze', 'attach', 'review', 'score'))
    for name in ('questions', 'experiment', 'answers', 'generated', 'review', 'key', 'output'):
        parser.add_argument('--' + name)
    parser.add_argument('--database', default='data/memory.sqlite')
    parser.add_argument('--model')
    parser.add_argument('--settings', default='{}')
    args = parser.parse_args()
    def load(name):
        value = getattr(args, name)
        if not value:
            parser.error('--' + name + ' required')
        return json.loads(confined_path(value).read_text(encoding='utf-8'))
    def write(path, result):
        if not path:
            parser.error('--output/--key required')
        target = confined_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('x', encoding='utf-8') as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
        print(target)
    if args.command == 'intake':
        result = {'author_type': 'user', 'author': None, 'previously_used_for_tuning': False, 'cases': []}
    elif args.command == 'freeze':
        path = confined_path(args.database)
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('BEGIN')
            result = freeze(SimpleNamespace(conn=conn), load('questions'), args.model, json.loads(args.settings))
    elif args.command == 'attach':
        result = attach_answers(load('experiment'), load('answers'))
    elif args.command == 'review':
        result, key = blind_review(load('experiment'), load('generated'))
        write(args.key, key)
    else:
        result = score(load('experiment'), load('generated'), load('review'), load('key'))
    write(args.output, result)


if __name__ == '__main__':
    main()
