"""Offline MiniLM ONNX encoder with a persistent project-local Python bridge.

Inference never downloads files. The installer is an explicit separate command.
The bridge lets hooks using the bundled interpreter share the local environment.
"""
import atexit
import hashlib
import json
import os
import queue
from pathlib import Path
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / 'models' / 'embedding-model.json'
_bridges = {}
_bridge_lock = threading.Lock()
INFERENCE_TIMEOUT_SECONDS = 15


def _fingerprint(manifest):
    return hashlib.sha256(json.dumps(manifest, sort_keys=True).encode('utf-8')).hexdigest()


class EmbeddingUnavailable(RuntimeError):
    pass


class LocalEmbeddingProvider:
    def __init__(self):
        try:
            self.manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
            self.config = self.manifest['config']
        except (OSError, ValueError, KeyError) as exc:
            raise EmbeddingUnavailable('Local embedding model is not installed; keyword fallback is available') from exc

    def encode(self, texts):
        if not isinstance(texts, list) or any(not isinstance(t, str) or not t.strip() for t in texts):
            raise ValueError('Expected a list of nonempty texts')
        if not texts:
            return []
        with _bridge_lock:
            try:
                current_manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
            except (OSError, ValueError) as exc:
                raise EmbeddingUnavailable('Local model manifest is unavailable') from exc
            if current_manifest != self.manifest:
                raise EmbeddingUnavailable('Local model configuration changed; create a new provider')
            key = _fingerprint(self.manifest)
            bridge = _bridges.get(key)
            if bridge is None or bridge.poll() is not None:
                executable = ROOT / '.venv' / 'Scripts' / 'python.exe'
                if not executable.exists():
                    raise EmbeddingUnavailable('Project-local embedding environment is unavailable')
                env = dict(os.environ, HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
                           HF_HOME=str(ROOT / 'cache' / 'huggingface'),
                           XDG_CACHE_HOME=str(ROOT / 'cache'), PYTHONDONTWRITEBYTECODE='1')
                logs = ROOT / 'logs'
                logs.mkdir(exist_ok=True)
                with (logs / 'embedding-provider.log').open('a', encoding='utf-8') as errors:
                    bridge = subprocess.Popen([str(executable), '-B', str(Path(__file__).resolve()), '--worker', key],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                        text=True, encoding='utf-8', env=env, cwd=str(ROOT),
                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                _bridges[key] = bridge
            try:
                bridge.stdin.write(json.dumps({'texts': texts}) + '\n')
                bridge.stdin.flush()
                responses = queue.Queue(maxsize=1)
                def receive():
                    try:
                        responses.put(bridge.stdout.readline())
                    except Exception as exc:
                        responses.put(exc)
                threading.Thread(target=receive, daemon=True).start()
                try:
                    response = responses.get(timeout=INFERENCE_TIMEOUT_SECONDS)
                except queue.Empty as exc:
                    bridge.terminate()
                    _bridges.pop(key, None)
                    try:
                        bridge.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        bridge.kill()
                    raise EmbeddingUnavailable('Local embedding inference timed out; keyword fallback is available') from exc
                if isinstance(response, Exception):
                    raise EmbeddingUnavailable('Local embedding response unavailable') from response
                if not response:
                    raise EmbeddingUnavailable('Local embedding process failed; inspect logs/embedding-provider.log')
                result = json.loads(response)
                if 'error' in result:
                    raise EmbeddingUnavailable(result['error'])
                self.last_metrics = result.get('metrics', {})
                return result['vectors']
            except (OSError, ValueError) as exc:
                raise EmbeddingUnavailable('Local embedding process unavailable') from exc


def _close():
    for process in _bridges.values():
        if process.poll() is None:
            process.terminate()


atexit.register(_close)


def _worker(expected_fingerprint=None):
    # Deliberate network denial covers inference and dependency import code.
    import socket
    def denied(*args, **kwargs):
        raise RuntimeError('Network disabled during embedding inference')
    socket.socket = denied
    socket.create_connection = denied
    socket.getaddrinfo = denied
    try:
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
        if expected_fingerprint is not None and _fingerprint(manifest) != expected_fingerprint:
            raise RuntimeError('Model manifest changed before worker initialization')
        model_dir = ROOT / manifest['relative_directory']
        for name, expected in manifest['sha256'].items():
            actual = hashlib.sha256((model_dir / name).read_bytes()).hexdigest()
            if actual != expected:
                raise RuntimeError('Local model integrity mismatch: ' + name)
        tokenizer = Tokenizer.from_file(str(model_dir / 'tokenizer.json'))
        tokenizer.enable_truncation(max_length=256)
        tokenizer.enable_padding(pad_id=0, pad_token='[PAD]')
        options = ort.SessionOptions()
        options.intra_op_num_threads = min(4, os.cpu_count() or 1)
        session = ort.InferenceSession(str(model_dir / 'model.onnx'), sess_options=options,
                                       providers=['CPUExecutionProvider'])
        names = {item.name for item in session.get_inputs()}
    except Exception as exc:
        # First request receives an actionable failure rather than hanging.
        for line in sys.stdin:
            print(json.dumps({'error': str(exc)}), flush=True)
        return
    for line in sys.stdin:
        try:
            texts = json.loads(line)['texts']
            vectors = []
            for offset in range(0, len(texts), 32):
                encoded = tokenizer.encode_batch(texts[offset:offset+32])
                inputs = {'input_ids': np.array([e.ids for e in encoded], dtype=np.int64),
                          'attention_mask': np.array([e.attention_mask for e in encoded], dtype=np.int64),
                          'token_type_ids': np.array([e.type_ids for e in encoded], dtype=np.int64)}
                output = session.run(None, {k:v for k,v in inputs.items() if k in names})[0]
                mask = inputs['attention_mask'][..., None].astype(np.float32)
                pooled = (output * mask).sum(axis=1) / np.maximum(mask.sum(axis=1), 1e-9)
                pooled = pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12)
                vectors.extend(pooled.astype(np.float32).tolist())
            metrics = {}
            if os.name == 'nt':
                import ctypes
                class Counters(ctypes.Structure):
                    _fields_ = [('cb', ctypes.c_ulong), ('faults', ctypes.c_ulong)] + [
                        (name, ctypes.c_size_t) for name in ('peak_working_set','working_set',
                        'peak_paged_pool','paged_pool','peak_nonpaged_pool','nonpaged_pool','pagefile','peak_pagefile')]
                counters = Counters()
                counters.cb = ctypes.sizeof(counters)
                psapi = ctypes.WinDLL('psapi')
                psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong]
                if psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(counters), counters.cb):
                    metrics = {'worker_working_set_bytes': counters.working_set,
                               'worker_peak_working_set_bytes': counters.peak_working_set}
            print(json.dumps({'vectors': vectors, 'metrics': metrics}), flush=True)
        except Exception as exc:
            print(json.dumps({'error': str(exc)}), flush=True)


if __name__ == '__main__' and '--worker' in sys.argv:
    position = sys.argv.index('--worker')
    _worker(sys.argv[position + 1] if len(sys.argv) > position + 1 else None)
