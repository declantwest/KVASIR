"""Capture observations and text-free durable transport failures.

Each invocation has its own journal file, avoiding shared append races. Events
that never reach the launcher cannot be observed by this system.
"""
import json
import hashlib
from uuid import uuid4

from .models import confined_path, utc_now


def journal_event(event, outcome, *, attempts=1, error_type=None,
                  journal_dir='logs/capture-events'):
    folder = confined_path(journal_dir)
    folder.mkdir(parents=True, exist_ok=True)
    # Restrict identifiers and statuses rather than copying arbitrary payload.
    name = event.get('hook_event_name') if isinstance(event, dict) else None
    row = {'observed_at': utc_now(),
           'event': name if name in {'SessionStart', 'UserPromptSubmit', 'Stop'} else 'invalid',
           'outcome': outcome, 'attempts': attempts, 'error_type': error_type}
    if isinstance(event, dict):
        for key in ('session_id', 'turn_id'):
            value = event.get(key)
            if isinstance(value, str) and value and len(value) <= 200:
                row[key + '_sha256'] = hashlib.sha256(value.encode('utf-8')).hexdigest()
    path = confined_path(folder / (uuid4().hex + '.json'))
    with path.open('x', encoding='utf-8') as handle:
        json.dump(row, handle)
    return row


def capture_health(db, *, recent_limit=20, journal_dir='logs/capture-events'):
    if type(recent_limit) is not int or not 1 <= recent_limit <= 100:
        raise ValueError('recent_limit must be between 1 and 100')
    tables = {r[0] for r in db.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    last = {'prompt': None, 'completed_reply': None, 'retrieval': None}
    checkpoints = {'status': 'not_observed', 'sessions': 0, 'messages': 0,
                   'missing_project_bindings': 0, 'messages_without_session': 0,
                   'sessions_without_indexed_source': 0}
    if 'hook_messages' in tables:
        for role, label in [('user', 'prompt'), ('assistant', 'completed_reply')]:
            last[label] = db.conn.execute('SELECT max(created_at) FROM hook_messages WHERE role=?', (role,)).fetchone()[0]
        checkpoints['messages'] = db.conn.execute('SELECT count(*) FROM hook_messages').fetchone()[0]
    recent = []
    if 'hook_events' in tables:
        row = db.conn.execute("SELECT max(observed_at) FROM hook_events WHERE retrieval=1").fetchone()
        last['retrieval'] = row[0]
        # New observations also capture corrections/retry delivery times.
        for role, label in [('user', 'prompt'), ('assistant', 'completed_reply')]:
            value = db.conn.execute('SELECT max(observed_at) FROM hook_events WHERE role=? AND captured=1', (role,)).fetchone()[0]
            if value:
                last[label] = max(value, last[label] or '')
        recent = [dict(r) for r in db.conn.execute('SELECT observed_at,event,role,captured,retrieval,duplicate,omission FROM hook_events ORDER BY observed_at DESC LIMIT ?', (recent_limit,))]
    if {'hook_sessions', 'hook_messages', 'hook_session_projects'} <= tables:
        checkpoints['sessions'] = db.conn.execute('SELECT count(*) FROM hook_sessions').fetchone()[0]
        checkpoints['missing_project_bindings'] = db.conn.execute('SELECT count(*) FROM hook_sessions s LEFT JOIN hook_session_projects p ON p.session_id=s.session_id WHERE p.session_id IS NULL').fetchone()[0]
        checkpoints['messages_without_session'] = db.conn.execute('SELECT count(*) FROM hook_messages m LEFT JOIN hook_sessions s ON s.session_id=m.session_id WHERE s.session_id IS NULL').fetchone()[0]
        checkpoints['sessions_without_indexed_source'] = db.conn.execute("SELECT count(DISTINCT m.session_id) FROM hook_messages m WHERE NOT EXISTS (SELECT 1 FROM chats c WHERE c.provider='codex-hook' AND c.external_id=m.session_id)").fetchone()[0]
        checkpoints['status'] = 'ok' if not any(checkpoints[k] for k in ('missing_project_bindings', 'messages_without_session', 'sessions_without_indexed_source')) else 'needs_review'
    coverage = {'current_sources': 0, 'partial_sources': 0}
    for row in db.conn.execute('SELECT v.metadata_json FROM source_versions v JOIN source_heads h ON h.source_version_id=v.id'):
        coverage['current_sources'] += 1
        try:
            coverage['partial_sources'] += bool(json.loads(row[0]).get('partial'))
        except (TypeError, ValueError):
            pass
    pending = db.conn.execute("SELECT count(*) FROM knowledge_candidates WHERE status='pending'").fetchone()[0] if 'knowledge_candidates' in tables else 0
    journal = []
    folder = confined_path(journal_dir)
    corrupt = 0
    if folder.exists():
        # Sort filenames by modification time; bound content reads.
        paths = sorted(folder.glob('*.json'), key=lambda p: p.stat().st_mtime, reverse=True)[:recent_limit]
        for path in paths:
            try:
                journal.append(json.loads(path.read_text(encoding='utf-8')))
            except (OSError, ValueError):
                corrupt += 1
    return {'last_successful_prompt_capture': last['prompt'],
            'last_successful_completed_reply_capture': last['completed_reply'],
            'last_retrieval_event': last['retrieval'], 'checkpoint_health': checkpoints,
            'pending_extraction_count': pending, 'partial_source_coverage': coverage,
            'recent_events': recent, 'recent_transport_events': journal,
            'recent_failures': [r for r in journal if r.get('outcome') == 'failed'],
            'recent_retries': [r for r in journal if r.get('attempts', 1) > 1],
            'unreadable_recent_journal_files': corrupt,
            'coverage_limits': ['Failures before the launcher starts are unobservable.',
                'Retrieval timestamps start with hook_events instrumentation; older retrieval events are unknown.',
                'Tools, attachments, prior history and interrupted partial replies are omitted.',
                'Checkpoint consistency cannot establish that every host event was delivered.']}
