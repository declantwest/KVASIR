"""Shared citation token spans and source validation; offsets use Python characters."""
import re
_GROUP=re.compile(r'\[\s*S[0-9]+(?:\s*,\s*S[0-9]+)*\s*\]')
_LABEL=re.compile(r'S[0-9]+')
def citation_spans(text):
    for group in _GROUP.finditer(text):
        for token in _LABEL.finditer(group.group()):
            yield token.group(),group.start()+token.start(),group.start()+token.end()
def citation_warnings(text,sources):
    known={s.get('citation_id') for s in sources}
    cited={label for label,_,_ in citation_spans(text)};invalid=cited-known
    result=[]
    if invalid:result.append('The generated answer contains unrecognized citations: '+', '.join(sorted(invalid))+'. Check the original sources.')
    if not cited:result.append('The generated answer supplied no source citations. Treat it as unverified and inspect the sources.')
    return result
