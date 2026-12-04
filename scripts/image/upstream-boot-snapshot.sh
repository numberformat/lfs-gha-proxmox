#!/usr/bin/env bash
# Source this in the adapter step before invoking the unchanged upstream test.
docker compose exec -T jhalfs bash -e -c '
    source /vagrant/jhalfs/jhalfs.sh
    umount -v "$LFS"
'
qemu_bin=$(mktemp -d)
trap 'rm -rf -- "$qemu_bin"' EXIT
cat > "$qemu_bin/qemu-system-x86_64" <<'SH'
#!/bin/sh
exec /usr/bin/qemu-system-x86_64 -snapshot -nic none "$@"
SH
chmod +x "$qemu_bin/qemu-system-x86_64"
export PATH="$qemu_bin:$PATH"
