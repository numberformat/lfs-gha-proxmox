import hashlib
import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import importlib.util


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('bootstrap', ROOT / 'scripts/image/bootstrap-ports.py')
bootstrap = importlib.util.module_from_spec(spec)
with patch.object(sys, 'path', [str(ROOT / 'ports/Mk'), *sys.path]):
    spec.loader.exec_module(bootstrap)


class BootstrapTests(unittest.TestCase):
    def archive(self, extra=None):
        body = io.BytesIO()
        with tarfile.open(fileobj=body, mode='w:gz') as archive:
            port = tarfile.TarInfo('lfs-ports/security/openssh/Makefile')
            port.size = 4
            archive.addfile(port, io.BytesIO(b'test'))
            if extra:
                archive.addfile(extra)
        return body.getvalue()

    def install(self, body, expected, destination):
        opener = MagicMock()
        opener.open.return_value = io.BytesIO(body)
        with patch('urllib.request.build_opener', return_value=opener):
            bootstrap.install('https://example.org/tree', expected, destination)

    def test_valid_pin_and_modified_archive(self):
        body = self.archive()
        pin = hashlib.sha256(body).hexdigest()
        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp) / 'ports'
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                self.install(body + b'modified', pin, destination)
            self.assertEqual(list(Path(temp).iterdir()), [])
            self.install(body, pin, destination)
            self.assertEqual((destination / 'security/openssh/Makefile').read_bytes(), b'test')
            self.assertIn(pin, (destination / '.lfs-archive-pin.json').read_text())
            with self.assertRaisesRegex(ValueError, 'already exists'):
                self.install(body, pin, destination)

    def test_rejects_traversal_and_links_even_with_correct_hash(self):
        symlink = tarfile.TarInfo('lfs-ports/link')
        symlink.type = tarfile.SYMTYPE
        symlink.linkname = '/etc'
        for member in [tarfile.TarInfo('lfs-ports/../outside'), symlink]:
            with self.subTest(member=member.name), tempfile.TemporaryDirectory() as temp:
                body = self.archive(member)
                with self.assertRaises(ValueError):
                    self.install(body, hashlib.sha256(body).hexdigest(), Path(temp) / 'ports')
                self.assertEqual(list(Path(temp).iterdir()), [])
