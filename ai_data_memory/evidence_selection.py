"""Bounded support screening and hard scope defense; relevance is not verification."""
from datetime import datetime,timezone
import math,re
from html import unescape
from .search import STOPWORDS
from .relevance import terms,readable_text,FILLER,PLURALS,ALIASES
INTENT_WORDS=frozenset('recorded here confirmed current currently today yesterday recent recently earlier original initial initially later then ever still already ago usually often choose chose chosen choosing decide decided decision remember recall history historical previous previously before after first last option options try tried trying consider considered considering settle settled settling one actually change changed correct correction want wanted request requested tell told state stated say said explain explanation know knew covered cover learned learning learn us now final finally preferred preference prefer use using selected select selection'.split())
RECALL_FILLER = frozenset(
    'ask asked pasted notes note named name exact submitted rewriting '
    'older draft direction which whether kind piece its he his face '
    'happens two three interval normal relative specified specify '
    'reported established project archive exercise'.split()
)
ATTACHMENT_HEADER = re.compile(r'(?:^|\s)##[ \t]+([^:\r\n]+\.[a-z0-9]{2,8}):', re.I | re.M)
MATH_TERM = re.compile(r'(?<!\w)(?:[xyz]²|\d+[xyz]{1,2})(?!\w)', re.I)
REFERENTIAL_COMMITMENT=re.compile(r'\b(?:use|choose|pick|select|keep|prefer|go with)\s+(?:(?:this|that)(?:\s+(?:one|voice|version|option))?|it)\b',re.I)
def _forms(word):
    forms={word}
    if len(word)>4 and word.endswith('s') and not word.endswith(('ss','us','is')):forms.add(word[:-1])
    return forms
def body_terms(text):
    text=re.sub(r"\b(\w+)[\u2019']s\b",r'\1',str(text)[:10000])
    return set(PLURALS.get(w.casefold(),w.casefold()) for w in re.findall(r'[^\W_]+',text,re.UNICODE) if w.casefold() not in STOPWORDS and w.casefold() not in FILLER)
_ARCHIVE_LOOKUP = re.compile(
    r'^(?:please\s+)?(?:look(?:\s+(?:through|in))?|search|check|scan)'
    r'\s+(?:(?:your|my|our|the|old|past)\s+)*(?:(?:archived|archieved)\s+)?'
    r'(?:chats?|conversations?|memories|archive|history)\b'
    r'(?:\s+and\s+(?:try\s+to\s+)?(?:find|look\s+for))?'
    r'(?=\s|[:,])\s*(?:(?:for|about)\s+|[:,]\s*)?(?:(?:any\s+)?mentions?\s+of\s+)?'
    r'(?=\S)', re.I,
)
_DESIGN_REFERENCE = re.compile(
    r'\b(?:for|in)\s+(?:one\s+of\s+)?(?:our|my)\s+(?:designs?|projects?)'
    r'(?=[?.!]*\s*(?:$|\n))', re.I,
)

def is_archive_lookup(text):
    return bool(_ARCHIVE_LOOKUP.match(str(text).strip()))

def is_lookup_report(text):
    # A report of a failed search is useful for diagnosing recall. Its echoed
    # query does not support a historical claim about the underlying topic.
    return bool(
        re.search(r'\b(?:asked|searched|looked)\b.{0,110}\b(?:about|find|for)\b', str(text), re.I | re.S)
        and re.search(r'\b(?:had no clue|returned no sources|could(?:n[’\x27]t| not) find)\b',
                      str(text), re.I)
    )

def is_retrieval_diagnostic(text):
    """Identify KVASIR's reports about running recall, rather than design evidence."""
    return bool(
        re.search(r'\bkvasir\b', text, re.I)
        and re.search(
            r'\b(?:archive recall|recall is inconsistent|recall incident|frozen acceptance cases)\b',
            text, re.I,
        )
    )

def archive_query(query):
    # Strip archive-search wording from each turn without discarding its topic.
    lines = [_ARCHIVE_LOOKUP.sub('', line.strip(), count=1) or line.strip()
             for line in query.splitlines()]
    return re.sub(r'\b(?:concept|idea|option)s?\s+(?:i|we)\s+brainstormed\b',
                  'brainstorm', '\n'.join(lines), flags=re.I)

def _topic_words(query):
    query = archive_query(query)
    query = re.sub(r'\b(?:i|we)\s+(?:came|come)\s+up\s+with\b', ' ', query, flags=re.I)
    query = _DESIGN_REFERENCE.sub(' ', query)
    # Counterfactual choice questions need evidence for the property, not only
    # passages mentioning the value being tested.
    choice=re.match(r'^(?:did|have)\s+(?:i|we)\s+(?:choose|chosen|pick|picked|select|selected)\s+.+?\s+(?:as|for)\s+(?:(?:the|my|our|final|current)\s+)*(.+?)[?.!]*$',query,re.I)
    if choice:query=choice[1]
    query=re.sub(r'\b(?:in|during|within)\s+(?:(?:this|the|selected)\s+)*date\s+(?:range|window)\b',' ',query,flags=re.I)
    return list(dict.fromkeys(w for w in terms(query) if w not in INTENT_WORDS and w not in RECALL_FILLER))
def support_details(query,item):
    topics = _topic_words(query)
    raw_text = str(item.get('text', ''))
    text = readable_text(raw_text).strip()
    original = item.get('role') == 'user' and item.get('source_kind') == 'chat'
    attachment_header, separator, _ = raw_text.partition('## My request:')
    filenames = ATTACHMENT_HEADER.findall(attachment_header) if original and separator else []
    body = body_terms(' '.join([text, *(name.replace('_', ' ') for name in filenames)]))
    body_forms=set().union(*(_forms(w) for w in body)) if body else set();matched=[]
    for word in topics:
        forms=set().union(*(_forms(w) for w in ({word}|ALIASES.get(word,set())|({'pronunciation','pronounced'} if word=='pronounce' else {'want','aim','intend','intention','purpose'} if word=='goal' else set()))))
        if forms.intersection(body_forms):matched.append(word)
    coverage=len(matched)/len(topics) if topics else 0.0
    raw=item.get('vector_score');vector=float(raw) if isinstance(raw,(int,float)) and not isinstance(raw,bool) and math.isfinite(raw) else None
    commitment=original and len(text)<=200 and bool(REFERENTIAL_COMMITMENT.search(text))
    needs_context=bool(commitment and not matched and vector is not None and vector>=.55)
    lexical=bool(topics and (len(matched)>=1 if len(topics)==1 else len(matched)>=2 and coverage>=.50))
    # Longer recall questions often contain multiple requested details. Accept
    # a direct source covering one part while leaving the other parts explicit.
    multipart = bool(re.search(r'\band\s+(?:which|what|where|how|when|why)\b', query, re.I))
    direct_body = original and (
        len(matched) >= 3 and coverage >= .40 or multipart and len(matched) >= 2 and coverage >= .33
    )
    semantic=bool(vector is not None and vector>=(.80 if matched and not lexical else .70))
    direct_paraphrase = bool(original and matched and vector is not None and vector >= .62
                             and (len(matched) >= 2 or len(text) <= 240))
    attachment_match = bool(filenames and len(matched) >= 2 and re.search(r'\b(?:filename|file|pdf|attachment)\b', query, re.I))
    formula = {token.casefold().replace('²', '^2') for token in MATH_TERM.findall(query)}
    normalized_math = re.sub(r'([xyz])\s+squared\b', r'\1^2', unescape(text).casefold())
    normalized_math = re.sub(r'\b(\d+)\s+([xyz])\s*([xyz])?', r'\1\2\3', normalized_math)
    math_match = bool(original and len(formula) >= 2 and all(
        re.search(r'(?<!\w)' + re.escape(token) + r'(?!\w)', normalized_math) for token in formula
    ))
    eligible = bool(lexical or direct_body or semantic or needs_context or direct_paraphrase or attachment_match or math_match) and item.get('answer_eligible') is not False
    kind = 'formula_match' if math_match else 'attachment_match' if attachment_match else 'body_topic' if lexical or direct_body else 'selection_context_required' if needs_context else 'semantic_candidate' if semantic or direct_paraphrase else 'related_only'
    return dict(answer_eligible=eligible,support_kind=kind,support_topics=topics,matched_support_topics=matched,support_coverage=round(coverage,4),requires_selection_context=needs_context)
def _date(value):
    try:
        stamp=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if stamp.tzinfo is None:return None
        return stamp.astimezone(timezone.utc)
    except (TypeError,ValueError,OverflowError):return None
def scope_candidates(items,project_id=None,created_from=None,created_before=None):
    lower=_date(created_from) if created_from else None;upper=_date(created_before) if created_before else None
    if created_from and lower is None or created_before and upper is None:raise ValueError('Scope dates require timezone-aware timestamps')
    result=[]
    for item in items:
        if not isinstance(item,dict):continue
        if project_id is not None and item.get('project_id')!=project_id:continue
        if lower is not None or upper is not None:
            stamp=_date(item.get('created_at'))
            if stamp is None or lower is not None and stamp<lower or upper is not None and stamp>=upper:continue
        result.append(dict(item))
    return result
