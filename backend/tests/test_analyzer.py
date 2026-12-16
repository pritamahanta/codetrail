import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from analyze import ROOT, analyze


class AnalyzerTests(unittest.TestCase):
    def test_fixture_symbols_and_import_edges(self):
        result = analyze(ROOT / 'fixtures' / 'tiny-app')
        files = {item['path']: item for item in result['files']}
        self.assertEqual(set(files), {'controller.ts', 'applications.ts', 'jobs.ts'})
        self.assertEqual(
            {fn['name'] for file in files.values() for fn in file['functions']},
            {'handleApplication', 'applyForJob', 'isJobOpen'},
        )
        self.assertEqual(
            {(edge['source'], edge['target'], edge['kind']) for edge in result['edges']},
            {('controller.ts', 'applications.ts', 'imports'), ('applications.ts', 'jobs.ts', 'imports')},
        )
        self.assertEqual(files['jobs.ts']['functions'][0]['start_line'], 1)
        self.assertEqual(files['jobs.ts']['functions'][0]['end_line'], 3)

    def test_unresolved_import_ignored_directory_and_no_execution(self):
        with tempfile.TemporaryDirectory(prefix='codetrail space ') as temporary:
            root = Path(temporary)
            (root / 'sample.ts').write_text(
                "import { absent } from './missing';\nthrow new Error('MUST NOT EXECUTE');\n",
                encoding='utf-8',
            )
            (root / 'node_modules').mkdir()
            (root / 'node_modules' / 'hidden.ts').write_text('export function hidden() {}')
            result = analyze(root)
            self.assertEqual(len(result['files']), 1)
            self.assertIsNone(result['files'][0]['imports'][0]['target'])
            self.assertEqual(result['edges'], [])

    def test_empty_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(analyze(Path(directory))['files'], [])

    def test_invalid_path_has_clean_cli_error(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, str(ROOT / 'analyze.py'), str(Path(directory) / 'missing')],
                capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')
            self.assertIn('Not a directory', result.stderr)
            self.assertNotIn('Traceback', result.stderr)


if __name__ == '__main__':
    unittest.main()
