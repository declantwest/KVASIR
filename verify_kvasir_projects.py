"""Audit every project/mode using the real desktop filter, without opening a window."""
import json
from collections import Counter
from datetime import datetime, timezone
from unittest.mock import Mock

from kvasir_desktop import App
from run_explorer import ROOT, connect, graph, detail


def main():
    reports = []
    with connect(ROOT/'data/memory.sqlite') as db:
        data = graph(db)
        app = App.__new__(App)
        app.data = data
        app.positions = {}
        app.results = Mock()
        app.fit = Mock()
        app.draw = Mock()
        app.project = Mock()
        app.mode = Mock()
        app.query = Mock()
        projects = [('All projects', None)] + [(n['title'], n['project']) for n in data['nodes'] if n['type']=='project'] + [('Unassigned', None)]
        all_ids = {n['id'] for n in data['nodes']}
        assert len(all_ids) == len(data['nodes'])
        stale = {row[0] for row in db.execute('''SELECT DISTINCT e.record_id
            FROM knowledge_evidence e JOIN passages p ON p.id=e.passage_id
            JOIN source_versions v ON v.id=p.source_version_id
            LEFT JOIN source_heads h ON h.source_id=v.source_id
            WHERE h.source_version_id IS NULL OR h.source_version_id<>p.source_version_id''')}
        assert not any('knowledge:'+key in all_ids for key in stale)
        for node in data['nodes']:
            assert detail(db, node['id']) is not None
        for name, project_id in projects:
            # Unassigned is audited as a separate data bucket, not a UI selector.
            if name == 'Unassigned':
                app.data = dict(data, nodes=[n for n in data['nodes'] if n.get('project') is None])
            else:
                app.data = data
            app.project.get.return_value = name
            modes = []
            for mode in ['All memories', 'Saved knowledge', 'Chats']:
                app.mode.get.return_value = mode
                app.query.get.return_value = ''
                app.filter()
                ids = [n['id'] for n in app.nodes]
                assert len(ids) == len(set(ids)), (name, mode, 'duplicate identities')
                labels = Counter((n['type'], ' '.join(n['title'].casefold().split())) for n in app.nodes)
                duplicates = [key for key, count in labels.items() if count>1]
                assert not duplicates, (name, mode, duplicates)
                assert {n['id'] for n in app.matches} == set(ids)
                if project_id:
                    assert all(n['project']==project_id for n in app.nodes)
                edges = [(e['source'], e['target'], e['kind']) for e in app.edges]
                assert len(edges)==len(set(edges))
                assert all(a in ids and b in ids for a,b,_ in edges)
                modes.append(dict(mode=mode, counts=dict(Counter(n['type'] for n in app.nodes)), duplicate_entries=0))
                for query in ['lesson', 'memory', 'source', 'vector']:
                    app.query.get.return_value = query
                    app.filter(reset=False)
                    assert all(n['id'] in ids and query in (n['title']+' '+n.get('text','')).casefold() for n in app.matches)
                    assert len(app.matches)==len({n['id'] for n in app.matches})
            reports.append(dict(project=name, modes=modes))
        for node in data['nodes']:
            neighbors = [e['target'] if e['source']==node['id'] else e['source'] for e in data['edges'] if node['id'] in (e['source'],e['target'])]
            assert all(key in all_ids for key in neighbors)
        report = dict(passed=True, checked_at=datetime.now(timezone.utc).isoformat(),
            scope='Live database; real desktop project/type/search filters; shared browser graph; detail resolution and connection integrity. No visual UI inspection.',
            hidden_historical_notes=len(stale), projects=reports)
    (ROOT/'data/kvasir-project-audit.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report))


if __name__=='__main__':
    main()
