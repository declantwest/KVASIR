# Optional Cython accelerator

`ai_data_memory/textops.py` exports `normalize_text(text)` and `chunk_text(text, max_chars=1200)`. Its compiled whitespace loop comes from `_textops.pyx`; an identical Python fallback keeps the project usable without native tools. SQLite itself already executes native code, so this accelerator targets text preparation rather than claiming to accelerate SQL or the assistant.

On Windows, run `build.ps1` with a Python executable whose adjacent `include/Python.h` and `libs/pythonXY.lib` exist. It generates C using Cython, then invokes portable Zig C to create the active `.pyd` inside the package. Cython, Zig, C output, temporary files, and compiler caches live exclusively under `.build`.

Build dependencies can be installed with `python -B -m pip install --no-cache-dir --no-compile --target .build/deps Cython ziglang` after setting `TEMP` and `TMP` to an existing `.build/temp` folder. Network/package installation may require approval. The standard `setup.py` is also supplied for a conventional compiler; pass `build --build-base .build/setuptools build_ext --inplace` to confine output and keep pip caches and temp paths within this project.

Run `python -B -m unittest discover -s tests -p test_textops.py` and `python -B benchmark_textops.py` from this project directory. The benchmark reports measured loop speed only, with parity checked before timing. Compiled extension files depend on Python version and platform; rebuild when either changes. `.build` can be removed after building if dependencies and generated intermediates are no longer needed; removing the `.pyd` activates the Python fallback.
