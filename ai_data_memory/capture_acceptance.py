"""Read-only verification of a user-observed prompt/reply capture pair."""
import hashlib
import json
from datetime import datetime

from .models import confined_path, stable_id, utc_now, validate_date


def verify_capture(conn, request, *, journal_dir='logs/capture-events'):
    """Match exact observed text, session, project, source and indexed roles.

    This verifies storage of an observed pair, never answer quality or delivery
    of every host event. Callers must attest that the session was freshly opened.
    """
    for key in ('session_id', 'project_id', 'prompt', 'reply', 'started_after'):
        if not isinstance(request.get(key), str) or not request[key].strip():
            raise ValueError(key + ' is required')
    validate_date(request['started_after'])
    session, project = request['session_id'], request['project_id']
    checks = {}
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    required = {'hook_sessions', 'hook_session_projects', 'hook_messages'}
    checks['capture_tables_present'] = required <= tables
    row = conn.execute('SELECT started_at FROM hook_sessions WHERE session_id=?', (session,)).fetchone() if checks['capture_tables_present'] else None
    checks['session_present'] = row is not None
    checks['session_started_after_boundary'] = bool(row and datetime.fromisoformat(row[0]) >= datetime.fromisoformat(request['started_after'].replace('Z', '+00:00')))
    binding = conn.execute('SELECT project_id FROM hook_session_projects WHERE session_id=?', (session,)).fetchone() if row else None
    checks['correct_project_binding'] = bool(binding and binding[0] == project)
    messages = [dict(r) for r in conn.execute('SELECT * FROM hook_messages WHERE session_id=? ORDER BY ordinal', (session,))] if row else []
    pairs = []
    for index, message in enumerate(messages):
        if message['role'] != 'user' or message['text'] != request['prompt']:
            continue
        if request.get('turn_id') and message['turn_id'] != request['turn_id']:
            continue
        # A reply from a later user turn must not accidentally pass this test.
        for reply in messages[index + 1:]:
            if reply['role'] == 'user':
                break
            if (reply['role'] == 'assistant' and reply['turn_id'] == message['turn_id']
                    and reply['text'] == request['reply']):
                pairs.append((message, reply))
    checks['exact_prompt_reply_pair'] = len(pairs) == 1
    checks['unambiguous_pair'] = len(pairs) <= 1
    source = conn.execute('''SELECT s.id,s.uri,v.id version_id,v.content,c.project_id
        FROM chats c JOIN sources s ON s.chat_id=c.id
        JOIN source_heads h ON h.source_id=s.id
        JOIN source_versions v ON v.id=h.source_version_id
        WHERE c.provider='codex-hook' AND c.external_id=?''', (session,)).fetchone()
    checks['correct_current_source'] = bool(source and source['uri'] == 'codex-thread:' + session and source['project_id'] == project)
    source_messages = []
    if source:
        try:
            source_messages = json.loads(source['content']).get('messages', [])
        except (TypeError, ValueError):
            pass
    checks['exact_pair_in_current_source'] = bool(len(pairs) == 1 and all(any(
        m.get('id') == stable_id('hook-message', session, original['turn_id'], original['role'])
        and m.get('role') == original['role'] and m.get('text') == original['text']
        for m in source_messages) for original in pairs[0]))
    indexed = []
    if source and len(pairs) == 1:
        for original in pairs[0]:
            message_id = stable_id('hook-message', session, original['turn_id'], original['role'])
            indexed.append(any(json.loads(p['locator']).get('message_id') == message_id
                for p in conn.execute('SELECT locator FROM passages WHERE source_version_id=? AND role=?', (source['version_id'], original['role']))))
    checks['both_roles_indexed'] = len(indexed) == 2 and all(indexed)
    digest = hashlib.sha256(session.encode()).hexdigest()
    folder = confined_path(journal_dir)
    observations, unreadable = [], 0
    paths = list(folder.glob('*.json')) if folder.exists() else []
    for path in paths:
        try:
            event = json.loads(path.read_text(encoding='utf-8'))
            if event.get('session_id_sha256') == digest:
                observations.append(event)
        except (OSError, ValueError):
            unreadable += 1
    observations.sort(key=lambda r: r.get('observed_at', ''))
    return {'created_at': utc_now(), 'status': 'observed_pair_verified' if all(checks.values()) else 'needs_review',
        'checks': checks, 'session_id': session, 'project_id': project,
        'source_id': source['id'] if source else None, 'source_version_id': source['version_id'] if source else None,
        'prompt_sha256': hashlib.sha256(request['prompt'].encode()).hexdigest(),
        'reply_sha256': hashlib.sha256(request['reply'].encode()).hexdigest(),
        'fresh_chat_user_attested': request.get('fresh_chat_user_attested') is True,
        'fresh_chat_acceptance': 'passed' if all(checks.values()) and request.get('fresh_chat_user_attested') is True else 'pending',
        'transport': {'session_event_count': len(observations),
            'failures': [r for r in observations if r.get('outcome') == 'failed'],
            'retries': [r for r in observations if r.get('attempts', 1) > 1],
            'unreadable_journal_files': unreadable},
        'answer_quality_improvement': 'not_measured',
        'limits': ['Missing storage is a capture discrepancy to investigate, not proof that the topic was never discussed.',
            'Host events that never reach the launcher are unobservable.',
            'Fresh-chat status requires user attestation; timestamps alone do not establish it.',
            'This checks one observed pair, not every event or whether memory improved the answer.']}
