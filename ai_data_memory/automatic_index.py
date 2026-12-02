"""Automatic source-backed keyword memory, without promoting factual authority.

This is lexical topic extraction, not a model that understands arbitrary claims.
Every automatic link points to exact text and is immediately searchable.
"""
from collections import Counter
import json
import re
from .models import utc_now
from .search import STOPWORDS
from .concepts import (_normal, _project, save_concept, search_concepts, assign_concept)

VERSION=3
BREAK_WORDS=STOPWORDS | frozenset('''also now use uses used using make makes made give given get gets got
    need needs want wants like know think see look find found take takes taken let lets say says said
    explain help please then than just very more most some any all each every only other another
    already still much many first next last previous current following include includes including
    create creates created creating update updated updates should must might may really based
    done here below above through into out up down its thats dont doesnt cannot without
    something anything things thing new existing relevant useful important sure example examples
    will would could can not no yes okay alright'''.split())


def extract_topic_phrases(text, maximum=8):
    """Extract bounded literal multiword phrases and marked technical identifiers."""
    cleaned=re.sub(r'https?://\S+|[A-Za-z]:[\\/][^\s<>]+',' ',text)
    preferred=[]
    for span in re.findall(r'\*\*([^*\n]{3,100})\*\*|`([^`\n]{3,100})`',cleaned):
        value=_normal(next(v for v in span if v))
        words=value.split()
        if 2<=len(words)<=5 and any(w not in BREAK_WORDS for w in words):
            preferred.append(value)
        elif len(words)==1 and re.search(r'[a-z][A-Z]',next(v for v in span if v)):
            preferred.append(value)
    phrases=[]
    for sentence in re.split(r'[.!?;:\n,|()\[\]{}]+',cleaned):
        run=[]
        def flush():
            for size in (2,3):
                phrases.extend(' '.join(run[i:i+size]) for i in range(len(run)-size+1))
        for word in _normal(sentence).split()+['']:
            if word in BREAK_WORDS or len(word)<3 or not word.isalpha():
                flush()
                run=[]
            else:
                run.append(word)
    counts=Counter(phrases)
    ranked=sorted(set(preferred)|set(phrases),key=lambda p:(-(100 if p in preferred else 0)-counts[p]*3,-len(p),p))
    return [p for p in ranked if 5<=len(p)<=100][:maximum]


def _quote(text, name):
    words=_normal(name).split()
    pattern=r'\b'+r'[^\w]+'.join(re.escape(w) for w in words)+r'\b'
    match=re.search(pattern,text,re.I)
    start=max(0,match.start()-100) if match else 0
    return text[start:start+600]


def _backlink_literal(db, concept_id, phrase):
    """New vocabulary immediately connects earlier matching source passages."""
    match='"'+_normal(phrase)+'"'
    rows=db.conn.execute('''SELECT p.* FROM passages_fts JOIN passages p ON p.rowid=passages_fts.rowid
        JOIN source_heads h ON h.source_version_id=p.source_version_id
        JOIN source_versions v ON v.id=p.source_version_id JOIN sources s ON s.id=v.source_id
        WHERE passages_fts MATCH ? AND p.role NOT IN ('system','tool')
        AND (p.role IN ('user','assistant') OR s.kind IN ('file','web'))''',(match,)).fetchall()
    for row in rows:
        if ' '+_normal(phrase)+' ' not in ' '+_normal(row['text'])+' ':
            continue
        assign_concept(db,concept_id,row['id'],_quote(row['text'],phrase),origin='automatic_literal_v1')
        card=db.conn.execute('SELECT * FROM automatic_memories WHERE passage_id=?',(row['id'],)).fetchone()
        if card:
            ids=set(json.loads(card['concept_ids_json']))
            if concept_id in ids:
                continue
            ids.add(concept_id)
            payload=json.dumps({'excerpt':card['excerpt'],'concept_ids':sorted(ids),'source_role':card['source_role'],
                                'extractor_version':VERSION},ensure_ascii=False,sort_keys=True)
            db.conn.execute('INSERT INTO automatic_memory_versions(passage_id,payload_json,saved_at) VALUES(?,?,?)',
                            (row['id'],payload,utc_now()))
            db.conn.execute('UPDATE automatic_memories SET concept_ids_json=?,extractor_version=?,saved_at=? WHERE passage_id=?',
                            (json.dumps(sorted(ids)),VERSION,utc_now(),row['id']))


def index_source_automatically(db, source_version_id, *, force=False):
    """Save/update current source cards and keyword links in the import transaction."""
    with db.transaction() as conn:
        if not conn.execute('SELECT 1 FROM source_heads WHERE source_version_id=?',(source_version_id,)).fetchone():
            return {'status':'historical_source_skipped','saved':0,'assignments':0}
        epoch=conn.execute('SELECT epoch FROM concept_index_epoch WHERE singleton=1').fetchone()[0]
        done=conn.execute('SELECT extractor_version,catalog_epoch FROM automatic_index_runs WHERE source_version_id=?',(source_version_id,)).fetchone()
        if not force and done and done[0]==VERSION and done[1]==epoch:
            return {'status':'unchanged','saved':0,'assignments':0}
        rows=conn.execute('''SELECT p.* FROM passages p JOIN source_versions v ON v.id=p.source_version_id
            JOIN sources s ON s.id=v.source_id WHERE p.source_version_id=? AND p.role NOT IN ('system','tool')
            AND (p.role IN ('user','assistant') OR s.kind IN ('file','web')) ORDER BY p.ordinal''',(source_version_id,)).fetchall()
        assignments=0
        for row in rows:
            matched=search_concepts(db,row['text'])
            selected={c['id']:c for c in matched['concepts']}
            for phrase in extract_topic_phrases(row['text']):
                # Existing aliases, including ambiguous ones, keep their senses.
                existing=conn.execute('SELECT concept_id FROM concept_terms WHERE term=?',(_normal(phrase),)).fetchall()
                if existing:
                    continue
                concept=save_concept(db,phrase,'automatic keywords','literal wording; contextual interpretation required',
                    'Automatically extracted wording from source text. This is a search index entry, not a verified definition.',automatic=True)
                conn.execute('INSERT OR IGNORE INTO automatic_concepts VALUES(?,?)',(concept['id'],VERSION))
                _backlink_literal(db,concept['id'],phrase)
                selected[concept['id']]={'id':concept['id'],'name':phrase}
            ids=[]
            for key,concept in selected.items():
                # Prefer a deliberately reviewed tag when one already exists.
                manual=conn.execute('''SELECT 1 FROM concept_assignments a JOIN concept_reviews r ON r.assignment_id=a.id
                    WHERE a.passage_id=? AND a.concept_id=? AND a.origin<>'automatic_literal_v1' ''',(row['id'],key)).fetchone()
                if not manual:
                    assign_concept(db,key,row['id'],_quote(row['text'],concept['name']),origin='automatic_literal_v1')
                    assignments+=1
                ids.append(key)
            excerpt=row['text'][:600]
            payload=json.dumps({'excerpt':excerpt,'concept_ids':sorted(ids),'source_role':row['role'],'extractor_version':VERSION},ensure_ascii=False,sort_keys=True)
            previous=conn.execute('SELECT payload_json FROM automatic_memory_versions WHERE passage_id=? ORDER BY sequence DESC LIMIT 1',(row['id'],)).fetchone()
            if not previous or previous[0]!=payload:
                conn.execute('INSERT INTO automatic_memory_versions(passage_id,payload_json,saved_at) VALUES(?,?,?)',(row['id'],payload,utc_now()))
                conn.execute('INSERT OR REPLACE INTO automatic_memories VALUES(?,?,?,?,?,?)',
                             (row['id'],excerpt,json.dumps(sorted(ids)),row['role'],VERSION,utc_now()))
        conn.execute('INSERT OR REPLACE INTO automatic_index_runs VALUES(?,?,?,?)',(source_version_id,VERSION,utc_now(),epoch))
    return {'status':'indexed','saved':len(rows),'assignments':assignments}


def maintain_automatic_index(db, project_id=None, limit=100, force=False):
    """Automatically reconcile a bounded batch of current sources; no review gate."""
    if type(limit) is not int or not 1<=limit<=1000 or type(force) is not bool:
        raise ValueError('limit must be 1..1000 and force must be boolean')
    params=[]
    where=''
    if project_id is not None:
        where+=' AND c.project_id=?'
        params.append(_project(db,project_id))
    if not force:
        where+=' AND (r.source_version_id IS NULL OR r.extractor_version<>? OR r.catalog_epoch<>(SELECT epoch FROM concept_index_epoch WHERE singleton=1))'
        params.append(VERSION)
    rows=db.conn.execute('''SELECT h.source_version_id FROM source_heads h
        JOIN sources s ON s.id=h.source_id LEFT JOIN chats c ON c.id=s.chat_id
        LEFT JOIN automatic_index_runs r ON r.source_version_id=h.source_version_id
        WHERE 1=1'''+where+' ORDER BY h.source_version_id LIMIT ?',[*params,limit]).fetchall()
    saved=assignments=0
    for row in rows:
        with db.transaction() as conn:
            if force:
                conn.execute('DELETE FROM automatic_index_runs WHERE source_version_id=?',(row[0],))
            result=index_source_automatically(db,row[0])
            saved+=result['saved']
            assignments+=result['assignments']
    return {'sources_indexed':len(rows),'memory_cards_saved':saved,'assignments':assignments,
            'status':'batch_complete','manual_review_required':False}
