# Minimal GNU Make ports framework. It does not yet manage installed packages.
.PHONY: all fetch verify extract configure build stage install clean check-root
.DEFAULT_GOAL := build

PORTSDIR := $(abspath $(CURDIR)/../..)
DISTDIR ?= $(PORTSDIR)/distfiles
WORKDIR ?= $(HOME)/.cache/lfs-ports/$(PORTNAME)-$(PORTVERSION)
WRKSRC := $(WORKDIR)/$(PORTNAME)-$(PORTVERSION)
STAGEDIR := $(WORKDIR)/stage
DISTFILE := $(DISTDIR)/$(PORTNAME)-$(PORTVERSION).tar.gz
JOBS ?= 2

all: build

fetch:
	python3 "$(PORTSDIR)/Mk/fetch.py" "$(SOURCE_URL)" "$(SHA256)" "$(DISTFILE)"

verify:
	@test -f "$(DISTFILE)" || { echo "Missing $(DISTFILE); copy the pinned source archive into $(DISTDIR)." >&2; exit 1; }
	@printf '%s  %s\n' '$(SHA256)' '$(DISTFILE)' | sha256sum -c -

extract: verify
	@set -e; if [ ! -f "$(WRKSRC)/.lfs-ports-extracted" ]; then \
		mkdir -p "$(WORKDIR)"; tar -xzf "$(DISTFILE)" -C "$(WORKDIR)"; \
		touch "$(WRKSRC)/.lfs-ports-extracted"; \
	fi

configure: extract
	@if [ ! -f "$(WRKSRC)/Makefile" ]; then cd "$(WRKSRC)" && ./configure $(CONFIGURE_ARGS); fi

build: configure
	$(MAKE) -C "$(WRKSRC)" -j$(JOBS)

stage: build
	@mkdir -p "$(STAGEDIR)"
	$(MAKE) -C "$(WRKSRC)" DESTDIR="$(STAGEDIR)" install-nokeys
	@echo "Staged files: $(STAGEDIR)"

check-root:
	@test "$$(id -u)" = 0 || { echo 'Run make install as root inside the LFS system.' >&2; exit 1; }

install: check-root stage
	bash "$(CURDIR)/files/install.sh" "$(WRKSRC)" "$(CURDIR)/files" "$(STAGEDIR)"

clean:
	@echo "Build files are in $(WORKDIR). Remove that directory manually when no longer needed."
