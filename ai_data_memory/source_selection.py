"""Prefer direct user evidence for factual recall; never infer authoritative links."""
import re
from .relevance import terms, readable_text

_QUERY_FILLER = {'what','was','is','the','for','my','and','it','its','previous','replaced','selected','stated'}

def select_original_statements(question, items):
    # Explanations, recommendations and implementation questions need mixed evidence.
    if re.search(r'\b(why|how|recommend|suggest|implement|explain|summarize)\w*', question, re.I):
        return items
    wanted=set(terms(question))-_QUERY_FILLER
    if len(wanted)<2:
        return items
    direct=[]
    for item in items:
        if not isinstance(item,dict) or item.get('source_kind')!='chat' or item.get('role')!='user' or item.get('answer_eligible') is False:
            continue
        text=readable_text(item.get('text','')).strip()
        # Reports, quoted examples and task instructions do not become decisions
        # merely because they were pasted by a user.
        if len(text)>1200 or re.search(r'(^\s*(?:>|```|\d+[.)])|\b(?:acknowledged|this (?:was|is) the response|response title|send this|ask this|for example|should answer|should be|would be)\b)',text,re.I|re.M):
            continue
        if re.match(r'^(?:what|why|how|where|which|can you|could you|please (?:explain|show|test))\b',text,re.I):
            continue
        coverage=len(wanted.intersection(terms(text)))/len(wanted)
        if coverage>=.65:
            direct.append(item)
    if not direct:
        return items
    # Dates order evidence, not truth: the model must still inspect explicit
    # replacement wording. Keep earlier declarations available for history.
    direct.sort(key=lambda i:str(i.get('created_at') or ''),reverse=True)
    return [dict(i,evidence_selection='relevant_direct_user_statement') for i in direct]
