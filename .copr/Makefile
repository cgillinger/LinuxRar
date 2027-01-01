# For COPR's "make srpm" method, which runs as root in a mock chroot:
#     make -f .copr/Makefile srpm outdir=FOLDER spec=packaging/day41.spec
# See packaging/COPR.md.

top_src := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))..)
spec ?=

.PHONY: srpm
srpm:
	@[ -n "$(outdir)" ] || { echo "outdir is not set" >&2; exit 2; }
	command -v git >/dev/null || dnf -y install git-core
	command -v rpmbuild >/dev/null || dnf -y install rpm-build
	set -eu; \
	spec="$(spec)"; [ -f "$$spec" ] || spec="$(top_src)/packaging/day41.spec"; \
	top=$$(mktemp -d); trap 'rm -rf -- "$$top"' EXIT; \
	mkdir -p "$$top/SOURCES" "$(outdir)"; \
	out=$$(CDPATH='' cd -- "$(outdir)" && pwd); \
	export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0="$(top_src)"; \
	version=$$(sh "$(top_src)/packaging/make-source.sh" "$$top/SOURCES"); \
	: "COPR rebuilds the SRPM without our --define, so the spec inside must carry the version."; \
	{ echo "%global pkg_version $$version"; cat -- "$$spec"; } > "$$top/day41.spec"; \
	rpmbuild -bs --define "_topdir $$top" --define "_srcrpmdir $$out" \
		--define "pkg_version $$version" --define "_buildhost localhost" "$$top/day41.spec"
