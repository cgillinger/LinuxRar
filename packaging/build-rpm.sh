#!/bin/sh
# Build the RPM from this checkout: packaging/build-rpm.sh OUTPUT_FOLDER
# Extra rpmbuild options can be given in RPMBUILD_OPTS.
set -eu

[ $# -eq 1 ] || { echo "usage: $0 OUTPUT_FOLDER" >&2; exit 2; }
mkdir -p -- "$1"
out=$(CDPATH='' cd -- "$1" && pwd)
src=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
version=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$src/src/day41/__init__.py")
[ -n "$version" ] || { echo "no version found" >&2; exit 1; }

top=$(mktemp -d)
trap 'rm -rf -- "$top"' EXIT
mkdir "$top/SOURCES"
# Tracked and new files; ignored ones (keys, engine downloads) never go in.
cd "$src"
git ls-files -z --cached --others --exclude-standard |
    tar --null --files-from=- --transform "s,^,day41-$version/," \
        -czf "$top/SOURCES/day41-$version.tar.gz"

# shellcheck disable=SC2086
rpmbuild -bb ${RPMBUILD_OPTS:-} --define "_topdir $top" --define "pkg_version $version" --define "_buildhost localhost" \
    "$src/packaging/day41.spec"
cp -- "$top"/RPMS/noarch/*.rpm "$out/"
ls -l -- "$out"/*.rpm
