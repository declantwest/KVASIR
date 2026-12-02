"""Rebuild Windows console launchers from installed metadata after a move."""
from pathlib import Path
from importlib.metadata import distributions
import sys
from pip._vendor.distlib.scripts import ScriptMaker
root = Path(__file__).resolve().parent
assert Path(sys.prefix).resolve() == root / '.venv'
maker = ScriptMaker(None, str(root / '.venv/Scripts'))
maker.executable = str(root / '.venv/Scripts/python.exe')
maker.clobber = True
maker.variants = {''}
count = 0
for distribution in distributions():
    for entry in distribution.entry_points:
        if entry.group == 'console_scripts':
            maker.make(entry.name + ' = ' + entry.value)
            count += 1
print('Rebound console entry points:', count)
