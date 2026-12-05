#!/usr/bin/env bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
state=/var/lib/lfs-image
install -d -m 700 "$state" /run/lfs-image
umask 077
# agetty reads this boot-local banner immediately before its login prompt.
exec > /run/lfs-image/issue
if [[ ! -e $state/root-password-set ]]; then
    password=$(python3 -c 'import secrets, string; print("".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(5)))')
    printf 'root:%s\n' "$password" | chpasswd
    printf '\nFirst login on this console\nUsername: root\nPassword: %s\n' "$password"
    printf 'Use this password at the login prompt. You will choose a replacement after login.\n'
elif [[ -e $state/setup-complete ]]; then
    # Allow DHCP to settle, even when the VM is connected to a different LAN.
    for ((attempt=0; attempt<30; attempt++)); do
        addresses=$(ip -o -4 addr show scope global | awk '{ sub(/\/.*/, "", $4); print $4 }')
        [[ -n $addresses ]] && break
        sleep 1
    done
    printf '\nHostname: %s\n' "$(hostname)"
    if [[ -z $addresses ]]; then
        printf 'No IPv4 address yet. Log in locally and run ip -4 addr.\n'
        exit 0
    fi
    if ! systemctl is-active --quiet sshd.service; then
        printf 'SSH is unavailable. Log in locally and check systemctl status sshd.\n'
        exit 0
    fi
    while IFS= read -r address; do
        printf 'IPv4: %s   Connect: ssh lfs@%s\n' "$address" "$address"
    done <<< "$addresses"
    ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
    if [[ -s $state/authorized_key.pub ]]; then
        printf 'SSH username: lfs (use the public key supplied at image build time)\n'
    elif [[ ! -e $state/ssh-password-shown ]]; then
        password=$(openssl rand -hex 16)
        printf 'lfs:%s\n' "$password" | chpasswd
        printf 'SSH username: lfs\nInitial SSH password: %s\n' "$password"
        printf 'Verify the host key shown above, then run passwd after connecting.\n'
        touch "$state/ssh-password-shown"
    fi
else
    exit 0
fi

