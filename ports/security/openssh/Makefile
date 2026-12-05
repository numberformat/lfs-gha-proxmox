PORTNAME = openssh
PORTVERSION = 10.6p2
SHA256 = 9ae44872090cf2f06b3cf9ff147e7f16f309671340763ed2f99248398ae29d5b
SOURCE_URL = https://cdn.openbsd.org/pub/OpenBSD/OpenSSH/portable/openssh-10.6p2.tar.gz
CONFIGURE_ARGS = --prefix=/usr --sysconfdir=/etc/ssh \
	--with-privsep-path=/var/lib/sshd --with-default-path=/usr/bin \
	--with-superuser-path=/usr/sbin:/usr/bin --with-pid-dir=/run

include ../../Mk/ports.mk
