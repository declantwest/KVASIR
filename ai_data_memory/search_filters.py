"""Shared desktop eligibility filters, applied before ranking limits."""
from datetime import datetime
CATEGORIES=('All memories','Chats','Saved knowledge')
def eligibility_filters(category='All memories',created_from=None,created_before=None):
    if category not in CATEGORIES:raise ValueError('Choose All memories, Chats, or Saved knowledge')
    clauses,params=[],[]
    if category=='Chats':clauses.append("s.kind='chat'")
    elif category=='Saved knowledge':
        clauses.append("""EXISTS (SELECT 1 FROM knowledge_evidence ke JOIN knowledge_records kr ON kr.id=ke.record_id WHERE ke.passage_id=p.id AND NOT EXISTS (SELECT 1 FROM knowledge_records newer WHERE newer.supersedes_id=kr.id) AND NOT EXISTS (SELECT 1 FROM knowledge_evidence oe JOIN passages op ON op.id=oe.passage_id JOIN source_versions ov ON ov.id=op.source_version_id LEFT JOIN source_heads oh ON oh.source_id=ov.source_id WHERE oe.record_id=kr.id AND (oh.source_version_id IS NULL OR oh.source_version_id<>op.source_version_id)))""")
    for name,value,operator in (('created_from',created_from,'>='),('created_before',created_before,'<')):
        if value is None:continue
        try:
            parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
            if parsed.tzinfo is None:raise ValueError()
        except (ValueError,TypeError,AttributeError):raise ValueError(name+' must be an ISO timestamp with timezone') from None
        clauses.append('julianday(p.created_at) '+operator+' julianday(?)');params.append(value)
    if created_from and created_before and datetime.fromisoformat(created_from.replace('Z','+00:00'))>=datetime.fromisoformat(created_before.replace('Z','+00:00')):raise ValueError('Start date must not follow end date')
    return clauses,params
