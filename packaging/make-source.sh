#!/bin/sh
# Print the package version of this checkout, and with a folder also write the
# source tarball that the spec expects there:
#     packaging/make-source.sh [SOURCES_FOLDER]
# Shared by build-rpm.sh, .copr/Makefile and the release workflow.
set -eu

[ $# -le 1 ] || { echo "usage: $0 [SOURCES_FOLDER]" >&2; exit 2; }
src=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
version=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$src/src/day41/__init__.py")
[ -n "$version" ] || { echo "no version found" >&2; exit 1; }

if [ $# -eq 1 ]; then
    dest=$(CDPATH='' cd -- "$1" && pwd)
    # Tracked and new files; ignored ones (keys, engine downloads) never go in.
    cd "$src"
    git ls-files -z --cached --others --exclude-standard |
        tar --null --files-from=- --transform "s,^,day41-$version/," \
            -czf "$dest/day41-$version.tar.gz"
fi
echo "$version"
