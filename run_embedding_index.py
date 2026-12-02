"""Local offline embedding indexing CLI; all outputs stay under this tree."""
import argparse
import json
import sys

sys.dont_write_bytecode = True


def main(argv=None):
    from ai_data_memory.database import Database, DEFAULT_DATABASE
    from ai_data_memory.embedding_indexer import run_indexing
    from ai_data_memory.embedding_store import coverage, get_config
    from ai_data_memory.models import confined_path, utc_now
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', default=DEFAULT_DATABASE)
    parser.add_argument('--config')
    parser.add_argument('--batch-size', type=int, default=32)
    parser.add_argument('--max-batches', type=int, default=0, help='0 means drain all immediately eligible jobs')
    parser.add_argument('--retry-failed', action='store_true')
    parser.add_argument('--status', action='store_true')
    parser.add_argument('--current-only', action='store_true')
    parser.add_argument('--output', help='JSON report path inside AI_Data_Memory')
    args = parser.parse_args(argv)
    if args.max_batches < 0:
        parser.error('--max-batches cannot be negative')
    with Database(args.db) as db:
        if args.status:
            config = get_config(db, args.config)
            if config is None and args.config is None:
                row = db.conn.execute('SELECT id FROM embedding_configs ORDER BY created_at DESC LIMIT 1').fetchone()
                config = get_config(db, row[0]) if row else None
            result = {'status': 'not_configured'} if config is None else {
                'config': config,
                'coverage': coverage(db, config['id'], include_history=True),
                'current_coverage': coverage(db, config['id'], include_history=False)}
        else:
            result = run_indexing(db, config_id=args.config, batch_size=args.batch_size,
                                  max_batches=args.max_batches or None,
                                  retry_failures=args.retry_failed,
                                  include_history=not args.current_only,
                                  progress=lambda value: print(json.dumps(value), file=sys.stderr, flush=True))
    output = confined_path(args.output or 'evaluations/local-embeddings/index-' + utc_now().replace(':', '').replace('+', '_') + '.json')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({**result, 'report_path': str(output)}, indent=2, ensure_ascii=False))
    return result


if __name__ == '__main__':
    main()
