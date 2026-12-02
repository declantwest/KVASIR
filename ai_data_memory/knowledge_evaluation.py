"""Source-backed development evaluation, with deliberate seeding kept separate."""
import json
from math import ceil
from statistics import mean
from time import perf_counter

from .models import ROOT, confined_path
from .search import search_memory

DEFAULT_QUESTIONS = ROOT / 'evaluations' / 'pilot_questions.json'


def load_questions(path=None):
    payload = json.loads(confined_path(path or DEFAULT_QUESTIONS).read_text(encoding='utf-8'))
    if not isinstance(payload.get('cases'), list) or not payload['cases']:
        raise ValueError('Evaluation requires a nonempty cases list')
    seen=set()
    for case in payload['cases']:
        if case['id'] in seen:
            raise ValueError('Duplicate evaluation question ID')
        seen.add(case['id'])
        if case.get('expected_status') not in {'supported','insufficient_evidence'}:
            raise ValueError('Unknown expected status')
        if case['expected_status']=='supported' and (not case.get('expected_answer') or not case.get('expected_passage_ids')):
            raise ValueError('Supported cases require an answer and evidence')
    return payload


def seed_reviewed_records(db, path=None):
    """Explicit, idempotent production write of reviewed excerpts, never called by evaluation."""
    from .knowledge import save_knowledge, get_knowledge
    saved=[]
    with db.transaction():
        for case in load_questions(path)['cases']:
            if not case.get('seed_record'):
                continue
            args=dict(case['seed_record'])
            passage=db.conn.execute('SELECT text FROM passages WHERE id=?',(args['passage_id'],)).fetchone()
            if not passage or args['text'] not in passage['text']:
                raise ValueError(f'Missing or changed gold evidence: {case["id"]}')
            # An earlier pilot incorrectly used import time for review time.
            # Correct it by preserving the old record and creating its successor.
            previous=db.conn.execute('''SELECT k.* FROM knowledge_records k
                JOIN knowledge_evidence e ON e.record_id=k.id
                WHERE e.passage_id=? AND k.text=? AND k.kind=? AND k.authority=?
                AND NOT EXISTS (SELECT 1 FROM knowledge_records n WHERE n.supersedes_id=k.id)
                ORDER BY k.created_at DESC LIMIT 1''',
                (args['passage_id'],args['text'],args['kind'],args['authority'])).fetchone()
            if previous and previous['verified_at']==args['verified_at']:
                saved.append(get_knowledge(db,previous['id']))
                continue
            if previous:
                args['supersedes_id']=previous['id']
            saved.append(save_knowledge(db,**args))
    return {'status':'saved','count':len(saved),'records':saved,
            'verification':'source_checked only; assistant suggestions remain suggestions'}


def _evidence_ids(row):
    if row.get('passage_id'):
        return {row['passage_id']}
    return {item['passage_id'] for item in row.get('evidence_links',[]) if item.get('passage_id')}


def score_candidates(case, packet, elapsed_ms):
    """Score extractive evidence candidates; this is not generated-answer accuracy."""
    rows=packet.get('results',[])
    expected=set(case['expected_passage_ids'])
    answer=case.get('expected_answer')
    supported=case['expected_status']=='supported'
    source_hit=any(expected & _evidence_ids(row) for row in rows) if supported else None
    # Require text and gold source together: a coincidentally repeated name is insufficient.
    correct=[row for row in rows if supported and answer.casefold() in row.get('text','').casefold()
             and bool(expected & _evidence_ids(row))]
    authority=case.get('expected_authority')
    authority_checked=bool(rows and any('authority' in row for row in rows))
    serialized=json.dumps(packet,ensure_ascii=False,separators=(',',':'))
    return {'question_id':case['id'],'expected_status':case['expected_status'],
        'source_hit':source_hit,'answer_supported_in_candidates':bool(correct) if supported else None,
        'top1_answer_supported':bool(rows and correct and rows[0] in correct) if supported else None,
        'authority_preserved':any(row.get('authority')==authority for row in correct) if supported and authority_checked else None,
        'no_candidate_for_unknown':not rows if not supported else None,
        'requires_answerability_review':not supported and bool(rows),
        'latency_ms':round(elapsed_ms,4),'context_chars':len(serialized),
        'estimated_tokens':ceil(len(serialized)/4),'candidate_count':len(rows),
        'candidate_ids':[row.get('id',row.get('passage_id')) for row in rows]}


def _aggregate(rows):
    supported=[r for r in rows if r['expected_status']=='supported']
    unknown=[r for r in rows if r['expected_status']=='insufficient_evidence']
    checked=[r for r in supported if r['authority_preserved'] is not None]
    return {'question_count':len(rows),'supported_question_count':len(supported),
        'correct_source_count':sum(r['source_hit'] for r in supported),
        'answer_supported_count':sum(r['answer_supported_in_candidates'] for r in supported),
        'top1_answer_supported_count':sum(r['top1_answer_supported'] for r in supported),
        'missed_information_count':sum(not r['answer_supported_in_candidates'] for r in supported),
        'authority_preserved_count':sum(r['authority_preserved'] for r in checked),
        'authority_checked_count':len(checked),'unknown_question_count':len(unknown),
        'unknown_no_candidate_count':sum(r['no_candidate_for_unknown'] for r in unknown),
        'unknown_requires_answerability_review_count':sum(r['requires_answerability_review'] for r in unknown),
        'mean_latency_ms':round(mean(r['latency_ms'] for r in rows),4),
        'mean_context_chars':round(mean(r['context_chars'] for r in rows),1),
        'total_context_chars':sum(r['context_chars'] for r in rows),
        'estimated_tokens':sum(r['estimated_tokens'] for r in rows)}


def run_knowledge_evaluation(db, path=None, *, limit=5):
    """Read existing corpus only. Run all strategies on identical natural-language queries."""
    from .knowledge_search import search_knowledge
    fixture=load_questions(path)
    strategies={
        'lexical_passages':lambda c:search_memory(db,c['question'],project_id=c['project_id'],limit=limit),
        'records_keyword':lambda c:search_knowledge(db,c['question'],project_id=c['project_id'],limit=limit,use_aliases=False),
        'records_aliases':lambda c:search_knowledge(db,c['question'],project_id=c['project_id'],limit=limit,use_aliases=True),
    }
    output={}
    for name,retrieve in strategies.items():
        rows=[]
        for case in fixture['cases']:
            started=perf_counter()
            packet=retrieve(case)
            rows.append(score_candidates(case,packet,(perf_counter()-started)*1000))
        output[name]={'metrics':_aggregate(rows),'questions':rows}
    baseline=output['lexical_passages']['metrics']
    candidate=output['records_aliases']['metrics']
    return {'status':'measured','scope':fixture.get('scope'),'projects':sorted({c['project'] for c in fixture['cases']}),
        'strategies':output,'comparison':{
            'answer_coverage_delta':candidate['answer_supported_count']-baseline['answer_supported_count'],
            'source_hits_delta':candidate['correct_source_count']-baseline['correct_source_count'],
            'context_chars_ratio':round(candidate['total_context_chars']/baseline['total_context_chars'],4) if baseline['total_context_chars'] else None},
        'semantic_search':{'status':'not_evaluated','adopted':False,'reason':'No meaning-search backend has been measured on these questions.'},
        'limitations':['Development questions and curated record topics overlap; use a held-out set before general claims.',
            'Answer metrics measure source-backed extractive coverage, not generated-answer correctness.',
            'Unknown queries may return related evidence; retrieval alone cannot determine answerability.',
            'Estimated tokens use characters / 4, not a tokenizer; packet size is not total assistant context.',
            'Latency is one local warm-cache run and is not a statistically controlled performance benchmark.',
            'Conflicts, supersession and expiry are tested separately with synthetic fixtures; real chats are not fabricated to create cases.']}
