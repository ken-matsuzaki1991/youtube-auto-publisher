"""Offline checks; never import posting modules or contact a service."""
import ast
import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SnapshotTests(unittest.TestCase):
    def test_production_snapshot_integrity(self):
        manifest = json.loads((ROOT / 'SOURCE_MANIFEST.json').read_text())
        for item in manifest['files']:
            with self.subTest(file=item['file']):
                self.assertEqual(hashlib.sha256((ROOT / item['file']).read_bytes()).hexdigest(), item['sha256'])

    def test_python_sources_compile_without_execution(self):
        for path in ROOT.glob('*.py'):
            with self.subTest(file=path.name):
                compile(path.read_text(), path.name, 'exec')

    def test_youtube_snapshot_uploads_private(self):
        tree = ast.parse((ROOT / 'lib_youtube.py').read_text())
        values = [n.value.value for n in tree.body if isinstance(n, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id == 'PRIVACY_STATUS' for t in n.targets)
                  and isinstance(n.value, ast.Constant)]
        self.assertEqual(values, ['private'])


if __name__ == '__main__':
    unittest.main()
