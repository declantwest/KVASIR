"""Run without saving artifacts: python -B benchmark_textops.py."""
import statistics
import timeit
from ai_data_memory import textops

sample = ("This  is\ta source passage.\nUnicode: café 中文 😀.\u00a0" * 10000)
assert textops.normalize_text(sample) == textops.normalize_text_python(sample)
python_time = statistics.median(timeit.repeat(lambda: textops.normalize_text_python(sample), number=3, repeat=5))
active_time = statistics.median(timeit.repeat(lambda: textops.normalize_text(sample), number=3, repeat=5))
print(f"accelerated={textops.ACCELERATED}; characters={len(sample)}; iterations=3")
print(f"Python median: {python_time:.6f}s; active median: {active_time:.6f}s; ratio: {python_time / active_time:.2f}x")
