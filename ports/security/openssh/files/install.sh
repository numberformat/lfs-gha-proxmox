#!/usr/bin/env bash
set -euo pipefail
source_dir=${1:?missing OpenSSH build directory}
files_dir=${2:?missing port files directory}
stage_dir=${3:?missing staged files directory}
[[ $(id -u) == 0 ]] || { echo 'Install as root inside the LFS guest.' >&2; exit 1; }
for path in /usr/sbin/sshd /usr/bin/ssh /etc/ssh/sshd_config /usr/lib/systemd/system/sshd.service; do
    [[ ! -e "$path" && ! -L "$path" ]] || { echo "Refusing to overwrite $path" >&2; exit 1; }
done
while IFS= read -r -d '' file; do
    target=/${file#"$stage_dir"/}
    [[ ! -e "$target" && ! -L "$target" ]] || {
        echo "Refusing to overwrite $target" >&2; exit 1;
    }
done < <(find "$stage_dir" \( -type f -o -type l \) -print0)
if getent passwd sshd >/dev/null || getent group sshd >/dev/null; then
    echo 'The sshd account or group already exists; refusing to change it.' >&2
    exit 1
fi
groupadd -r sshd
useradd -r -g sshd -d /var/lib/sshd -s /bin/false -c 'SSH privilege separation' sshd
install -d -o root -g sys -m 700 /var/lib/sshd
make -C "$source_dir" install-nokeys
install -m 600 "$files_dir/sshd_config" /etc/ssh/sshd_config
install -m 644 "$files_dir/sshd.service" /usr/lib/systemd/system/sshd.service
echo 'OpenSSH installed. Add an authorized public key, then enable sshd with systemctl.'
