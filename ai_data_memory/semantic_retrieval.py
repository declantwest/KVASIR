"""Optional project-scoped latent semantic analysis experiment.

This is corpus-trained TF-IDF/SVD, not pretrained language embeddings. NumPy is
optional; the existing keyword path remains usable without it. Derived indexes
contain immutable passage/version references and are disposable/rebuildable.
"""
from collections import Counter
import hashlib
import json
import math
import re
from time import perf_counter

from .models import confined_path, utc_now
from .search import STOPWORDS, BASE_SELECT, _result, search_memory


class _ProjectMismatch(ValueError):
    pass


def _numpy():
    try:
        import numpy as np
        return np
    except ImportError as exc:
        raise RuntimeError('Optional NumPy unavailable; use keyword retrieval') from exc


def _project(db, project):
    if not isinstance(project, str) or not project.strip():
        raise ValueError('An explicit project ID or unique name is required')
    rows = db.conn.execute('SELECT id FROM projects WHERE id=? OR name=? COLLATE NOCASE',
                           (project, project)).fetchall()
    if len(rows) != 1:
        raise ValueError('Project not found or ambiguous')
    return rows[0][0]


def _words(text):
    return Counter(w.casefold() for w in re.findall(r'[^\W_]+', text, re.UNICODE)
                   if w.casefold() not in STOPWORDS)


def _rows(db, project):
    return db.conn.execute('''SELECT p.id,p.source_version_id,p.text,p.role FROM passages p
        JOIN source_versions v ON v.id=p.source_version_id JOIN sources s ON s.id=v.source_id
        JOIN source_heads h ON h.source_version_id=v.id JOIN chats c ON c.id=s.chat_id
        WHERE c.project_id=? AND p.role NOT IN ('system','tool') ORDER BY p.id''', (project,)).fetchall()


def _fingerprint(rows):
    return hashlib.sha256(json.dumps([(r['id'], r['source_version_id']) for r in rows]).encode()).hexdigest()


def build_index(db, directory, project_id, *, rank=32, max_features=4000, seed=7):
    np = _numpy()
    if type(rank) is not int or not 1 <= rank <= 256 or type(max_features) is not int or not 10 <= max_features <= 20000:
        raise ValueError('Invalid index dimensions')
    project = _project(db, project_id)
    rows = _rows(db, project)
    if not rows:
        raise ValueError('Project has no indexable passages')
    started = perf_counter()
    counters = [_words(r['text']) for r in rows]
    df = Counter(w for c in counters for w in c)
    vocabulary = sorted(df, key=lambda w: (-df[w], w))[:max_features]
    if not vocabulary:
        raise ValueError('No indexable words')
    lookup = {w: i for i, w in enumerate(vocabulary)}
    idf = np.array([math.log((1 + len(rows)) / (1 + df[w])) + 1 for w in vocabulary], dtype='float32')
    x = np.zeros((len(rows), len(vocabulary)), dtype='float32')
    for i, count in enumerate(counters):
        for word, frequency in count.items():
            if word in lookup:
                j = lookup[word]
                x[i, j] = (1 + math.log(frequency)) * idf[j]
    x /= np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-12)
    dimensions = min(rank, *x.shape)
    # Deterministic randomized SVD bounds matrix size; no gold questions used.
    sample = min(dimensions + 8, *x.shape)
    omega = np.random.default_rng(seed).standard_normal((x.shape[1], sample)).astype('float32')
    q, _ = np.linalg.qr(x @ omega)
    q, _ = np.linalg.qr(x @ (x.T @ q))
    _, _, vt = np.linalg.svd(q.T @ x, full_matrices=False)
    components = vt[:dimensions]
    vectors = x @ components.T
    vectors /= np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)
    folder = confined_path(directory)
    folder.mkdir(parents=True, exist_ok=False)
    np.savez_compressed(folder / 'vectors.npz', vectors=vectors, components=components, idf=idf)
    manifest = {'schema': 'project-lsa-v1', 'created_at': utc_now(), 'project_id': project,
                'method': 'TF-IDF randomized SVD, corpus-only latent semantic analysis',
                'rank': dimensions, 'max_features': max_features, 'seed': seed,
                'vocabulary': vocabulary, 'corpus_sha256': _fingerprint(rows),
                'items': [{'passage_id': r['id'], 'source_version_id': r['source_version_id']} for r in rows],
                'build_ms': (perf_counter() - started) * 1000}
    (folder / 'index.json').write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
    manifest['storage_bytes'] = sum(p.stat().st_size for p in folder.iterdir())
    return {k: v for k, v in manifest.items() if k not in ('vocabulary', 'items')}


def search_semantic(db, query, project_id, directory, *, limit=8, mode='semantic'):
    if type(limit) is not int or not 1 <= limit <= 50 or mode not in ('semantic', 'combined'):
        raise ValueError('Invalid search options')
    project = _project(db, project_id)
    keyword = search_memory(db, query, project_id=project, limit=limit)
    try:
        np = _numpy()
        folder = confined_path(directory)
        manifest = json.loads((folder / 'index.json').read_text(encoding='utf-8'))
        if manifest['project_id'] != project:
            raise _ProjectMismatch('Index belongs to another project')
        if manifest['corpus_sha256'] != _fingerprint(_rows(db, project)):
            raise RuntimeError('Derived index is stale; rebuild from the current database')
        with np.load(folder / 'vectors.npz', allow_pickle=False) as data:
            vocabulary = {w: i for i, w in enumerate(manifest['vocabulary'])}
            vector = np.zeros(len(vocabulary), dtype='float32')
            for word, count in _words(query).items():
                if word in vocabulary:
                    j = vocabulary[word]
                    vector[j] = (1 + math.log(count)) * data['idf'][j]
            projected = vector @ data['components'].T
            norm = float(np.linalg.norm(projected))
            scores = data['vectors'] @ (projected / norm) if norm > 1e-12 else np.zeros(len(manifest['items']))
        ranked = [(float(score), manifest['items'][i]['passage_id']) for i, score in enumerate(scores) if score > 1e-8]
        ranked.sort(key=lambda pair: (-pair[0], pair[1]))
        ranked = ranked[:limit]
        if mode == 'combined':
            fused = {}
            for sequence in ([r['passage_id'] for r in keyword['results']], [p for _, p in ranked]):
                for rank_position, identity in enumerate(sequence, 1):
                    fused[identity] = fused.get(identity, 0) + 1 / (60 + rank_position)
            ranked = sorted(((score, identity) for identity, score in fused.items()), key=lambda p: (-p[0], p[1]))[:limit]
        results = []
        for score, identity in ranked:
            row = db.conn.execute(BASE_SELECT + ' WHERE p.id=? AND c.project_id=? AND h.source_version_id=v.id',
                                  (identity, project)).fetchone()
            if row:
                results.append(_result(db, row, score=score, match_basis='lsa_cosine' if mode == 'semantic' else 'reciprocal_rank_fusion'))
        return {'status': 'found' if results else 'no_match', 'results': results,
                'retrieval': 'experimental_lsa_' + mode, 'project_id': project,
                'guidance': 'Similarity is not answer sufficiency or a truth probability. Inspect immutable evidence and authority.',
                'fallback_used': False}
    except _ProjectMismatch:
        raise
    except (OSError, RuntimeError, ImportError, ValueError, KeyError, TypeError, EOFError) as exc:
        keyword.update(fallback_used=True, fallback_reason=str(exc), requested_retrieval='experimental_lsa_' + mode)
        return keyword
