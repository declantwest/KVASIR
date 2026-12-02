"""Resolve note references to current original chat passages without altering records."""
import sqlite3
from types import SimpleNamespace
from .search import BASE_SELECT, _result, _tokens

def expand_originals(items, database_path, project_id=None, date_from='', date_to=''):
    output=[];seen=set()
    with sqlite3.connect(database_path.as_uri()+'?mode=ro',uri=True) as conn:
        conn.row_factory=sqlite3.Row;conn.execute('BEGIN');db=SimpleNamespace(conn=conn)
        for item in items:
            if not isinstance(item,dict):continue
            expanded=[]
            if item.get('source_kind')=='note' and str(item.get('source_uri','')).startswith('codex-thread:'):
                rows=conn.execute(BASE_SELECT+" WHERE s.uri=? AND s.kind='chat' AND h.source_version_id=v.id LIMIT 200",(item['source_uri'],)).fetchall()
                tokens=set(_tokens(item.get('text','')))
                for row in rows:
                    source=_result(db,row)
                    if source.get('role')!='user' or (project_id and source.get('project_id')!=project_id):continue
                    date=str(source.get('created_at') or '')[:10]
                    if (date_from and date<date_from) or (date_to and date>date_to):continue
                    overlap=tokens.intersection(_tokens(source.get('text','')))
                    if len(overlap)<3:continue
                    source=dict(source,provenance_relation='related_original_candidate',via_note_passage_id=item.get('passage_id'))
                    expanded.append((len(overlap),source))
                expanded=[s for _,s in sorted(expanded,key=lambda pair:pair[0],reverse=True)[:2]]
            for source in (expanded if expanded else [dict(item,authority='saved_note',provenance_relation='saved_note_not_original') if item.get('source_kind')=='note' else item]):
                identity=source.get('passage_id')
                if identity not in seen:output.append(source);seen.add(identity)
    return output
