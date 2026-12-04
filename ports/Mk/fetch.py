#!/usr/bin/env python3
"""Fetch one pinned HTTPS source using the system's certificate trust."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import urllib.parse
import urllib.request


class InvalidPin(ValueError):
    pass


class HTTPSRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != 'https':
            raise ValueError('refusing non-HTTPS redirect')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, expected, output):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None:
        raise InvalidPin('source URL must use HTTPS without user information')
    if len(expected) != 64 or any(c not in '0123456789abcdef' for c in expected):
        raise InvalidPin('expected SHA-256 must be 64 lowercase hex digits')
    output = Path(output)
    if output.exists() or output.is_symlink():
        raise SystemExit(f'{output} already exists; use make verify')
    output.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    temporary = None
    try:
        opener = urllib.request.build_opener(HTTPSRedirects())
        with opener.open(url, timeout=60) as response, tempfile.NamedTemporaryFile(
            dir=output.parent, prefix='.lfs-ports-', delete=False
        ) as stream:
            temporary = Path(stream.name)
            while chunk := response.read(1024 * 1024):
                digest.update(chunk)
                stream.write(chunk)
        if digest.hexdigest() != expected:
            raise ValueError('downloaded file failed SHA-256 verification')
        # Linking fails rather than overwriting if another process created it.
        os.link(temporary, output)
        print(f'Verified {output}')
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    if len(sys.argv) != 4:
        raise SystemExit('usage: fetch.py HTTPS_URL SHA256 OUTPUT')
    try:
        download(*sys.argv[1:])
    except InvalidPin as error:
        raise SystemExit(str(error)) from error


if __name__ == '__main__':
    main()
