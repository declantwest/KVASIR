"""Bounded working context, derived from user turns; never durable evidence."""
from contextlib import closing
from datetime import date, timedelta
import re
import sqlite3
FOLLOWUP=re.compile(r'^(?:why|how|explain(?: (?:that|it))?(?: (?:further|more simply|again|in more detail))?|continue|go on|what did (?:it|that) replace|what (?:about|was) (?:it|that)|tell me more)[?!. ]*$',re.I)
REFERENT=re.compile(r'^(?:(?:can|could) you )?(?:(?:explain|describe|summari[sz]e|show|tell me about|what about)\s+(?:it|that|those|them)\b|(?:how|why)\s+(?:does|did|is|was|would|could)\s+(?:it|that|those|them)\b)',re.I)
def scope_key(scope):
    if isinstance(scope,(tuple,list)) and len(scope)==4:return tuple(v or '' for v in scope)
    scope=scope or {};return tuple(scope.get(k) or '' for k in ('project_id','category','date_from','date_to'))
def bounded_history(history,scope,prior_scope=None,max_turns=8,max_chars=2400):
    if prior_scope is not None and scope_key(prior_scope)!=scope_key(scope):return []
    latest=next((i for i in reversed(history or []) if isinstance(i,dict) and i.get('role')=='assistant'),None)
    stored=latest.get('context_state') if latest else None
    if isinstance(stored,dict) and isinstance(stored.get('scope'),(list,tuple)) and len(stored['scope'])==4 and scope_key(stored['scope'])!=scope_key(scope):return []
    result=[]
    for item in (history or [])[-max_turns:]:
        if not isinstance(item,dict) or item.get('role') not in ('user','assistant') or item.get('answer_eligible') is False:continue
        if isinstance(item.get('scope'),dict) and scope_key(item['scope'])!=scope_key(scope):continue
        if 'project_id' in item and item.get('project_id')!=(scope or {}).get('project_id'):continue
        value=item.get('content',item.get('text',''))
        if not isinstance(value,str) or not value.strip():continue
        result.append(dict(role=item['role'],content=value.strip()[:1000]))
    selected=[];remaining=max_chars
    for item in reversed(result):
        if remaining<=0:break
        selected.append(dict(item,content=item['content'][-remaining:]));remaining-=len(selected[-1]['content'])
    return list(reversed(selected))
EXAMPLE_FOLLOWUP = re.compile(
    r'^\s*(?:(?:can|could|would) you )?(?:give|show) me (?:a |an |some )?(?:\w+ )?examples? (?:of|for) (?:that|this|it)[?!. ]*$',
    re.I,
)
_SOCIAL = re.compile(
    r"^(?:(?:yo|hi|hey|hello|good (?:morning|afternoon|evening))(?:[, ]+kvasir)?[,.! ]*)?"
    r"(?:how(?: is|['’]s|s) it going|how are you(?: doing)?|what(?: is|['’]s|s) up)?[?!. ]*$"
    r"|^(?:(?:thanks|thank you|cheers)(?: (?:so much|a lot|kvasir))?"
    r"(?:[,.! ]+(?:that(?: helps| makes sense| worked)|got it|kvasir))?"
    r"|(?:got it|makes sense|sounds good|goodbye|bye|see you)(?:[, ]+kvasir)?)[?!. ]*$",
    re.I,
)
_ACTIVE_QUESTION = re.compile(
    r"^(?:(?:can|could|would) you )?(?:(?:explain|tell me) (?:why|how)"
    r"|(?:why|how) (?:so|exactly)|what (?:do you mean|makes you say that)|what happens next)[?!. ]*$",
    re.I,
)

_SCOPE_PROJECT = re.compile(
    r'^(?:it (?:should be|was) in|(?:look|search)(?: again)? in|(?:use|in)(?: the)? project)'
    r'\s+(?P<project>.+)$', re.I,
)
_SCOPE_DATE = re.compile(
    r'^(?:(?:the )?date(?: range)? (?:should be|is)|(?:for|on))\s+'
    r'(?P<day>today|yesterday|\d{4}-\d{2}-\d{2})$', re.I,
)

def scope_refinement(question):
    # Recognize an explicit project or calendar-day filter for the previous request.
    parts = re.split(r'\s+(?:and\s+)?(?=(?:the )?date(?: range)? (?:should be|is)\b)',
                     question.strip().rstrip('?.!'), maxsplit=1, flags=re.I)
    if len(parts) == 2 and not _SCOPE_PROJECT.fullmatch(parts[0]):
        parts = [question.strip().rstrip('?.!')]
    project = _SCOPE_PROJECT.fullmatch(parts[0])
    day = _SCOPE_DATE.fullmatch(parts[-1])
    if len(parts) == 2 and not (project and day):
        return None
    if not (project or day):
        return None
    return dict(project=project['project'].strip(' "“”') if project else '',
                day=day['day'].lower() if day else '')

def resolve_scope_refinement(refinement, scope, database_path):
    effective = dict(scope)
    descriptions = []
    project, day = refinement['project'], refinement['day']
    if project:
        from .models import confined_path
        path = confined_path(database_path)
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            matches = conn.execute(
                'SELECT id, name FROM projects WHERE name = ? COLLATE NOCASE ORDER BY id',
                (project,),
            ).fetchall()
        match = matches[0] if len(matches) == 1 else next(
            (row for row in matches if row['id'] == effective['project_id']), None)
        if match is None:
            raise ValueError(f'Could you select the project named {project} in the project filter?')
        effective['project_id'] = match['id']
        descriptions.append(f'in {match["name"]}')
    if day:
        today = date.today()
        try:
            selected = today if day == 'today' else today - timedelta(days=1) if day == 'yesterday' else date.fromisoformat(day)
        except ValueError:
            raise ValueError('Which calendar date should I search? Use YYYY-MM-DD.') from None
        effective.update(date_from=selected.isoformat(), date_to=selected.isoformat())
        descriptions.append(f'on {selected.isoformat()}')
    return effective, ' '.join(descriptions)

_CHECK_IN = re.compile(
    r"^(?:kvasir|(?:hey[, ]+)?(?:kvasir[, ]+)?(?:are you there|you there|can you hear me)"
    r"|(?:what(?: is|['’]s|s) up|how(?: is|['’]s|s) it going|how are you(?: doing)?)[, ]+kvasir)[?!. ]*$",
    re.I,
)

def is_social_turn(question):
    question = question.strip() if isinstance(question, str) else ''
    return bool(question and (_SOCIAL.fullmatch(question) or _CHECK_IN.fullmatch(question)))

def social_reply(question, *, continuing=False):
    """Brief replies for standalone social turns, including while the model loads."""
    if not is_social_turn(question):
        return None
    if re.match(r'^(?:thanks|thank you|cheers)\b', question, re.I):
        return 'Anytime.'
    if re.match(r'^(?:got it|makes sense|sounds good)\b', question, re.I):
        return 'Right then.'
    if re.match(r'^(?:goodbye|bye|see you)\b', question, re.I):
        return 'See you later.'
    if _CHECK_IN.fullmatch(question) or continuing:
        return 'I’m here. Go ahead.'
    return 'Hello. What are we tackling?'

def without_social_exchanges(history):
    """Keep a greeting or acknowledgment from becoming the answer being revised."""
    result = []
    social = False
    for item in history:
        if item['role'] == 'user':
            social = is_social_turn(item['content'])
        if not social:
            result.append(item)
    return result


# These are requests about the active exchange, not archive searches.
_CHAT_REFERENCE = re.compile(
    r'\b(?:in|during|earlier in|so far in) (?:this|our current|the current) (?:chat|conversation|thread)\b'
    r'|\bwhat (?:were|are) we (?:just )?(?:talking about|discussing|working on)\b'
    r'|\bwhat did (?:i|you|we) (?:just|say earlier\b|agree on just now\b)\b'
    r'|^(?:what did i (?:correct|change)|what (?:constraint|requirement) still applies)\b', re.I,
)
_CHAT_REVISION = re.compile(
    r'^(?:(?:please|can you|could you|would you|now|actually)[, ]+)*'
    r'(?:(?:make|rewrite|revise|redo|expand|shorten|simplify|summarize|rephrase|use|try|unpack|elaborate on)'
    r'\s+(?:it|that|this|those|them|the (?:first|second|third|last|previous) (?:one|point|option|answer))\b'
    r'|(?:i meant|i mean|no,? i meant|actually,? i meant)\s+\S'
    r'|(?:say more|and why|again|(?:(?:put|say) (?:it|that) )?in (?:plain|simple) (?:english|terms)'
    r'|(?:a bit )?(?:shorter|simpler|more concise)|(?:give|show) me (?:an|another) example'
    r'|(?:the )?(?:first|second|third|last) (?:one|option|point))[?!. ]*$)', re.I,
)
def is_chat_reference(question):
    return bool(_CHAT_REFERENCE.search(question))

def is_chat_revision(question):
    return bool(_CHAT_REVISION.search(question))

def is_followup(question):
    question = str(question or '').strip()
    return bool(FOLLOWUP.fullmatch(question) or REFERENT.search(question) or EXAMPLE_FOLLOWUP.fullmatch(question)
                or _ACTIVE_QUESTION.fullmatch(question) or is_chat_revision(question) or scope_refinement(question))

def _is_topic_turn(question):
    return not (is_followup(question) or is_chat_reference(question) or is_social_turn(question))
_CONTEXT_MODIFIER=re.compile(r'\b(?:using|based on|according to|in (?:the )?context of)\b.{0,100}\b(?:my|our|we|course|class|notes|project|covered|discussed|learned)\b|\bwhat we (?:covered|discussed|learned|studied)\b',re.I)
def validated_context_state(state,scope,user_requests=None):
    if not isinstance(state,dict) or state.get('version')!=1 or state.get('route') not in ('memory','general','hybrid'):return None
    if not isinstance(state.get('scope'),(tuple,list)) or len(state['scope'])!=4 or scope_key(state['scope'])!=scope_key(scope):return None
    topic=state.get('topic_user');modifier=state.get('context_user','')
    if not isinstance(topic,str) or not topic.strip() or len(topic)>1000 or not _is_topic_turn(topic):return None
    if not isinstance(modifier,str) or len(modifier)>1000:return None
    topic=topic.strip();modifier=modifier.strip()
    if user_requests is not None:
        known={str(x).strip() for x in user_requests if isinstance(x,str)}
        if topic not in known or modifier and modifier not in known:return None
    return dict(version=1,topic_user=topic,context_user=modifier,route=state['route'],scope=list(scope_key(scope)))
def _latest_state(history,scope,prior_scope=None):
    if prior_scope is not None and scope_key(prior_scope)!=scope_key(scope):return None
    known=[i['content'] for i in bounded_history(history,scope,prior_scope) if i['role']=='user']
    for item in reversed((history or [])[-8:]):
        if not isinstance(item,dict):continue
        if 'project_id' in item and item['project_id']!=(scope or {}).get('project_id'):continue
        if isinstance(item.get('scope'),dict) and scope_key(item['scope'])!=scope_key(scope):continue
        if item.get('role') == 'user' and _is_topic_turn(item.get('content', item.get('text', ''))):
            return None
        if item.get('role') == 'assistant':
            state = validated_context_state(item.get('context_state'), scope, user_requests=known)
            if state is not None:
                return state
    return None
def _context_query(topic,modifier,question):
    parts=list(dict.fromkeys(x for x in (topic,modifier) if x))
    if not parts:return question
    budget=max(0,1599-len(question)-(len(parts)-1));each=budget//len(parts)
    prefix='\n'.join(x[:each] for x in parts);return prefix+'\n'+question if prefix.strip() else question
def make_context_state(question,route,scope,working):
    route=route.get('route') if isinstance(route,dict) else route
    if route not in ('memory','general','hybrid') or working.get('needs_clarification'):return None
    question=str(question or '').strip()
    if is_social_turn(question) or is_chat_reference(question):
        topic = working.get('prior_user', '')
        modifier = working.get('context_user', '')
        route = working.get('prior_route') or route
    elif not working.get('followup'):topic=question;modifier=''
    else:
        topic=working.get('prior_user','');modifier=working.get('context_user','')
        if (route=='hybrid' and _CONTEXT_MODIFIER.search(question)) or (route=='general' and is_chat_revision(question) and re.search(r'\bi mean(?:t)?\b',question,re.I)):modifier=question
    return validated_context_state(dict(version=1,topic_user=topic,context_user=modifier,route=route,scope=list(scope_key(scope))),scope)
def working_context(question,history=None,scope=None,prior_scope=None,prior_state=None):
    context=bounded_history(history,scope,prior_scope)
    state=None if not history or prior_scope is not None and scope_key(prior_scope)!=scope_key(scope) else validated_context_state(prior_state,scope)
    state=state or _latest_state(history,scope,prior_scope)
    if not context:state=None
    prior_user=next((x['content'] for x in reversed(context) if x['role']=='user' and _is_topic_turn(x['content'])),'')
    question=str(question or '').strip();followup=is_followup(question);modifier=''
    if (followup or is_chat_reference(question) or is_social_turn(question)) and state:prior_user=state['topic_user'];modifier=state.get('context_user','')
    query=_context_query(prior_user,modifier,question) if followup and prior_user else question
    return dict(history=context,prior_user=prior_user,context_user=modifier,prior_route=state.get('route') if state else None,followup=followup,query=query,needs_clarification=bool(followup and not prior_user),scope=scope_key(scope),policy='Working context only; not independent evidence and not saved as durable facts.')
