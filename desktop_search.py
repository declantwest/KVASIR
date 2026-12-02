"""Desktop search adapter: local calendar filters and literal result excerpts."""
from datetime import date,datetime,time,timedelta,timezone
import re
from ai_data_memory.search import _tokens
from ai_data_memory.local_search import search_local

def query_terms(query):return _tokens(query)

def highlight_spans(text,query):
    words=query_terms(query)
    if not words:return []
    pattern=re.compile(r'(?<!\w)(?:'+'|'.join(re.escape(w) for w in sorted(words,key=len,reverse=True))+r')(?!\w)',re.IGNORECASE)
    return [(m.start(),m.end()) for m in pattern.finditer(text)]

def excerpt(text,query,max_chars=240):
    if type(max_chars) is not int or max_chars<20:raise ValueError('Excerpt length must be at least 20')
    text=' '.join(text.split());spans=highlight_spans(text,query)
    start=max(0,spans[0][0]-60) if spans else 0
    if start:
        boundary=text.find(' ',start,min(len(text),start+25))
        if boundary>=0:start=boundary+1
    room=max_chars-(1 if start else 0);end=min(len(text),start+room)
    if end<len(text):end=max(start,end-1)
    return ('…' if start else '')+text[start:end]+('…' if end<len(text) else '')

def date_bounds(date_from='',date_to=''):
    """Inclusive local days; Windows OS supplies local timezone and DST."""
    values=[]
    for label,value in (('From',date_from),('To',date_to)):
        if not isinstance(value,str):raise ValueError(label+' date must use YYYY-MM-DD')
        value=value.strip()
        if not value:values.append(None);continue
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):raise ValueError(label+' date must use YYYY-MM-DD')
        try:values.append(date.fromisoformat(value))
        except ValueError:raise ValueError(label+' date must be a real calendar date') from None
    first,last=values
    if first and last and first>last:raise ValueError('From date must be on or before To date')
    def utc_midnight(day):return datetime.combine(day,time.min).astimezone(timezone.utc).isoformat()
    try:return (utc_midnight(first) if first else None,utc_midnight(last+timedelta(days=1)) if last else None)
    except (OverflowError,OSError,ValueError):raise ValueError('Date is outside the supported local calendar range') from None

def search_desktop(query,database_path,*,project_id=None,category='All memories',date_from='',date_to='',mode=None,limit=50):
    if type(limit) is not int or not 1<=limit<=50:raise ValueError('limit must be between 1 and 50')
    created_from,created_before=date_bounds(date_from,date_to)
    from ai_data_memory.relevance import rank_results,readable_text
    candidate_limit=min(50,max(30,limit*3))
    packet=search_local(query,database_path,project_id=project_id,category=category,created_from=created_from,created_before=created_before,mode=mode,limit=candidate_limit)
    from ai_data_memory.evidence_selection import scope_candidates
    candidates=scope_candidates(packet.get('results',[]),project_id,created_from,created_before)
    packet['results'],packet['ranking']=rank_results(query,candidates,limit,mode=mode)
    packet['filters']={'category':category,'date_from':date_from.strip(),'date_to':date_to.strip(),'date_timezone':'local'}
    packet['result_limit']=limit
    for item in packet.get('results',[]):
        item['excerpt']=excerpt(readable_text(item['text']),query);item['match_spans']=highlight_spans(item['excerpt'],query)
    return packet


def display_date(value):
    """Display the same local calendar date used by the date filters."""
    if not value:return 'Date unavailable'
    try:
        parsed=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if parsed.tzinfo is not None:parsed=parsed.astimezone()
        return parsed.date().isoformat()
    except (ValueError,TypeError,OverflowError,OSError):return 'Date unavailable'
