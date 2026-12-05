# First boot of the Proxmox LFS image

Run **linux-proxmox** in **build** mode on the configured runner. Supply
`ports_url` and `ports_sha256` together if you have an independently verified
release pin to override the checked-in default. The local adapter accepts the
same pair as `--ports-url` and `--ports-sha256`, or as `LFS_PORTS_URL` and
`LFS_PORTS_SHA256`. Use a public HTTPS URL without credentials or secret query
parameters. When both values are blank, the build uses the immutable archive
and SHA-256 recorded in `scripts/image/ports-pin.json`.
The adapter reads `~/.ssh/id_ed25519.pub` from the Mac runner when present.
Set `LFS_SSH_PUBLIC_KEY_PATH` as a GitHub repository variable, or pass
`--ssh-public-key` to the local adapter, to select a different public key.
Its public contents and fingerprint are recorded in the build manifest. The
private key stays on the Mac. If no default public key is available, setup uses
the generated-password path below. Commit the reviewed source before invoking
the adapter because it uploads a Git archive of the commit.

Import `build_dir.img` as the first VirtIO disk of a new SeaBIOS VM. Attach
a **VirtIO** Ethernet NIC to a network that offers IPv4 DHCP and allows the
required HTTPS downloads. Open the Proxmox **Console** (VGA, guest tty1).

1. Read the initial root username and one-time generated password from the
   console. Log in and choose a replacement password when
   prompted. Anyone with access to this first-boot console can see and use the
   displayed credential. Restrict access to the VM console accordingly.
   The login banner lives under `/run` and is cleared on reboot.
2. Confirm setup. It enables DHCP and DNS, downloads and verifies the pinned
   archive, builds and installs OpenSSH from its port, and reboots. If you
   decline, run `lfs-setup` from the root VGA console when ready. If a step
   fails, resolve the reported error and retry. A partial OpenSSH installation
   may require reconciling files before the port's conflict checks pass.
3. After reboot, the console shows the hostname, IPv4 address, SSH command,
   and host-key fingerprint. If a public key was supplied, connect as `lfs`
   with its matching Mac private key and verify the host fingerprint. If no
   key was supplied, the console displays an initial `lfs` password. Log in
   using that password and change it with `passwd`. If you miss or lose the
   initial password, log in as root on the console and run `passwd lfs`.
   Root SSH login is disabled. Use `su -` with the root password you chose at
   the console when you need a root shell.

The image enables one DHCP client per matching VirtIO Ethernet NIC when
you approve setup. It accepts routes and DNS advertised by the DHCP server.
With multiple NICs, each can contribute routes and DNS. The display lists
all global IPv4 addresses. To use a single NIC, attach only that NIC during setup
or put a per-name policy with an earlier filename in
`/etc/systemd/network/`. A link that should remain unmanaged needs its own
earlier matching policy. Use `networkctl status`, `ip -4 route`, and
`resolvectl status` to inspect the resulting configuration.

## Pins and trust

The tree archive is a gzip-compressed tar with one top-level directory
containing `security/openssh/Makefile` and only regular files and directories.
The expected digest must come from a
trusted channel independent of the archive download. The helper checks HTTPS
certificate and hostname validation and hashes the archive before extraction.
The installed tree records the URL and digest in `.lfs-archive-pin.json`.
The standalone helper is available as `lfs-ports-bootstrap`; use
`--url`, `--sha256`, and `--destination` to download a tree independently
of onboarding. It refuses to overwrite an existing destination.

The final Ubuntu builder downloads `ca-certificates` through APT using the
authenticated package index refreshed by the upstream boot-test dependency
step. APT checks the Debian package against that index, and the adapter
constructs the PEM bundle from the package's Mozilla CA certificates. The
installer verifies the bundle against the recorded SHA-256. The image manifest
at `/usr/share/lfs-image/manifest.json` and the exported build manifest record
the package version, package digest, bundle digest, and configured tree pin.
The build uses the authenticated package available at build time.
For an existing guest, obtain an updated bundle through the same authenticated
package process or another trusted distribution channel, verify its independently
recorded digest, and replace `/etc/ssl/cert.pem`. The Debian-compatible
`/etc/ssl/certs/ca-certificates.crt` path links to that file. Keep the guest
clock accurate for certificate checking.

## Build and resume

The fork enables VirtIO networking in the generated jhalfs kernel recipe in
`part4`. The upstream boot test runs against the baseline image with an
ephemeral QEMU snapshot and no NIC. The adapter then installs the customization
offline, unmounts the filesystem, and boots the resulting disk with a VirtIO NIC
in a second snapshot. That test checks console onboarding and the network
before final checkpoint saves and artifact export. Its password changes and
DHCP lease stay in the snapshot. The upstream workflow remains available
independently.

Earlier checkpoint boundaries stay in place. If the final build or either
boot test fails, resume `part4` from the same committed checkout and run ID
after fixing the environment. The runner reuses the recorded tree pin. A code
change requires a new run because checkpoints are keyed by commit. A failure
during or after final checkpoint writes may leave immutable final checkpoints
that prevent replay with the same run ID.

## Verification scope

The unit suites cover the adapter's final test and export ordering, digest
mismatch, archive traversal and links, and the upstream sync path. The
interactive integration test on a disposable QEMU overlay of an existing
x86-64 LFS artifact verified first console login, password replacement, and
that declining setup keeps networking off. It also verified VirtIO DHCP,
the IPv4 default route, DNS, and a certificate-verified public HTTPS download.
A controlled HTTPS server delivered the pinned test tree and a modified copy.
The intended tree passed verification and extracted successfully. The modified
copy failed the SHA-256 check and left no installed tree.
After approving setup, a disposable guest built OpenSSH from the test tree,
rebooted, displayed its hostname, IPv4 address, credentials and host-key
fingerprint, and accepted an SSH password login after fingerprint verification.
The integration test used a local test CA in addition to the Mac trust bundle
and an existing image copy. Its QEMU CPU model was set to `max` to support the
existing image's GMP library. A full new Proxmox workflow run and its
APT-sourced CA provisioning remain unverified.

The `ports/` directory in this checkout contains the OpenSSH recipe. The
default pin refers to an immutable commit archive in `numberformat/lfs-ports`.
To update it, review the port commit, download its HTTPS archive, compare its
contents with that commit, and independently record the archive SHA-256 in
`scripts/image/ports-pin.json`. The Git SSH clone address is not an archive
input.

For a long-running local integration command, use
`python3 tests/proxmox/monitor-command.py --log /tmp/lfs-test.log -- COMMAND`.
The monitor reports log growth each minute and terminates the command after
ten minutes without output. It creates the log with owner-only permissions
because console test output can contain generated credentials. Choose a new
log path for each run. If the test writes progress to its own file, add
`--progress-log /tmp/lfs-guest.log` before `--`. Tune the intervals with `--interval` and
`--idle-timeout` for your environment.
