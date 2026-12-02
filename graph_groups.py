"""Presentation-only grouping. Original graph identities and evidence stay intact."""
import hashlib
from collections import Counter
from run_explorer import STOP
import re

def group_node(key, title, members, kind='knowledge'):
    return dict(id='group:'+hashlib.sha256(key.encode()).hexdigest()[:20],
                title=f'{title} ({len(members)})', type=kind, text='', members=members)

def aggregate(nodes, edges):
    owner={identity:n['id'] for n in nodes for identity in n.get('members',[n['id']])}
    combined={}
    for e in edges:
        a,b=owner.get(e['source']),owner.get(e['target'])
        if not a or not b or a==b:continue
        key=tuple(sorted((a,b)))
        if key not in combined:combined[key]=dict(source=key[0],target=key[1],weight=0,kind=e['kind'],count=0)
        row=combined[key];row['count']+=1
        if e['weight']>=row['weight']:row.update(weight=e['weight'],kind=e['kind'])
    return list(combined.values())

def grouped_view(nodes, edges, scope=None):
    content=[n for n in nodes if n['type']!='project']
    if scope is None:
        projects={n.get('project'):n['title'] for n in nodes if n['type']=='project'}
        buckets={}
        for n in content:buckets.setdefault(n.get('project'),[]).append(n['id'])
        shown=[group_node('project:'+str(p),projects.get(p,'Unassigned'),ids,'project') for p,ids in buckets.items()]
    else:
        allowed=set(scope)
        content=[n for n in content if n['id'] in allowed]
        if len(content)<=12:return content,aggregate(content,edges)
        # Strongest existing similarity first; cap group size for readable drill-down.
        remaining={n['id'] for n in content}; lookup={n['id']:n for n in content}
        links={identity:[] for identity in remaining}
        for e in edges:
            if e['kind']=='similarity' and e['source'] in remaining and e['target'] in remaining:
                links[e['source']].append((e['weight'],e['target']))
                links[e['target']].append((e['weight'],e['source']))
        shown=[]
        while remaining:
            seed=max(sorted(remaining),key=lambda i:sum(w for w,j in links[i] if j in remaining))
            members=[seed];remaining.remove(seed)
            for weight,other in sorted(links[seed],reverse=True):
                if other in remaining and len(members)<12:members.append(other);remaining.remove(other)
            if len(members)==1:shown.append(lookup[seed]);continue
            words=Counter(w for i in members for w in set(re.findall(r'[a-z][a-z-]{3,}',lookup[i]['title'].lower())) if w not in STOP)
            title=' / '.join(w.title() for w,c in words.most_common(2)) or 'Related memories'
            shown.append(group_node('|'.join(sorted(members)),title,members))
    return shown,aggregate(shown,edges)

def edge_style(edge,active=False):
    weight=max(0,min(1,edge.get('weight',0)))
    if edge['kind']=='project':return '#55516f',1.5
    if active:return '#f1d4ff',5.5
    if weight>=.65:return '#e5a0ff',4.8
    if weight>=.35:return '#bd77f0',3.5
    return '#7954a8',2.3
