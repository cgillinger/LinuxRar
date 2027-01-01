#!/bin/sh
# Prove a built RPM in a clean Fedora 44 container (rootless podman):
#     packaging/prove-rpm.sh RPM_FOLDER RARLINUX_TARBALL [OUT_FOLDER]
# Installs the RPM, checks the desktop files and default applications, runs the
# test suite against the installed package as an ordinary user, installs rar
# through Day 41's own installer, runs the suite again with the engine, and the
# real first-start test. Needs the network for dnf and pip. About ten minutes.
set -eu
[ $# -ge 2 ] || { echo "usage: $0 RPM_FOLDER RARLINUX_TARBALL [OUT_FOLDER]" >&2; exit 2; }
rpms=$(CDPATH='' cd -- "$1" && pwd)
tarball=$(CDPATH='' cd -- "$(dirname -- "$2")" && pwd)/$(basename -- "$2")
out=${3:-$(mktemp -d)}; mkdir -p -- "$out"; out=$(CDPATH='' cd -- "$out" && pwd)
src=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)

cat > "$out/inside.sh" <<'INSIDE'
#!/bin/bash
set -u
sum=/out/summary.txt; : > "$sum"
say() { echo "$*" | tee -a "$sum"; }
step() { if "$@" >/out/"$name".log 2>&1; then say "ok   $name"; else say "FAIL $name (exit $?) see $name.log"; fi; }
app=io.github.cgillinger.day41
name=install; step dnf install -y -q /in/rpm/*.rpm python3-pytest python3-pip xdg-utils desktop-file-utils shared-mime-info util-linux
name=help; step day41 --help
name=desktop-validate; step desktop-file-validate /usr/share/applications/$app.desktop
update-desktop-database /usr/share/applications >/dev/null 2>&1
for m in application/vnd.rar application/zip application/x-7z-compressed application/x-compressed-tar; do
  got=$(XDG_DATA_DIRS=/usr/share xdg-mime query default "$m" 2>/dev/null)
  [ "$got" = "$app.desktop" ] && say "ok   default app for $m" || say "FAIL default app for $m: '$got'"
done
[ -f /usr/share/icons/hicolor/scalable/apps/$app.svg ] && say "ok   icon" || say "FAIL icon missing"
ls /usr/share/kio/servicemenus/$app.*.desktop >/dev/null 2>&1 && say "ok   dolphin menus" || say "FAIL dolphin menus missing"
[ -f /usr/share/nautilus-python/extensions/day41_menu.py ] && say "ok   nautilus menu" || say "FAIL nautilus menu missing"
python3 -c "import day41; print('installed', day41.__file__, day41.__version__)" | tee -a "$sum"
useradd -m tester
install -d -o tester /home/tester/suite
cp -r /in/src/tests /in/src/data /in/src/packaging /in/src/pyproject.toml /home/tester/suite/; chown -R tester /home/tester/suite
as_tester() { setpriv --reuid=tester --regid=tester --init-groups --reset-env env HOME=/home/tester QT_QPA_PLATFORM=offscreen PATH=/home/tester/.local/bin:/usr/bin:/bin "$@"; }
name=pytest-qt; step as_tester python3 -m pip install -q --user pytest-qt
name=rar-missing; step as_tester python3 -c "from day41.backends.rar.install import RarInstaller; assert RarInstaller().missing()"
name=suite-without-rar; step as_tester bash -c 'cd /home/tester/suite && python3 -m pytest -q -p no:cacheprovider -rs -m "not engine" tests'
tail -1 /out/suite-without-rar.log | tee -a "$sum"
name=first-run-real; step as_tester bash -c 'cd /home/tester/suite && DAY41_RAR_PACKAGE=/in/rar/package.tar.gz python3 -m pytest -q -p no:cacheprovider -rs tests/integration/test_first_run_real.py'
tail -1 /out/first-run-real.log | tee -a "$sum"
name=install-rar-via-day41; step as_tester python3 -c "
from pathlib import Path
from day41.backends.rar.install import RarInstaller
from day41.backends.rar.engine import locate
i = RarInstaller(); p = i.read(Path('/in/rar/package.tar.gz')); print('known', p.known)
i.install(p); e = locate(); print(e.path, e.version); assert e.version >= (7, 30)"
tail -1 /out/install-rar-via-day41.log | tee -a "$sum"
name=suite-with-rar; step as_tester bash -c 'cd /home/tester/suite && python3 -m pytest -q -p no:cacheprovider -rs tests'
tail -1 /out/suite-with-rar.log | tee -a "$sum"
grep -h "^SKIPPED" /out/suite-with-rar.log | sed 's/^SKIPPED \[[0-9]*\] //' | sort | uniq -c | sort -rn >> "$sum"
grep -c "^FAIL" "$sum" >/dev/null && say "RESULT: some steps failed" || say "RESULT: all steps passed"
INSIDE

podman run --rm \
    -v "$out:/out:Z" -v "$rpms:/in/rpm:ro,Z" -v "$tarball:/in/rar/package.tar.gz:ro,Z" -v "$src:/in/src:ro,Z" \
    registry.fedoraproject.org/fedora:44 bash /out/inside.sh
echo "logs in $out"
