"""Bounded extractive project overview; source reports are not verified facts."""
import re
from contextlib import closing
import sqlite3
from types import SimpleNamespace
from .models import ROOT, confined_path, utc_now
from .search import BASE_SELECT, _result
from .search_filters import eligibility_filters
from .relevance import readable_text

SECTIONS = (
    ('completed', 'Completed work — recorded reports'),
    ('current_decisions', 'Current decisions — recorded user statements'),
    ('unresolved', 'Unresolved issues — recorded reports'),
    ('proposed_next_steps', 'Proposed next steps — requests and suggestions'),
)
OPEN = re.compile(r'\b(pending|unresolved|unfinished|blocked|remaining|remains?|failed|fails|failure|gap|not yet|not implemented|does not work|doesn.t work|error)\b', re.I)
DONE = re.compile(r'\b(implemented|completed|fixed|repaired|delivered|passed|verified|worked|resolved|finished)\b', re.I)
PROPOSE = re.compile(r'\b(recommend|suggest|propos\w*|next steps?|next milestone|we should|i plan|we plan|plan to|would like|add|build|implement)\b', re.I)
DECIDE = re.compile(r'\b(i (?:choose|chose|prefer|want|decided|select)|we (?:choose|chose|decided|selected)|(?:my|our|the) (?:end )?goal is|decision\s*:|correction\s*:|only when i ask|selected .{0,70}\bis\b)', re.I)
QUESTION = re.compile(r'^(?:what|why|how|where|which|when|can you|could you|is there|are there|do you)\b', re.I)
NEGATED = re.compile(r'\b(not|never|hasn.t|haven.t|isn.t|wasn.t|unverified|unperformed)\b.{0,35}\b(implemented|completed|fixed|verified|finished|passed)\b|\b(implemented|completed|fixed|verified|finished)\b.{0,15}\b(not|pending|unverified)\b', re.I)

def classify(fragment, source):
    plain = re.sub(r'[*`#]', '', fragment).strip()
    plain = re.sub(r'^\d+[.)]\s*', '', plain)
    if re.fullmatch(r'(?:I recommend|I suggest) (?:this sequence|this order|these steps|the following)[:.\s0-9]*',plain,re.I):return None
    if source.get('role')=='user' and re.match(r'^(?:I want you to|please|work on)\s+(?:build|add|fix|implement|create|connect|support)\b',plain,re.I):return 'proposed_next_steps'
    if not plain or plain.startswith('Question:'):
        return None
    declaration=source.get('role')=='user' and bool(DECIDE.search(plain))
    if QUESTION.match(plain) and not declaration:return None
    test_data=bool(re.search(r'\b(synthetic|test data|labeled .{0,25}test|not a real project requirement)\b',source.get('text',''),re.I))
    if re.match(r'^(?:please\s+)?(?:build|add|connect|support|implement|create|finish|verify|review|measure|reduce|improve|test|use these)\b',plain,re.I):return 'proposed_next_steps'
    claims = source.get('decisions') or []
    active = [c for c in claims if c.get('active') and c.get('origin') == 'explicit']
    inactive_only = bool(claims) and not any(c.get('active') for c in claims)
    copied = re.search(r'\b(acknowledged|this was the response|response title|send this|for example)\b', plain, re.I)
    if source.get('role') == 'user' and not inactive_only and not copied and not test_data:
        if DECIDE.search(plain) or any(str(c.get('text', '')).strip() in plain for c in active if c.get('text')):
            return 'current_decisions'
    still_open=bool(re.search(r'\b(pending|unresolved|unfinished|blocked|remaining|remains?|failed|fails|not yet|not implemented|does not work)\b',plain,re.I))
    if DONE.search(plain) and not NEGATED.search(plain) and not still_open:return 'completed'
    if OPEN.search(plain):return 'unresolved'
    if PROPOSE.search(plain):return 'proposed_next_steps'
    if DONE.search(plain) and not NEGATED.search(plain):return 'completed'
    return None

class ProjectStatusService:
    """Each entry source_ids contains passage IDs; citations contains S-labels."""
    def __init__(self, database_path=None):
        self.database_path = confined_path(database_path or ROOT / 'data/memory.sqlite')
    def build(self, project_id, *, category='All memories', date_from='', date_to='', cancel_event=None):
        from desktop_search import date_bounds
        if not isinstance(project_id, str) or not project_id.strip():raise ValueError('Select one project before building its status.')
        lower, upper = date_bounds(date_from, date_to)
        filters, params = eligibility_filters(category, lower, upper)
        packet = dict(project_id=project_id, generated_at=utc_now(), sections={k: [] for k, _ in SECTIONS}, sources=[], answer='', warnings=[], cancelled=False)
        def stopped():return cancel_event is not None and cancel_event.is_set()
        def cancelled():
            packet.update(cancelled=True, answer='Project status cancelled. No draft was saved.', sources=[], sections={k: [] for k, _ in SECTIONS});return packet
        if stopped():return cancelled()
        if not self.database_path.is_file():raise FileNotFoundError('The existing KVASIR database was not found.')
        with closing(sqlite3.connect(self.database_path.as_uri() + '?mode=ro', uri=True)) as conn:
            conn.row_factory = sqlite3.Row;conn.execute('BEGIN')
            project = conn.execute('SELECT name FROM projects WHERE id=?', (project_id,)).fetchone()
            if not project:raise ValueError('The selected project is not in the KVASIR store.')
            packet['project_name'] = project['name']
            clauses = ['c.project_id=?', 'h.source_version_id=v.id', "p.role IN ('user','assistant')"] + filters
            base = BASE_SELECT + ' WHERE ' + ' AND '.join(clauses);args = [project_id] + params
            rows = conn.execute(base + ' ORDER BY julianday(p.created_at) DESC,p.id LIMIT 180', args).fetchall()
            words = ('completed', 'implemented', 'fixed', 'pending', 'unresolved', 'recommend', 'next step', 'decided', 'prefer', 'goal is', 'only when')
            rows += conn.execute(base + ' AND (' + ' OR '.join('lower(p.text) LIKE ?' for _ in words) + ') ORDER BY julianday(p.created_at) DESC,p.id LIMIT 140', args + ['%' + word + '%' for word in words]).fetchall()
            seen_rows = set();candidates = []
            for row in rows:
                if stopped():return cancelled()
                if row['id'] not in seen_rows:
                    candidates.append(_result(SimpleNamespace(conn=conn), row));seen_rows.add(row['id'])
        sources = {};seen = set()
        for source in candidates:
            if stopped():return cancelled()
            if re.search(r'Generate \d+ to \d+ hyperpersonalized suggestions',source.get('title',''),re.I):continue
            structured_question=''
            for fragment in re.split(r'\n+|(?<=[.!?])\s+(?=[A-Z*])', readable_text(source.get('text', ''))):
                fragment = fragment.strip()
                evidence_quote = fragment
                if fragment.startswith('Question:'):
                    structured_question=fragment[len('Question:'):].strip()
                    continue
                if fragment.startswith('Answer:') and structured_question:fragment='For '+structured_question+' — '+fragment
                if not fragment or fragment.startswith(('>', '```', '<')) or len(fragment) > 800:continue
                section = classify(fragment, source)
                key = (section, ' '.join(re.sub(r'[*`#]', '', fragment).casefold().split()))
                if section is None or key in seen or len(packet['sections'][section]) >= 4:continue
                identity = source['passage_id']
                if identity not in sources:
                    if len(sources) >= 16:continue
                    sources[identity] = dict(source, citation_id='S' + str(len(sources) + 1));packet['sources'].append(sources[identity])
                label = sources[identity]['citation_id']
                authority = 'user_statement' if source.get('role') == 'user' else ('assistant_suggestion' if section == 'proposed_next_steps' else 'assistant_report')
                if source.get('source_kind') == 'note':authority = 'saved_note_' + authority
                packet['sections'][section].append(dict(evidence_quote=evidence_quote, text=fragment[:480] + ('…' if len(fragment) > 480 else ''), source_ids=[identity], citations=[label], authority=authority, created_at=source.get('created_at'), source_version_id=source.get('source_version_id')))
                seen.add(key)
        caution = 'Extractive status draft from bounded recorded passages. Assistant reports are not independently verified; dated unresolved items may since have changed. User statements are not automatically current decisions. Proposed work is not an approved task.'
        packet['warnings'] = [caution]
        if not candidates:packet['warnings'].append('No recorded passages found in the selected project/date/type scope.')
        lines = ['Project status: ' + packet['project_name'], 'As of ' + packet['generated_at'][:10] + ' (source dates shown below).']
        for key, title in SECTIONS:
            lines += ['', title]
            if not packet['sections'][key]:lines.append('No qualifying recorded evidence found in the selected scope.')
            for entry in packet['sections'][key]:
                from desktop_search import display_date
                date=display_date(entry.get('created_at'))
                actor = {'user_statement': 'User statement', 'assistant_suggestion': 'Assistant suggestion', 'assistant_report': 'Assistant-reported'}.get(entry['authority'], entry['authority'].replace('_', ' '))
                lines.append('- ' + actor + ' (' + date + '): ' + entry['text'] + ' ' + ''.join('[' + label + ']' for label in entry['citations']))
        packet['answer'] = '\n'.join(lines + ['', caution])
        packet['coverage'] = dict(candidate_passages=len(candidates), selected_passages=len(packet['sources']), section_limit=4, method='bounded-extractive-status-v1', scope='selected project/date/type; current source revisions only')
        return packet

    def verify(self, packet):
        """Check citation identity, exact excerpts, roles and revision freshness.

        This verifies attribution, not the truth of assistant reports.
        """
        errors=[]; stale=[]; checked=0
        sources=packet.get('sources',[])
        labels={s.get('citation_id'):s for s in sources}
        if len(labels)!=len(sources):errors.append('Duplicate citation labels.')
        with closing(sqlite3.connect(self.database_path.as_uri()+'?mode=ro',uri=True)) as conn:
            conn.row_factory=sqlite3.Row;conn.execute('BEGIN')
            for source in sources:
                row=conn.execute(BASE_SELECT+' WHERE p.id=?',(source.get('passage_id'),)).fetchone()
                if row is None:
                    errors.append('Missing passage: '+str(source.get('passage_id')));continue
                actual=_result(SimpleNamespace(conn=conn),row)
                fields=('source_id','source_version_id','project_id','role','text','source_uri','created_at')
                if any(source.get(k)!=actual.get(k) for k in fields) or actual['project_id']!=packet.get('project_id'):
                    errors.append('Source identity/content mismatch: '+str(source.get('citation_id')))
                if not actual['current']:stale.append(source.get('citation_id'))
                if source.get('decisions')!=actual.get('decisions'):stale.append(source.get('citation_id'))
                checked+=1
        for section,_ in SECTIONS:
            for entry in packet.get('sections',{}).get(section,[]):
                refs=entry.get('citations',[])
                if not refs or any(label not in labels for label in refs):
                    errors.append('Entry has missing citations.');continue
                if entry.get('source_ids')!=[labels[label]['passage_id'] for label in refs]:errors.append('Entry passage links mismatch.')
                quote=entry.get('evidence_quote',entry.get('text','').removesuffix('…'))
                if not quote or not all(quote in readable_text(labels[label]['text']) for label in refs):errors.append('Excerpt not supported by cited passage.')
                if section=='current_decisions' and any(labels[label].get('role')!='user' for label in refs):errors.append('Assistant text promoted to user decision.')
                if classify(entry.get('text',''),labels[refs[0]])!=section:errors.append('Entry category mismatch.')
                if entry.get('text','') not in packet.get('answer','') or any('['+label+']' not in packet.get('answer','') for label in refs):errors.append('Rendered answer differs from structured entries.')
        return dict(checked_at=utc_now(),passed=not errors and not stale,errors=errors,stale_citations=sorted(set(stale)),checked_passages=checked,scope='Exact source attribution, category and current revision checks; no independent fact checking or complete project coverage.')
