"""Resumable bounded local indexing; durable SQLite jobs are the checkpoint.

Prepared inputs may survive an interruption. All vectors for a passage and its
ready checkpoint commit together; immutable keys make retries idempotent.
"""
from time import perf_counter
from uuid import uuid4

from .embedding_preparation import PREPARATION_VERSION, prepare_passage
from .embedding_store import (claim_jobs, complete_job, coverage, enqueue_jobs,
                              fail_job, register_config, retry_failed,
                              save_prepared, store_vector)
from .models import utc_now


def provider_config(provider):
    metadata = getattr(provider, 'config', None)
    if callable(metadata):
        metadata = metadata()
    if metadata is None:
        metadata = getattr(provider, 'metadata', None)
        if callable(metadata):
            metadata = metadata()
    if not isinstance(metadata, dict):
        raise RuntimeError('Embedding provider configuration provenance required')
    options = {'vector_normalization': 'l2-float32-v1', **metadata.get('options', {})}
    return {**metadata, 'options': options}


def ensure_configuration(db, provider, config_id=None):
    metadata = provider_config(provider)
    config = register_config(db, metadata['model_id'], metadata['model_revision'],
                             metadata['dimensions'], PREPARATION_VERSION,
                             metadata['options'])
    if metadata.get('preparation_version', PREPARATION_VERSION) != PREPARATION_VERSION:
        raise RuntimeError('Embedding provider preparation version mismatch')
    if config_id is not None and config['id'] != config_id:
        raise RuntimeError('Indexing provider does not match the requested configuration')
    return config


def index_batch(db, provider=None, config_id=None, *, batch_size=32, owner=None,
                lease_seconds=300, retry_delay=30):
    """Claim at most batch_size passages and encode missing chunks in batches.

    Other workers can safely use the same store. Model inference happens outside
    database transactions. Failed passages are retried without re-embedding
    successful unchanged passages; a hard process exit recovers after its lease.
    """
    if type(batch_size) is not int or not 1 <= batch_size <= 1000:
        raise ValueError('batch_size must be between 1 and 1000')
    if provider is None:
        from .local_embeddings import LocalEmbeddingProvider
        provider = LocalEmbeddingProvider()
    config = ensure_configuration(db, provider, config_id)
    owner = owner or 'batch-' + uuid4().hex
    started = perf_counter()
    jobs = claim_jobs(db, config['id'], owner, batch_size, lease_seconds)
    report = dict(config_id=config['id'], claimed=len(jobs), indexed=0,
                  excluded=0, failed=0, vectors_generated=0, vectors_reused=0,
                  errors=[], started_at=utc_now())
    passages, pending = {}, []
    try:
        for job in jobs:
            passage_id = job['passage_id']
            try:
                items = prepare_passage(db, passage_id)
                prepared = []
                for item in items:
                    prepared_id = save_prepared(db, item)
                    exists = db.conn.execute('''SELECT 1 FROM passage_embeddings
                      WHERE prepared_id=? AND config_id=? AND status='ready' ''',
                                             (prepared_id, config['id'])).fetchone()
                    prepared.append((prepared_id, None if exists else len(pending)))
                    if exists:
                        report['vectors_reused'] += 1
                    else:
                        pending.append((passage_id, prepared_id, item['embedded_text']))
                passages[passage_id] = {'prepared': prepared, 'error': None}
            except Exception as exc:
                passages[passage_id] = {'prepared': [], 'error': str(exc)}
        vectors = {}
        # The model sees bounded text batches, even if one long passage has
        # multiple prepared slices. Failures are attributed only to their jobs.
        for start in range(0, len(pending), batch_size):
            chunk = pending[start:start + batch_size]
            try:
                encoded = provider.encode([item[2] for item in chunk])
                if len(encoded) != len(chunk):
                    raise RuntimeError('Embedding provider returned incorrect batch length')
                for offset, vector in enumerate(encoded):
                    vectors[start + offset] = vector
            except Exception as exc:
                for passage_id, _, _ in chunk:
                    passages[passage_id]['error'] = str(exc)
        for passage_id, state in passages.items():
            try:
                if state['error']:
                    raise RuntimeError(state['error'])
                with db.transaction():
                    generated = 0
                    for prepared_id, index in state['prepared']:
                        if index is not None:
                            generated += int(store_vector(db, prepared_id, config['id'], vectors[index]))
                    status = 'ready' if state['prepared'] else 'excluded'
                    complete_job(db, passage_id, config['id'], owner, status)
                report['vectors_generated'] += generated
                report['indexed' if state['prepared'] else 'excluded'] += 1
            except Exception as exc:
                fail_job(db, passage_id, config['id'], owner, exc, retry_delay=retry_delay)
                report['failed'] += 1
                report['errors'].append({'passage_id': passage_id, 'error': str(exc)[:1000]})
    except BaseException:
        # Graceful interruption can release immediately. An uncatchable process
        # exit leaves running leases which claim_jobs recovers after expiration.
        with db.transaction() as conn:
            conn.execute('''UPDATE embedding_jobs SET status='pending',lease_owner=NULL,
              lease_until=NULL,next_attempt_at=0,updated_at=?
              WHERE config_id=? AND status='running' AND lease_owner=?''',
                         (utc_now(), config['id'], owner))
        raise
    report.update(elapsed_ms=(perf_counter() - started) * 1000,
                  finished_at=utc_now(),
                  coverage=coverage(db, config['id'], include_history=True))
    return report


def run_indexing(db, provider=None, config_id=None, *, batch_size=32,
                 max_batches=None, retry_failures=False, include_history=True,
                 progress=None):
    """Enqueue a corpus once, then process until drained or a bounded stop.

    Returns when only delayed retries/other workers' leases remain; an automatic
    worker can call again later. ``progress`` receives one JSON-safe checkpoint.
    Activation is deliberately separate from indexing and benchmarking.
    """
    if max_batches is not None and (type(max_batches) is not int or max_batches < 1):
        raise ValueError('max_batches must be positive or None')
    if provider is None:
        from .local_embeddings import LocalEmbeddingProvider
        provider = LocalEmbeddingProvider()
    config = ensure_configuration(db, provider, config_id)
    started = perf_counter()
    enqueued = enqueue_jobs(db, config['id'], include_history=include_history)
    if retry_failures:
        retry_failed(db, config['id'])
    result = dict(config_id=config['id'], enqueued=enqueued, batches=0, indexed=0,
                  failed=0, excluded=0, vectors_generated=0, vectors_reused=0,
                  started_at=utc_now())
    while max_batches is None or result['batches'] < max_batches:
        batch = index_batch(db, provider, config['id'], batch_size=batch_size)
        if not batch['claimed']:
            break
        result['batches'] += 1
        for key in ('indexed', 'failed', 'excluded', 'vectors_generated', 'vectors_reused'):
            result[key] += batch[key]
        if progress:
            progress(batch)
    result.update(finished_at=utc_now(), elapsed_ms=(perf_counter() - started) * 1000,
                  coverage=coverage(db, config['id'], include_history=include_history),
                  current_coverage=coverage(db, config['id'], include_history=False))
    return result
