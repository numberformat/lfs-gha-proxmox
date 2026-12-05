#!/usr/bin/env bash
# Run on the Ubuntu builder after apt-get update and the upstream boot test.
set -euo pipefail
export LC_ALL=C
scratch=$(mktemp -d "$PWD/.image-inputs.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
(
    cd "$scratch"
    # APT checks the package against the digest in the authenticated Ubuntu index.
    apt-get download ca-certificates
    package=(ca-certificates_*.deb)
    test "${#package[@]}" -eq 1
    dpkg-deb -f "${package[0]}" Version > ca-version
    sha256sum "${package[0]}" > ca-package.sha256
    dpkg-deb -x "${package[0]}" package
    cat package/usr/share/ca-certificates/mozilla/*.crt > ca.pem
    test -s ca.pem
    python3 - <<'PY'
import hashlib
import json
import os
from pathlib import Path
import ssl

bundle = Path('ca.pem')
context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
context.load_verify_locations(cafile=str(bundle))
if not context.cert_store_stats()['x509_ca']:
    raise SystemExit('APT package did not provide CA certificates')
url = os.environ['LFS_PORTS_URL']
manifest = {
    'ca_bundle': {
        'source': 'Ubuntu authenticated APT ca-certificates package, Mozilla certificates',
        'version': Path('ca-version').read_text().strip(),
        'package_sha256': Path('ca-package.sha256').read_text().split()[0],
        'sha256': hashlib.sha256(bundle.read_bytes()).hexdigest(),
    },
    'ports': {'url': url, 'sha256': os.environ['LFS_PORTS_SHA256']} if url else None,
    'ssh_public_key': {
        'key': os.environ['LFS_SSH_PUBLIC_KEY'],
        'fingerprint': os.environ['LFS_SSH_KEY_FINGERPRINT'],
    } if os.environ.get('LFS_SSH_PUBLIC_KEY') else None,
}
Path('image-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
PY
)
docker compose exec -T jhalfs bash -e -c '
    source /vagrant/jhalfs/jhalfs.sh
    mount -v -a
    mountpoint -q "$LFS"
    bash /vagrant/scripts/image/install-network.sh "$LFS" "$1/ca.pem" "$1/image-manifest.json"
    umount -v "$LFS"
' bash "/vagrant/${scratch##*/}"
cp "$scratch/image-manifest.json" image-manifest.json
