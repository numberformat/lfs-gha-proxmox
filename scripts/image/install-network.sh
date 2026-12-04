#!/usr/bin/env bash
# Install offline into a mounted LFS image, or into a disposable LFS guest.
set -euo pipefail
root=${1:?usage: install-network.sh LFS_ROOT CA_BUNDLE IMAGE_MANIFEST}
bundle=${2:?missing CA bundle}
manifest=${3:?missing image manifest}
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
root=${root%/}
digest=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["ca_bundle"]["sha256"])' "$manifest")
[[ $digest =~ ^[0-9a-f]{64}$ ]]
printf '%s  %s\n' "$digest" "$bundle" | sha256sum -c -

libexec=$root/usr/local/libexec/lfs-ports
install -d -m 755 "$root/etc/ssl/certs" "$root/etc/systemd/network" \
    "$root/etc/systemd/system/getty@tty1.service.d" "$root/usr/share/lfs-image" "$root/usr/bin" "$libexec"
install -m 644 "$bundle" "$root/etc/ssl/cert.pem"
ln -sfn ../cert.pem "$root/etc/ssl/certs/ca-certificates.crt"
install -m 644 "$manifest" "$root/usr/share/lfs-image/manifest.json"
install -m 644 "$script_dir/01-lfs-ethernet-dhcp.network" "$root/etc/systemd/network/"
ln -sfn /run/systemd/resolve/stub-resolv.conf "$root/etc/resolv.conf"
install -m 755 "$script_dir"/{bootstrap-ports.py,lfs-console-password.sh,lfs-setup} "$libexec/"
install -m 644 "$script_dir/../../ports/Mk/fetch.py" "$libexec/"
install -m 644 "$script_dir/lfs-console-password.service" "$root/etc/systemd/system/"
ln -sfn ../local/libexec/lfs-ports/lfs-setup "$root/usr/bin/lfs-setup"
ln -sfn ../local/libexec/lfs-ports/bootstrap-ports.py "$root/usr/bin/lfs-ports-bootstrap"
cat > "$root/etc/systemd/system/getty@tty1.service.d/lfs-console.conf" <<'GETTY'
[Service]
ExecStart=
ExecStart=-/usr/sbin/agetty --noclear --issue-file /run/lfs-image/issue - $TERM
GETTY

# Preserve the existing login file. Bash reads only the first of these files.
profile=$root/root/.bash_profile
if [[ ! -e $profile ]]; then
    for candidate in "$root/root/.bash_login" "$root/root/.profile"; do
        if [[ -f $candidate ]]; then
            profile=$candidate
            break
        fi
    done
fi
cat >> "$profile" <<'PROFILE'

# LFS console onboarding
if [[ $(tty 2>/dev/null) == /dev/tty1 && ! -e /var/lib/lfs-image/setup-complete ]]; then
    /usr/bin/lfs-setup
fi
PROFILE

# Replace the password hash entirely, so passwd -u cannot restore it.
sed -i 's/^root:[^:]*:/root:!:/' "$root/etc/shadow"
systemctl --root="${root:-/}" disable systemd-networkd.service systemd-resolved.service
systemctl --root="${root:-/}" enable lfs-console-password.service
