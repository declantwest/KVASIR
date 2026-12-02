"""Explicit one-time model download. Runtime inference always stays offline."""
import hashlib
import json
from pathlib import Path
import sys
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
MODEL = 'sentence-transformers/all-MiniLM-L6-v2'
PINNED_REVISION = '1110a243fdf4706b3f48f1d95db1a4f5529b4d41'


def install(revision=None):
    if revision is None:
        revision = PINNED_REVISION
    if len(revision) != 40 or any(c not in '0123456789abcdef' for c in revision):
        raise ValueError('Immutable 40-character model revision required')
    directory = ROOT / 'models' / 'all-MiniLM-L6-v2' / revision
    directory.mkdir(parents=True, exist_ok=True)
    hashes = {}
    for remote, name in [('onnx/model.onnx', 'model.onnx'), ('tokenizer.json', 'tokenizer.json'),
                          ('config.json', 'config.json'), ('README.md', 'MODEL_CARD.md')]:
        target = directory / name
        if not target.exists():
            with urlopen('https://huggingface.co/' + MODEL + '/resolve/' + revision + '/' + remote, timeout=180) as response:
                data = response.read()
            temporary = target.with_suffix(target.suffix + '.partial')
            temporary.write_bytes(data)
            temporary.replace(target)
        hashes[name] = hashlib.sha256(target.read_bytes()).hexdigest()
    manifest = {'config': {'model_id': MODEL, 'model_revision': revision, 'dimensions': 384,
        'preparation_version': 'context-v1', 'options': {'vector_normalization': 'l2-float32-v1',
        'backend': 'onnxruntime-cpu', 'pooling': 'attention-mask-mean', 'max_tokens': 256}},
        'relative_directory': str(directory.relative_to(ROOT)), 'sha256': hashes,
        'source': 'https://huggingface.co/' + MODEL + '/tree/' + revision}
    (ROOT / 'models' / 'embedding-model.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    install(sys.argv[1] if len(sys.argv) > 1 else None)
