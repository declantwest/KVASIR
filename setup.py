"""Optional standard Cython build (requires a compatible C compiler)."""
from pathlib import Path
from setuptools import Extension, setup
from Cython.Build import cythonize

ROOT = Path(__file__).resolve().parent
setup(
    name="ai-data-memory",
    version="0.1.0",
    packages=["ai_data_memory"],
    package_data={"ai_data_memory": ["schema.sql", "*.pyx"]},
    ext_modules=cythonize(
        [Extension("ai_data_memory._textops", [str(ROOT / "ai_data_memory" / "_textops.pyx")])],
        build_dir=str(ROOT / ".build" / "cython"),
        compiler_directives={"language_level": "3"},
    ),
)
