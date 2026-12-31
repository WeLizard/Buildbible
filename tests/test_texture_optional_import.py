"""Core operation remains importable when optional Pillow is unavailable."""
import os
from pathlib import Path
import subprocess
import sys


def test_texture_extension_import_does_not_require_pillow():
    env = os.environ.copy()
    source = Path(__file__).resolve().parents[1] / 'src'
    env['PYTHONPATH'] = str(source)
    script = r'''
import importlib.abc
import sys
class NoPillow(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'PIL' or fullname.startswith('PIL.'):
            raise ModuleNotFoundError('Pillow intentionally absent')
sys.meta_path.insert(0, NoPillow())
from buildbible.extensions.texture_workbench import render_preview
assert 'PIL' not in sys.modules
try:
    render_preview(b'snapshot', b'mask', operation='blur')
except RuntimeError as exc:
    assert 'buildbible[workbench]' in str(exc)
else:
    raise AssertionError('Missing optional dependency must be reported')
'''
    child = subprocess.run([sys.executable, '-S', '-B', '-c', script], env=env, capture_output=True, text=True, timeout=20)
    assert child.returncode == 0, child.stderr
