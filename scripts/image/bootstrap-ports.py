#!/usr/bin/env python3
"""Install a pinned, HTTPS-delivered lfs-ports tree."""
import argparse
from contextlib import closing, contextmanager
import fcntl
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import tempfile

from fetch import download


def extract_tree(archive, staging):
    roots = set()
    seen = set()
    with tarfile.open(archive, 'r:gz') as source:
        for member in source:
            name = PurePosixPath(member.name)
            if name.is_absolute() or '..' in name.parts or not name.parts:
                raise ValueError(f'unsafe path: {member.name}')
            if name in seen or not (member.isdir() or member.isreg()) or member.issparse():
                raise ValueError(f'unsupported archive entry: {member.name}')
            seen.add(name)
            roots.add(name.parts[0])
            target = staging.joinpath(*name.parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with closing(source.extractfile(member)) as data, target.open('xb') as output:
                    shutil.copyfileobj(data, output)
                target.chmod(0o755 if member.mode & 0o111 else 0o644)
    if len(roots) != 1:
        raise ValueError('archive must contain one top-level directory')
    tree = staging / roots.pop()
    if not (tree / 'security/openssh/Makefile').is_file():
        raise ValueError('archive does not contain the expected OpenSSH port')
    return tree


def install(url, digest, destination):
    with open_directory(destination.parent) as directory:
        # Serialize publication and leave the destination absent on failure.
        fcntl.flock(directory, fcntl.LOCK_EX)
        if os.path.lexists(destination):
            raise ValueError(f'{destination} already exists')
        with tempfile.TemporaryDirectory(prefix='.lfs-ports-', dir=destination.parent) as temp:
            staging = Path(temp)
            archive = staging / 'download.tar.gz'
            download(url, digest, archive)
            unpack = staging / 'unpack'
            unpack.mkdir()
            tree = extract_tree(archive, unpack)
            with (tree / '.lfs-archive-pin.json').open('x') as record:
                json.dump({'url': url, 'sha256': digest}, record)
                record.write('\n')
            tree.rename(destination)


@contextmanager
def open_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        yield fd
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url')
    parser.add_argument('--sha256')
    parser.add_argument('--destination', type=Path, default=Path('/usr/ports'))
    args = parser.parse_args()
    if (args.url is None) != (args.sha256 is None):
        parser.error('supply both --url and --sha256')
    url, digest = args.url, args.sha256
    if url is None:
        config = json.loads(Path('/usr/share/lfs-image/manifest.json').read_text())
        url, digest = (config.get('ports') or {}).get('url'), (config.get('ports') or {}).get('sha256')
    if not url or not digest:
        parser.error('no archive is configured, supply --url and --sha256')
    try:
        install(url, digest, args.destination)
    except (ValueError, OSError, tarfile.TarError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
