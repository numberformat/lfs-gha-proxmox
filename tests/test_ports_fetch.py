import hashlib
import importlib.util
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ports_fetch', ROOT / 'ports/Mk/fetch.py')
fetch = importlib.util.module_from_spec(spec)
with patch.object(sys, 'dont_write_bytecode', True):
    spec.loader.exec_module(fetch)


class FetchTests(unittest.TestCase):
    def run_fetch(self, output, digest, body=b'test archive'):
        opener = MagicMock()
        opener.open.return_value = io.BytesIO(body)
        with patch.object(sys, 'argv', ['fetch.py', 'https://example.org/source', digest, str(output)]), \
                patch.object(fetch.urllib.request, 'build_opener', return_value=opener):
            fetch.main()

    def test_verified_download_and_existing_file_protection(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / 'source.tar.gz'
            digest = hashlib.sha256(b'test archive').hexdigest()
            self.run_fetch(output, digest)
            self.assertEqual(output.read_bytes(), b'test archive')
            with self.assertRaises(SystemExit):
                self.run_fetch(output, digest, b'different')
            self.assertEqual(output.read_bytes(), b'test archive')

    def test_wrong_checksum_leaves_no_archive_or_temporary_file(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / 'source.tar.gz'
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                self.run_fetch(output, '0' * 64)
            self.assertEqual(list(Path(temp).iterdir()), [])

    def test_http_and_http_redirect_are_rejected(self):
        with patch.object(sys, 'argv', ['fetch.py', 'http://example.org/source', '0' * 64, 'unused']):
            with self.assertRaises(SystemExit):
                fetch.main()
        with self.assertRaisesRegex(ValueError, 'HTTPS'):
            fetch.HTTPSRedirects().redirect_request(None, None, 302, '', {}, 'http://example.org/source')


if __name__ == '__main__':
    unittest.main()
