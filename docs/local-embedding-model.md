# Local embedding model

Installed and tested November 4, 2026. The model is
`sentence-transformers/all-MiniLM-L6-v2`, immutable revision
`1110a243fdf4706b3f48f1d95db1a4f5529b4d41`, using its original ONNX weights,
384 dimensions, attention-mask mean pooling and L2 normalization. This is a
pretrained model; no local retraining occurs.

The [publisher model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41)
describes the architecture, 256-wordpiece limit, pooling and Apache-2.0 license.
The original model card and config are retained beside the weights. The local
manifest records revision and SHA-256 checksums. Runtime checks integrity before
loading. Installer reruns reuse downloaded files; any changed revision creates a
different directory and configuration, requiring a separately versioned rebuild.

Hardware inventory through Windows memory API and registry: 33,873,780,736 bytes
RAM, Intel Core Ultra 7 258V, eight logical CPUs, Intel Arc 140V GPU. The registry
GPU label includes 16GB; this is not a measurement of dedicated VRAM. CPU ONNX
was selected for the small model, avoiding GPU driver dependencies.

## Reproduce installation

Use the bundled Python to create `.venv` inside this directory. Set TEMP and TMP
to `AI_Data_Memory/cache/tmp` before dependency installation; set pip's cache
directory to `AI_Data_Memory/cache/pip`. Install the complete pinned dependency
set with `.venv/Scripts/python.exe -B -m pip install -r requirements-embeddings.lock.txt`.
Run `.venv/Scripts/python.exe -B setup_local_embeddings.py` to download the pinned
model, tokenizer, config and model card. These are explicit installation commands;
normal retrieval never downloads files. Project code and dependencies remain
inside AI_Data_Memory; global Python is unchanged.

## Runtime and measurements

`LocalEmbeddingProvider().config` exposes provenance without importing model
dependencies. `encode(list[str])` returns normalized vectors. A persistent child
using the project-local environment loads the model once per calling process;
the bundled hooks and MCP interpreter need no global packages. Child processes
use hidden windows, local logs/caches, and no shell. Inference replaces Python
socket creation, DNS resolution and connection APIs with functions that fail,
before importing dependencies. ONNX CPU inference reads only local files.

`evaluations/local_model_benchmark.py` passed actual generation under that network
denial. Its checked output is `evaluations/local-model-benchmark.json`: six
documents, five representative development questions; 3/5 first-place and 5/5
top-three matches. This small smoke benchmark supports functionality, not a
claim that vectors outperform keyword retrieval. Held-out pipeline evaluation
must determine the enabled retrieval mode independently.

One measured run: 1.72s cold load plus document encoding, 24ms for five warm
questions, 166MB worker working set and 206MB peak, 90.9MB model files and
224.7MB dependency environment (decimal units). Exact timings vary with other
activity. A missing environment, manifest, failed dependency import or integrity
failure raises `EmbeddingUnavailable`; retrieval can retain keyword fallback.
