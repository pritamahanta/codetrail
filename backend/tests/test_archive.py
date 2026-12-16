import io
import json
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx

from app.analysis.archive import DownloadError, download_snapshot


def archive_bytes(entries):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path, content in entries:
            archive.writestr(path, content)
    return buffer.getvalue()


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.storage = Path(directory.name) / 'snapshots'
        self.snapshot_id = uuid4()
        self.sha = 'a' * 40

    def download(self, body, status=200):
        def handler(request):
            self.assertEqual(request.url.host, 'codeload.github.com')
            self.assertTrue(request.url.path.endswith('/zip/' + self.sha))
            return httpx.Response(status, content=body)
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            return download_snapshot(client, 'example', 'demo', self.sha, self.snapshot_id, self.storage)

    def assert_no_partial_result(self):
        self.assertEqual(list(self.storage.iterdir()), [])

    def test_exact_commit_download_filtering_and_manifest(self):
        content = archive_bytes([
            ('repo/src/jobs.ts', 'export function job() {}'),
            ('repo/src/types.d.ts', 'declare const x: number;'),
            ('repo/node_modules/pkg/index.ts', 'ignored'),
            ('repo/dist/build.ts', 'ignored'),
            ('repo/README.md', 'ignored'),
            ('repo/src/not-text.ts', b'\xff\x00'),
        ])
        source = self.download(content)
        self.assertEqual(source, self.storage / str(self.snapshot_id) / 'source')
        self.assertEqual([p.relative_to(source).as_posix() for p in source.rglob('*') if p.is_file()], ['src/jobs.ts'])
        manifest = json.loads((source.parent / 'manifest.json').read_text())
        self.assertEqual(manifest['commit_sha'], self.sha)
        self.assertEqual(manifest['files'], ['src/jobs.ts'])
        with self.assertRaisesRegex(DownloadError, 'already downloaded'):
            self.download(content)
        self.assertEqual((source / 'src/jobs.ts').read_text(), 'export function job() {}')

    def test_unsafe_paths_and_multiple_roots(self):
        for path in ['repo/../../escape.ts', '/absolute.ts', 'repo/C:/escape.ts', 'repo/back\\slash.ts']:
            with self.subTest(path=path), self.assertRaises(DownloadError):
                self.download(archive_bytes([(path, 'bad')]))
            self.assert_no_partial_result()
        with self.assertRaises(DownloadError):
            self.download(archive_bytes([('one/a.ts', 'ok'), ('two/b.ts', 'bad')]))
        self.assert_no_partial_result()

    def test_symbolic_links_are_rejected(self):
        entry = zipfile.ZipInfo('repo/link.ts')
        entry.create_system = 3
        entry.external_attr = (stat.S_IFLNK | 0o777) << 16
        with self.assertRaises(DownloadError):
            self.download(archive_bytes([(entry, '/outside.ts')]))
        self.assert_no_partial_result()

    def test_compressed_expanded_file_and_entry_limits(self):
        body = archive_bytes([('repo/a.ts', '12345')])
        for constant, limit in [('MAX_ARCHIVE_BYTES', 1), ('MAX_EXPANDED_BYTES', 1),
                                ('MAX_FILE_BYTES', 1), ('MAX_ENTRIES', 0)]:
            with self.subTest(constant=constant), patch(f'app.analysis.archive.{constant}', limit):
                with self.assertRaises(DownloadError):
                    self.download(body)
            self.assert_no_partial_result()

    def test_invalid_archive_or_no_supported_files(self):
        for body in [b'not zip', archive_bytes([('repo/README.md', 'text')])]:
            with self.assertRaises(DownloadError):
                self.download(body)
            self.assert_no_partial_result()

    def test_duplicate_paths_and_upstream_errors(self):
        # Distinct ZIP names normalize to one destination; reject the collision.
        body = archive_bytes([('repo/src/a.ts', 'one'), ('repo/src/./a.ts', 'two')])
        with self.assertRaises(DownloadError):
            self.download(body)
        for status in [404, 429, 500, 302]:
            with self.assertRaises(DownloadError):
                self.download(b'', status)
        self.assert_no_partial_result()

    def test_network_failure_cleans_temporary_work(self):
        def timeout(request):
            raise httpx.ReadTimeout('timeout', request=request)
        with httpx.Client(transport=httpx.MockTransport(timeout)) as client:
            with self.assertRaises(DownloadError):
                download_snapshot(client, 'example', 'demo', self.sha, self.snapshot_id, self.storage)
        self.assert_no_partial_result()
