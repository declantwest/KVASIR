"""Ground references only in the immediately preceding actual browser results."""
import re
from uuid import UUID
from .browser_capture import get_capture
ORDINALS={'first':1,'second':2,'third':3,'fourth':4,'fifth':5,'sixth':6,'seventh':7,'eighth':8,'ninth':9,'tenth':10}
def _clarify(text):return dict(question=None,clarification=text)
def resolve(question,history=None,project_id=None,database_path=None):
 if not isinstance(question,str):return dict(question=None)
 text=question.strip()
 if re.match(r'^/browser(?:\s|$)',text,re.I):return dict(question=None)
 prior=next((entry for entry in reversed(history or []) if isinstance(entry,dict) and entry.get('role')=='assistant'),None);state=prior.get('browser_context') if prior else None
 explicit=bool(re.search(r'\b(?:page|webpage|capture|item|event)\b',text,re.I))
 ordinal=r'(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+(?:st|nd|rd|th))'
 selectors=re.findall(r'\b('+ordinal+r')\s+(?:page|webpage|capture|item|event|result|one)\b',text,re.I)
 selectors+=re.findall(r'\b(?:page|webpage|capture|item|event|result|number)\s*#?\s*(\d+)\b',text,re.I)
 elliptical=re.fullmatch(r'(?:please\s+)?(?:show\s+(?:me\s+)?(?:details?\s+(?:for|of)\s+)?|summari\w*\s+)(?:the\s+)?('+ordinal+r')[?!. ]*',text,re.I)
 if elliptical:selectors.append(elliptical.group(1))
 reference=bool(selectors) or bool(re.search(r'\b(?:that|this|it|those|these)\b',text,re.I))
 temporal=bool(re.fullmatch(r'(?:and\s+)?(?:what|how) about (?:today|tomorrow|next week|this week)[?!. ]*',text,re.I))
 ownership=bool(re.search(r'\b(?:who owns|whose|belongs? to|is (?:that|this|it) mine|my task)\b',text,re.I));assignment=bool(re.search(r'\b(?:which|what) project\b|\b(?:assign|move|put)\b.*\bproject\b',text,re.I));action=bool(re.search(r'\b(?:show|details?|summari\w*|explain|read|tell|what|who|whose|assign|move|put)\b',text,re.I))
 reference=reference or bool(re.search(r'\b(?:page|webpage|capture|item|event|result|number)\s*#?\s*\d+\b',text,re.I))
 if not ((reference and action) or temporal or ((ownership or assignment) and (reference or explicit or re.fullmatch(r'Which project[?.! ]*',text,re.I)))):return dict(question=None)
 if state is None:
  if re.search(r'\b(?:page|webpage|capture|browser result)\b',text,re.I) and reference:return _clarify('Which saved browser result should I use? Run /browser list or give its capture ID.')
  return dict(question=None)
 if not isinstance(state,dict) or type(state.get('version')) is not int or state['version']!=1:return _clarify('The preceding browser result context is unavailable. Run /browser list again.')
 if state.get('project_id')!=project_id:return _clarify('The project scope changed. Run /browser list in the selected project before referring to its pages.')
 values=state.get('capture_ids')
 if not isinstance(values,list) or not 1<=len(values)<=20:return _clarify('There are no usable preceding browser results. Run /browser list first.')
 ids=[]
 try:
  for value in values:
   if not isinstance(value,str) or str(UUID(value))!=value.lower():raise ValueError()
   value=value.lower()
   if value not in ids:ids.append(value)
 except (ValueError,AttributeError):return _clarify('The saved result references are invalid. Run /browser list again.')
 try:
  for value in ids:
   record=get_capture(value,database_path)
   if record.get('capture_id')!=value or project_id is not None and record.get('project_id')!=project_id:raise ValueError()
 except Exception:return _clarify('A preceding capture is unavailable in this scope. Run /browser list again to choose a saved page.')
 if temporal:return _clarify('General page captures cannot check tomorrow or another calendar date automatically. Which saved page contains the date you want to discuss?')
 if ownership:return _clarify('A shared webpage does not establish ownership. Which person or task do you mean, and does the page explicitly identify its owner?')
 if assignment:return _clarify('Which KVASIR project should this use? Choose it explicitly; the webpage does not decide project assignment.')
 matches=selectors;indexes=[]
 for match in matches:
  token=match.lower();index=ORDINALS.get(token)
  if index is None:index=int(re.match(r'\d+',token).group())
  if index not in indexes:indexes.append(index)
 if len(indexes)>1:return _clarify('Please choose one of the preceding saved pages at a time.')
 if indexes:
  index=indexes[0]
  if not 1<=index<=len(ids):return _clarify('The preceding result contains '+str(len(ids))+' saved page(s). Which one should I use?')
  selected=ids[index-1]
 elif len(ids)==1:selected=ids[0]
 else:return _clarify('Which of the '+str(len(ids))+' preceding saved pages do you mean? Give its number or capture ID.')
 command='/browser details '+selected if re.search(r'\bdetails?\b',text,re.I) else '/browser ask '+selected+' '+text
 return dict(question=command,browser_context=dict(version=1,capture_ids=ids,project_id=project_id))
