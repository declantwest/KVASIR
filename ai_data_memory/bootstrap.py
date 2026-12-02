"""Small real starter corpus, reviewed 2026-11-02; never synthetic test facts.

Rerunning is idempotent and never refreshes verification dates automatically.
No historical chat discovery or network access occurs here.
"""
from .catalog import generate_catalog
from .importer import import_payload
from .models import DecisionInput, stable_id, utc_now

REVIEWED_AT = '2026-11-02T22:41:59+00:00'
REVIEW_UNTIL = '2027-02-01T00:00:00+00:00'
REFERENCES = (
    ('cython-build', 'Cython compilation',
     'Cython converts .pyx or compatible .py source into C, then a C compiler builds a Python extension. On Windows the extension is a .pyd file. SQLite queries already execute in native SQLite; this project uses Cython for text preprocessing.',
     'https://docs.cython.org/en/stable/src/quickstart/build.html',
     'Official Cython build documentation, lines 15-19: two compilation stages and Windows .pyd output. SQLite-specific project scope is an implementation observation; only the Cython compilation claim is independently checked.',
     'Cython uses two compilation stages: Python/Cython source to C, then C to an importable extension; Windows uses .pyd.'),
    ('mcp-stdio', 'MCP stdio transport',
     'In MCP protocol revision 2025-11-25, a stdio client launches the server as a subprocess. Messages are newline-delimited JSON-RPC over stdin and stdout. Logging belongs on stderr; stdout must contain protocol messages only.',
     'https://modelcontextprotocol.io/specification/2025-11-25/basic/transports',
     'Official MCP 2025-11-25 transport specification, stdio section, lines 36-44, reviewed directly during this build.',
     'MCP 2025-11-25 stdio uses subprocess stdin/stdout with newline-delimited JSON-RPC and reserves stdout for protocol messages.'),
    ('codex-local-mcp', 'Codex project-scoped MCP configuration',
     'Codex supports project-scoped .codex/config.toml configuration. An MCP stdio server entry declares a command and can specify args, env, and cwd. A file existing on disk does not prove a particular chat has loaded the server.',
     'https://learn.chatgpt.com/docs/extend/mcp',
     'Official OpenAI documentation, Configure with config.toml and STDIO servers, lines 1118-1129, reviewed directly during this build. Connection-state qualification is an implementation boundary.',
     'Codex documents project-scoped .codex/config.toml and stdio command, args, env, and cwd options.'),
)


def bootstrap(db):
    project_id = stable_id('project', 'AI_Data_Memory')
    now = utc_now()
    with db.transaction() as conn:
        conn.execute('INSERT OR IGNORE INTO projects VALUES (?,?,?,?,?)',
                     (project_id, 'AI_Data_Memory', 'Local evidence-linked assistant memory', now, now))
    reports = []
    for key, title, text, uri, evidence, checked_claim in REFERENCES:
        report = import_payload(db, {'external_id': key, 'provider': 'reviewed-reference',
                                     'project_id': project_id, 'title': title, 'source_uri': uri,
                                     'messages': [{'role': 'assistant', 'text': text}],
                                     'metadata': {'reference_note': True, 'reviewed_at': REVIEWED_AT,
                                                  'reviewer': 'assistant; primary documentation inspected during build'}},
                                provider='reviewed-reference', source_uri=uri)
        reports.append(report)
        # Resolve from the stable chat identity rather than report serialization.
        chat_id = stable_id('chat', 'reviewed-reference', key)
        row = db.conn.execute('''SELECT p.id,p.source_version_id,s.id AS source_id FROM passages p
            JOIN source_versions v ON v.id=p.source_version_id JOIN sources s ON s.id=v.source_id
            JOIN source_heads h ON h.source_version_id=v.id WHERE s.chat_id=? ORDER BY p.ordinal LIMIT 1''',
                              (chat_id,)).fetchone()
        record = DecisionInput(checked_claim, row['source_version_id'], row['id'], origin='inferred',
                               verification='fact_checked', evidence=evidence + ' URL: ' + uri,
                               verified_at=REVIEWED_AT, valid_until=REVIEW_UNTIL)
        with db.transaction() as conn:
            conn.execute("UPDATE sources SET kind='web' WHERE id=?", (row['source_id'],))
            conn.execute('''INSERT OR IGNORE INTO decisions
                (id,source_version_id,passage_id,project_id,text,origin,verification,evidence,verified_at,valid_until,created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                         (stable_id('reviewed_claim', key, REVIEWED_AT), record.source_version_id,
                          record.passage_id, project_id, record.text, record.origin, record.verification,
                          record.evidence, record.verified_at, record.valid_until, REVIEWED_AT))
    catalog = generate_catalog(db)
    return {'reference_notes': len(reports), 'user_decisions': 0, 'project_id': project_id, 'catalog': catalog,
            'reviewed_at': REVIEWED_AT, 'review_until': REVIEW_UNTIL}
