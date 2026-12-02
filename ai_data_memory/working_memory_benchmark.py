"""Source-backed real-chat retrieval benchmark; never seeds production memory."""
import json
from statistics import mean
from time import perf_counter
from .models import ROOT, confined_path, utc_now
DEFAULT_QUESTIONS = ROOT / 'evaluations' / 'working-memory-v1' / 'questions.json'

def load_cases(path=None):
    fixture = json.loads(confined_path(path or DEFAULT_QUESTIONS).read_text(encoding='utf-8-sig'))
    cases = fixture.get('cases', [])
    if not cases or len({c['id'] for c in cases}) != len(cases):
        raise ValueError('Nonempty uniquely identified cases required')
    for case in cases:
        if case['expected_status'] not in ('supported', 'insufficient_evidence'):
            raise ValueError('Invalid expected status')
        if case['expected_status'] == 'supported' and (not case.get('evidence') or not case.get('expected_answer')):
            raise ValueError('Supported case requires reviewed answer and evidence')
    return fixture

def validate_gold(db, case):
    errors = []
    for evidence in case.get('evidence', []):
        row = db.conn.execute('''SELECT p.*,v.source_id,s.uri,c.project_id
            FROM passages p JOIN source_versions v ON v.id=p.source_version_id
            JOIN sources s ON s.id=v.source_id LEFT JOIN chats c ON c.id=s.chat_id
            WHERE p.id=?''', (evidence['passage_id'],)).fetchone()
        if row is None:
            errors.append('missing_passage:' + evidence['passage_id'])
            continue
        for key in ('source_id', 'source_version_id', 'role'):
            if evidence.get(key) and row[key] != evidence[key]:
                errors.append('changed_' + key + ':' + evidence['passage_id'])
        if row['project_id'] != case['project_id']:
            errors.append('wrong_gold_project:' + evidence['passage_id'])
        if evidence['quote'] not in row['text']:
            errors.append('changed_quote:' + evidence['passage_id'])
        if evidence.get('source_date') and row['created_at'] != evidence['source_date']:
            errors.append('changed_date:' + evidence['passage_id'])
    return errors

def evidence_rows(packet):
    rows = []
    def visit(value):
        if isinstance(value, dict):
            if value.get('passage_id') and isinstance(value.get('text', value.get('excerpt')), str):
                rows.append(value)
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
    visit(packet)
    return rows

def score_packet(case, packet, elapsed_ms=0):
    rows = evidence_rows(packet)
    gold = {e['passage_id']:e for e in case.get('evidence', [])}
    found = {row['passage_id'] for row in rows} & set(gold)
    matched = [r for r in rows if r['passage_id'] in gold]
    text = ' '.join(r.get('text', r.get('excerpt', '')) for r in matched).casefold()
    supported = case['expected_status'] == 'supported'
    role_checks = [r.get('role', r.get('source_role')) == gold[r['passage_id']]['role'] for r in matched]
    wrong_project = [r['passage_id'] for r in rows if r.get('project_id') not in (None, case['project_id'])]
    equivalent=[]
    for row in rows:
        for expected in case.get('evidence',[]):
            exact=row['passage_id']==expected['passage_id']
            same_original=(bool(expected.get('source_uri')) and bool(expected.get('quote'))
                and row.get('source_uri')==expected['source_uri']
                and row.get('project_id')==case['project_id']
                and row.get('role',row.get('source_role'))==expected['role']
                and expected['quote'] in row.get('text',row.get('excerpt','')))
            if exact or same_original:
                equivalent.append(row);break
    equivalent_text=' '.join(r.get('text',r.get('excerpt','')) for r in equivalent).casefold()

    return {'id':case['id'], 'category':case['category'], 'expected_status':case['expected_status'],
        'source_hit':bool(found) if supported else None,
        'source_equivalent_hit':bool(equivalent) if supported else None,
        'equivalent_content_delivered':bool(equivalent) and all(t.casefold() in equivalent_text for t in case.get('required_terms',[])) if supported else None,
        'equivalent_delivered_passage_ids':sorted({r['passage_id'] for r in equivalent}),
        'all_sources_delivered':set(gold).issubset(found) if supported else None,
        'required_content_delivered':bool(found) and all(t.casefold() in text for t in case.get('required_terms', [])) if supported else None,
        'source_roles_preserved':bool(role_checks) and all(role_checks) if supported else None,
        'wrong_project_passage_ids':wrong_project, 'delivered_gold_passage_ids':sorted(found),
        'candidate_count':len(rows), 'latency_ms':round(elapsed_ms, 3),
        'context_chars':len(json.dumps(packet, ensure_ascii=False, default=str)),
        'unknown_requires_answerability_review':bool(rows) if not supported else None,
        'generated_answer_accuracy':'not_measured'}

def run_working_memory_benchmark(db, path=None, retrieve=None):
    """Optional retrieve(request) receives query metadata, never gold answers."""
    from .workflow import begin_task
    fixture = load_cases(path)
    if retrieve is None:
        retrieve = lambda request: begin_task(db, request['question'], project_id=request['project_id'], limit=8, include_related=False)
    results = []
    for case in fixture['cases']:
        errors = validate_gold(db, case)
        if errors:
            results.append({'id':case['id'], 'category':case['category'], 'gold_errors':errors, 'status':'invalid_gold'})
            continue
        request = {k:case[k] for k in ('id','question','project_id','category')}
        started = perf_counter()
        packet = retrieve(request)
        row = score_packet(case, packet, (perf_counter()-started)*1000)
        row['status'] = 'measured'
        results.append(row)
    measured = [r for r in results if r['status'] == 'measured']
    supported = [r for r in measured if r['expected_status'] == 'supported']
    return {'version':1, 'measured_at':utc_now(), 'scope':fixture['scope'],
        'metrics':{'cases':len(results), 'invalid_gold':len(results)-len(measured),
            'supported_cases':len(supported), 'source_hits':sum(r['source_hit'] for r in supported),
            'content_delivered':sum(r['required_content_delivered'] for r in supported),
            'source_equivalent_hits':sum(r['source_equivalent_hit'] for r in supported),
            'equivalent_content_delivered':sum(r['equivalent_content_delivered'] for r in supported),
            'roles_preserved':sum(r['source_roles_preserved'] for r in supported),
            'cross_project_cases':sum(bool(r['wrong_project_passage_ids']) for r in measured),
            'mean_latency_ms':round(mean(r['latency_ms'] for r in measured),3) if measured else None},
        'cases':results, 'limitations':[
            'Small source-reviewed development set; not held-out or representative of every project.',
            'Metrics measure evidence delivery, not generated answers or independent external truth.',
            'Unknown questions need answerability review; related retrieval is not proof of the premise.',
            'Repeated cases can share sources; report per-category coverage rather than independent sample claims.',
            'Partial imported chats remain partial; historical status is anchored to cited source dates.',
            'One local latency sample per question is diagnostic, not a controlled speed benchmark.']}