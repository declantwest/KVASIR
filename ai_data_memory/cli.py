"""Small command-line interface; all persistent paths are confined by storage."""
import argparse
import json
import sqlite3
import sys

from .database import Database, DEFAULT_DATABASE
from .models import ROOT


def main(argv=None):
    parser = argparse.ArgumentParser(description='Local evidence-linked AI memory')
    parser.add_argument('--db', default=DEFAULT_DATABASE, help='Database path inside AI_Data_Memory')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('init')
    commands.add_parser('status')
    imp = commands.add_parser('import')
    imp.add_argument('path', help='JSON export placed inside this folder')
    imp.add_argument('--provider', default='export')
    commands.add_parser('catalog')
    commands.add_parser('bootstrap', help='Load three reviewed reference notes, without importing old chats')
    save = commands.add_parser('save')
    save.add_argument('path', help='JSON save_memory arguments, inside this folder')
    begin = commands.add_parser('begin')
    begin.add_argument('query')
    begin.add_argument('--project')
    begin.add_argument('--max-age-days', type=int, default=90)
    begin.add_argument('--changing-topic', action='store_true')
    begin.add_argument('--expand-evidence', action='store_true',
                       help='Expand support and search original passages; matches still require answer review')
    evidence = commands.add_parser('evidence', help='Retrieve expanded evidence with passage fallback and explicit coverage limits')
    evidence.add_argument('query')
    evidence.add_argument('--project')
    evidence.add_argument('--limit', type=int, default=8)
    evidence.add_argument('--max-context-chars', type=int, default=12000)
    evidence.add_argument('--max-age-days', type=int, default=90)
    evidence.add_argument('--changing-topic', action='store_true')
    evidence.add_argument('--required-claim', action='append', dest='required_claims',
                          help='Optional exact-text coverage checklist; does not establish semantic entailment')
    commands.add_parser('evaluate', help='Run isolated synthetic evaluation and recovery checks')
    knowledge = commands.add_parser('knowledge', help='Search compact evidence-linked knowledge records')
    knowledge.add_argument('query')
    knowledge.add_argument('--project')
    knowledge.add_argument('--limit', type=int, default=8)
    knowledge.add_argument('--history', action='store_true')
    knowledge.add_argument('--max-context-chars', type=int, default=6000)
    record = commands.add_parser('record', help='Progressively read a record, passages, or conversation')
    record.add_argument('id')
    record.add_argument('--level', choices=('record', 'passages', 'conversation'), default='record')
    record.add_argument('--max-chars', type=int, default=6000)
    record.add_argument('--offset', type=int, default=0)
    write_record = commands.add_parser('save-record', help='Save deliberate knowledge extraction from JSON')
    write_record.add_argument('path')
    brief = commands.add_parser('brief', help='Read a source-backed project brief')
    brief.add_argument('project')
    brief.add_argument('--max-chars',type=int,default=6000)
    context = commands.add_parser('working-context', help='Read task context and original evidence')
    context.add_argument('query')
    context.add_argument('--project')
    context.add_argument('--max-context-chars',type=int,default=6000)
    commands.add_parser('review', help='Report stale, conflicting, and unresolved knowledge')
    candidates = commands.add_parser('review-candidates', help='Inspect a bounded queue with exact source context and related records')
    candidates.add_argument('--project')
    candidates.add_argument('--limit', type=int, default=20)
    candidates.add_argument('--include-deferred', action='store_true')
    candidate_action = commands.add_parser('review-candidate', help='Apply a deliberate audited review action from JSON inside this folder')
    candidate_action.add_argument('path')
    maintain = commands.add_parser('maintain', help='Queue incremental evidence candidates for deliberate review')
    maintain.add_argument('--project')
    maintain.add_argument('--limit', type=int, default=100)
    benchmark = commands.add_parser('evaluate-knowledge', help='Evaluate real project questions against source-linked answers')
    benchmark.add_argument('--output', help='Optional report JSON path inside this project')
    commands.add_parser('seed-knowledge', help='Save curated exact excerpts from imported project evidence')
    backup = commands.add_parser('backup')
    backup.add_argument('--destination')
    restore = commands.add_parser('restore')
    restore.add_argument('backup_path')
    restore.add_argument('destination')
    restore.add_argument('--overwrite', action='store_true')
    graph = commands.add_parser('map')
    graph.add_argument('--project')
    search = commands.add_parser('search')
    search.add_argument('query')
    search.add_argument('--project')
    search.add_argument('--limit', type=int, default=8)
    search.add_argument('--history', action='store_true')
    search.add_argument('--verified-only', action='store_true')
    read = commands.add_parser('read')
    read.add_argument('id')
    commands.add_parser('serve')
    from .mcp_server import CONCEPT_TOOLS
    concept = commands.add_parser('concept', help='Shared concept tool; arguments supplied as confined JSON')
    concept.add_argument('action', choices=[t[0] for t in CONCEPT_TOOLS])
    concept.add_argument('path', help='JSON arguments inside AI_Data_Memory')
    for command in (begin,evidence):
        command.add_argument('--related', action=argparse.BooleanOptionalAction, default=None,
                             help='Include related project examples; otherwise follow project policy')
    for command in (begin,evidence,search):
        command.add_argument('--mode',choices=('keyword','vector','hybrid'),default=None)
    from .mcp_server import _AI_TOOLS
    ai = commands.add_parser('ai', help='Provider connections and sourced agent workflow; JSON arguments stay inside this installation')
    ai.add_argument('action', choices=[t[0] for t in _AI_TOOLS])
    ai.add_argument('path', help='JSON arguments inside AI_Data_Memory')
    from .mcp_server import _AGENT_TOOLS
    agent = commands.add_parser('agent', help='Persistent agent profiles, checkpoints and reconstructed resume')
    agent.add_argument('action', choices=[t[0] for t in _AGENT_TOOLS])
    agent.add_argument('path', help='JSON arguments inside AI_Data_Memory')
    args = parser.parse_args(argv)
    try:
        if args.command == 'restore':
            from .backup import restore_backup
            print(json.dumps(restore_backup(args.backup_path, args.destination, overwrite=args.overwrite), indent=2))
            return
        if args.command == 'evaluate':
            from .evaluation import run_evaluation
            result = run_evaluation()
            print(json.dumps(result, ensure_ascii=False, indent=2))
            if result.get('status') not in ('passed', 'pass', 'ok'):
                raise SystemExit(1)
            return
        with Database(args.db) as db:
            if args.command == 'init':
                result = {'status': 'initialized', 'root': str(ROOT), 'database': str(db.path), **db.integrity_check()}
            elif args.command == 'status':
                from .textops import ACCELERATED
                from .capture_health import capture_health
                tables = ('projects', 'chats', 'source_versions', 'passages', 'catalogs', 'decisions', 'import_runs',
                          'automatic_memories', 'automatic_memory_versions', 'concepts', 'concept_assignments')
                result = {'root': str(ROOT), 'database': str(db.path), 'cython_active': ACCELERATED,
                          'counts': {name: db.conn.execute('SELECT count(*) FROM ' + name).fetchone()[0] for name in tables},
                          **db.integrity_check()}
                result['capture_health'] = capture_health(db)
            elif args.command == 'import':
                from .importer import import_file
                from .catalog import generate_catalog
                result = import_file(db, args.path, provider=args.provider)
                result['catalog'] = generate_catalog(db)
            elif args.command == 'catalog':
                from .catalog import generate_catalog
                result = generate_catalog(db)
            elif args.command == 'bootstrap':
                from .bootstrap import bootstrap
                result = bootstrap(db)
            elif args.command == 'save':
                from .models import confined_path
                from .service import save_memory
                payload = json.loads(confined_path(args.path).read_text(encoding='utf-8-sig'))
                if not isinstance(payload, dict):
                    raise ValueError('Save arguments must be a JSON object')
                result = save_memory(db, **payload)
            elif args.command == 'begin':
                from .workflow import begin_task
                result = begin_task(db, args.query, project_id=args.project,
                                    max_age_days=args.max_age_days, changing_topic=args.changing_topic,
                                    expand_evidence=args.expand_evidence, include_related=args.related, mode=args.mode)
            elif args.command == 'evidence':
                from .evidence import resolve_evidence
                result = resolve_evidence(db, args.query, project_id=args.project, limit=args.limit,
                                          max_context_chars=args.max_context_chars,
                                          max_age_days=args.max_age_days, changing_topic=args.changing_topic,
                                          required_claims=args.required_claims, include_related=args.related, mode=args.mode)
            elif args.command == 'concept':
                from .models import confined_path
                from .mcp_server import FUNCTIONS, _validate_arguments
                payload = json.loads(confined_path(args.path).read_text(encoding='utf-8-sig'))
                _validate_arguments(args.action, payload)
                result = FUNCTIONS[args.action](db, **payload)
            elif args.command in ('ai','agent'):
                from .models import confined_path
                from .mcp_server import FUNCTIONS, _validate_arguments
                payload=json.loads(confined_path(args.path).read_text(encoding='utf-8-sig'))
                _validate_arguments(args.action,payload)
                result=FUNCTIONS[args.action](db,**payload)
            elif args.command == 'knowledge':
                from .knowledge_search import search_knowledge
                result = search_knowledge(db, args.query, project_id=args.project, limit=args.limit,
                                          include_history=args.history, max_context_chars=args.max_context_chars)
            elif args.command == 'record':
                from .knowledge_search import read_knowledge
                result = read_knowledge(db, args.id, level=args.level, max_chars=args.max_chars, offset=args.offset)
            elif args.command == 'save-record':
                from .models import confined_path
                from .knowledge import save_knowledge
                payload = json.loads(confined_path(args.path).read_text(encoding='utf-8-sig'))
                if not isinstance(payload, dict):
                    raise ValueError('Record arguments must be a JSON object')
                result = save_knowledge(db, **payload)
            elif args.command == 'brief':
                from .working_memory_brief import get_project_brief
                result=get_project_brief(db,args.project,max_chars=args.max_chars)
            elif args.command == 'working-context':
                from .working_memory_context import build_task_context
                result=build_task_context(db,args.query,args.project,max_context_chars=args.max_context_chars)
            elif args.command == 'review':
                from .maintenance import review_knowledge
                result = review_knowledge(db)
            elif args.command == 'review-candidates':
                from .candidate_review import list_review_candidates
                result = list_review_candidates(db, project_id=args.project, limit=args.limit,
                                                include_deferred=args.include_deferred)
            elif args.command == 'review-candidate':
                from .candidate_review import review_candidate
                from .models import confined_path
                payload = json.loads(confined_path(args.path).read_text(encoding='utf-8-sig'))
                if not isinstance(payload, dict):
                    raise ValueError('Review action must be a JSON object')
                result = review_candidate(db, **payload)
            elif args.command == 'maintain':
                from .maintenance import maintain_knowledge
                result = maintain_knowledge(db, project_id=args.project, limit=args.limit)
            elif args.command == 'evaluate-knowledge':
                from .knowledge_evaluation import run_knowledge_evaluation
                from .models import confined_path
                result = run_knowledge_evaluation(db)
                if args.output:
                    path = confined_path(args.output)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
            elif args.command == 'seed-knowledge':
                from .knowledge_evaluation import seed_reviewed_records
                result = seed_reviewed_records(db)
            elif args.command == 'backup':
                from .backup import create_backup
                result = create_backup(db, destination=args.destination)
            elif args.command == 'map':
                from .catalog import get_map
                result = get_map(db, args.project)
            elif args.command == 'search':
                from .search import search_memory
                result = search_memory(db, args.query, project_id=args.project, limit=args.limit,
                                       include_history=args.history, verified_only=args.verified_only, mode=args.mode)
            elif args.command == 'read':
                from .search import read_source
                result = read_source(db, args.id)
            elif args.command == 'serve':
                from .mcp_server import serve
                serve(db)
                return
            if db.path and args.command in ('save','save-record','import','seed-knowledge'):
                from .local_search import ensure_pipeline
                ensure_pipeline(db.path)
            if args.command == 'status':
                from .local_search import indexing_status
                result['local_embeddings'] = indexing_status(db)
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, sqlite3.Error) as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1)
