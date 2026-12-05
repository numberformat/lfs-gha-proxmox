# LFS ports, initial prototype

This small GNU Make ports tree is an experiment inspired by FreeBSD Ports.
The first recipe builds OpenSSH 10.6p2 against a systemd LFS base. It expects
the pinned source archive in `distfiles/`; see that directory's README.
When the guest has network access and trusted CA certificates, `make fetch`
downloads the pinned source over HTTPS and checks its SHA-256. The default
`distfiles` directory is root-owned in an installed tree; unprivileged users
can set `DISTDIR` to a directory they own.

```sh
cd /usr/ports/security/openssh
make fetch    # only if the source archive is not already present
make verify
make build
make stage    # inspect the files under ~/.cache/lfs-ports/openssh-10.6p2/stage
```

As root inside a disposable or backed-up LFS guest, run `make install`. It
installs OpenSSH and a systemd unit, but does not create a login account, add a
public key, enable the service, or configure networking. It refuses to replace
an existing OpenSSH server or configuration. The installed SSH configuration
requires public-key authentication and rejects root SSH login. Configure a
regular user and their public key from the console, then run
`systemctl enable --now sshd`.

This is not yet a package manager: installed files are not tracked, and
dependency resolution, upgrades, and removal are not implemented. The framework
currently supports this one port; its steps and conventions can evolve as more
ports are added. Do not install it on a valuable system.
