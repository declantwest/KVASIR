"""Bounded desktop reranking and exact-duplicate grouping; scores are not truth."""
from collections import Counter
import math
import re
from .search import _tokens

FILLER={'explain','tell','please','describe','give','about','further','again','latest','current','use','s','t','m','re','ve','ll'}
PLURALS={'models':'model','memories':'memory','decisions':'decision','coordinates':'coordinate','passages':'passage','tokens':'token','answers':'answer','sources':'source','chats':'chat','files':'file','projects':'project'}
ALIASES={'view':{'camera','perspective','viewpoint'},'generation':{'answer','generative','inference','llm'},'installation':{'install','installed','directory','folder','location','store'},'only':{'sole','single','canonical'},'live':{'active','current','existing'},'citations':{'citation','source','sources'},'spoken':{'speech','speak','read','aloud'}}
def terms(text):
    return list(dict.fromkeys(PLURALS.get(w,w) for w in _tokens(str(text)[:10000]) if w not in FILLER))
def normal(text):return ' '.join(str(text).split()).casefold()
def readable_text(text):
    import json
    value=str(text)
    if value.lstrip().startswith('<send_user_message_question_reply>'):
        try:
            raw=value.split('>',1)[1].rsplit('</',1)[0].strip();items=json.loads(raw)
            return '\n'.join('Question: '+str(i.get('question',''))+'\nAnswer: '+str(i.get('answer','')) for i in items if isinstance(i,dict))
        except (ValueError,IndexError,TypeError):pass
    if '## My request:' in value:value=value.rsplit('## My request:',1)[-1].strip()
    return value

def display_title(item):
    title=' '.join(str(item.get('title') or '').split())
    if not title or title.startswith(('<','{','# Applications','# Files')):
        title=' '.join(readable_text(item.get('text','')).split())
        title=re.sub(r'^Question:\s*','',title)
    title=re.sub(r'[*`#]','',title).strip()
    return (title[:87].rstrip()+'…') if len(title)>90 else (title or 'Original memory')

def rank_results(query,results,limit=50,*,mode=None):
    """Reorder eligible candidates only; never fetch outside upstream scope.

    Preserve all original source fields and engine scores. Exact duplicates are
    grouped within project AND speaker role; negations/corrections never fuzzy
    merge. Semantic-only close matches remain available, with related-only
    candidates withheld from the answer prompt when support is especially weak.
    """
    words=terms(query);query_set=set(words);items=[dict(x) for x in results if isinstance(x,dict)]
    from .evidence_selection import body_terms,support_details
    bodies=[body_terms(readable_text(x.get('text',''))) for x in items]
    df=Counter(word for body in bodies for word in words if body.intersection({word}|ALIASES.get(word,set())))
    weights={w:math.log(1+(len(items)+1)/(df[w]+1)) for w in words};total=sum(weights.values()) or 1
    current_intent=bool(re.search(r'\b(where|which|installed|running|use|live|located|stored|only|current)\b',query,re.I)) and not re.search(r'\b(plan|propos|previous|original|before|history|historical|old|earlier)\w*',query,re.I)
    decision_intent=bool(re.search(r'\b(decid|choos|chose|prefer|goal|often|when)\w*',query,re.I))
    groups={};ranked=[]
    for index,item in enumerate(items):
        body=bodies[index];text=readable_text(item.get('text',''));title=set(terms(item.get('title','')))
        matched=[w for w in words if w in body];title_matched=query_set.intersection(title)
        concept_matched=[w for w in words if body.intersection({w}|ALIASES.get(w,set()))]
        coverage=sum(weights[w] for w in concept_matched)/total;title_coverage=sum(weights[w] for w in title_matched)/total
        vector=item.get('vector_score');semantic=max(0,min(1,((vector or 0)-.4)/.4))
        base=1/(1+.12*index)
        score=.27*base+.55*coverage+.08*title_coverage+.10*semantic
        reasons=[]
        if matched:reasons.append('Mentions '+', '.join(matched[:4]))
        elif title_matched:reasons.append('Topic matches the source title')
        else:reasons.append('Related by meaning')
        plain=normal(text);is_question=len(plain)<400 and bool(re.match(r'^(what|why|how|where|which|can you|could you|is |are |do |does )',plain)) and 'answer:' not in plain
        if is_question:score-=.16;reasons.append('Earlier question; check the answer context')
        proposal=bool(re.search(r'(^proposed\b|i plan to|nothing has been installed|no implementation changes|proposed addition|baseline candidate|rather than final selection|i[’\']ll (compare|recheck|test|choose)|i recommend|we can add|we can build|hypothetical|would use|my recommendation)',plain))
        if current_intent and proposal:score-=.28;reasons.append('Proposal, not proof of current state')
        if current_intent and 'model' in query_set and not proposal and re.search(r'\b(default|selected|active)\b',plain) and re.search(r'\b(model|gguf|llm)\b',plain):score+=.12
        if current_intent and re.search(r'\b(installed|delivered|completed|now run|default|selected|repaired)\b',plain) and not proposal:score+=.08
        active=[d for d in (item.get('decisions') or[]) if isinstance(d,dict) and d.get('active') and d.get('origin')=='explicit']
        if decision_intent and active and (item.get('role')=='user' or item.get('authority')=='user_decision'):score+=.08;reasons.append('Contains a recorded user decision')
        if item.get('historical') or item.get('current') is False:score-=.08
        if mode=='vector':score=.75*base+.25*semantic
        support=support_details(query,item);eligible=support['answer_eligible']
        if not eligible:score-=.25;reasons.append('Related only; insufficient body-topic support')
        elif support['support_kind']=='semantic_candidate':reasons.append('Semantic candidate; inspect claim support')
        elif support['requires_selection_context']:reasons.append('Referential choice; context required')
        item.update(support)
        item.update(proposal_signal=proposal,relevance_score=round(score,6),relevance_terms=matched,relevance_reason=' · '.join(reasons),answer_eligible=eligible,match_quality='matching' if eligible else 'related',display_title=display_title(item),duplicate_count=0)
        identity=(item.get('project_id'),item.get('role'),' '.join(str(item.get('text','')).split()),bool(item.get('historical') or item.get('current') is False),bool(item.get('has_expired_decisions')),bool(item.get('has_superseded_decisions')),item.get('created_at'),item.get('authority'),item.get('verification'),tuple((d.get('text'),d.get('origin'),d.get('verification'),d.get('active'),d.get('expired'),d.get('supersedes_id'),d.get('superseded_by')) for d in (item.get('decisions') or []) if isinstance(d,dict)))
        if not identity[2]:identity=(*identity,str(index))
        if identity in groups:
            existing=groups[identity];existing['duplicate_count']+=1
            # Keep the original highest-ranked citation and all its provenance.
            continue
        groups[identity]=item;ranked.append((score,index,item))
    ranked.sort(key=lambda x:(-x[0],x[1]))
    selected=[item for _,_,item in ranked[:limit]]
    return selected,{'method':'body-topic-support-and-semantic-rerank-v2','candidates':len(items),'unique_candidates':len(ranked),'duplicates_grouped':len(items)-len(ranked),'related_only':sum(not i['answer_eligible'] for i in selected),'missing_query_terms':[w for w in words if not df[w]],'policy':'Relevance only; authority, dates and verification retain their original scope.'}
