# The version is the package's own; packaging/build-rpm.sh passes it in.
%{!?pkg_version:%{error:pkg_version is not defined; use packaging/build-rpm.sh}}
%global app_id io.github.cgillinger.day41

Name:           day41
Version:        %{pkg_version}
Release:        1%{?dist}
Summary:        Graphical manager for RAR archives
# The word list for passwords is CC-BY-4.0.
License:        MIT AND CC-BY-4.0
URL:            https://github.com/cgillinger/day41
Source0:        %{name}-%{version}.tar.gz

BuildArch:      noarch
BuildRequires:  python3-devel
BuildRequires:  pyproject-rpm-macros
BuildRequires:  desktop-file-utils
BuildRequires:  appstream

Requires:       hicolor-icon-theme
Requires:       shared-mime-info
# ZIP, TAR, 7z and the other formats.
Requires:       libarchive
Requires:       7zip
# notify-send, for telling when a long job is done.
Requires:       libnotify
# For the sound when a job is done; without them the desktop's beep is used.
Recommends:     pipewire-utils
Recommends:     sound-theme-freedesktop
# Tools → Scan archive for viruses. Fedora does not enable the freshclam service by itself:
# the scan tells the user the one command that fetches the signatures.
Recommends:     clamav
Recommends:     clamav-freshclam
# The menu in GNOME's Files, only where that is installed.
Recommends:     (nautilus-python if nautilus)
# The icons are SVG files.
Requires:       qt6-qtsvg

%description
Day 41 is a graphical interface for creating, opening, extracting, testing and
repairing RAR archives, with a layout that users of WinRAR will recognise. It
also handles ZIP, 7z, TAR and other formats, and adds a submenu to Dolphin's
context menu.

RAR needs RARLAB's rar program, which is proprietary software with its own
license. rar is not part of this package and is not installed with it: download
"RAR for Linux" from https://www.rarlab.com/download.htm.

Day 41 is an independent project, not affiliated with RARLAB or win.rar GmbH.

%prep
%autosetup
# Fedora ships all of PySide6 as one distribution named PySide6.
sed -i 's/PySide6-Essentials/PySide6/' pyproject.toml

%generate_buildrequires
%pyproject_buildrequires

%build
%pyproject_wheel

%install
%pyproject_install
%pyproject_save_files -l day41
install -Dpm0644 data/%{app_id}.desktop -t %{buildroot}%{_datadir}/applications
install -Dpm0644 data/%{app_id}.metainfo.xml -t %{buildroot}%{_metainfodir}
install -Dpm0644 data/servicemenus/*.desktop -t %{buildroot}%{_datadir}/kio/servicemenus
install -Dpm0644 data/nautilus/day41_menu.py -t %{buildroot}%{_datadir}/nautilus-python/extensions
install -Dpm0644 src/day41/resources/day41.svg \
    %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/%{app_id}.svg

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/%{app_id}.desktop
appstreamcli validate --no-net %{buildroot}%{_metainfodir}/%{app_id}.metainfo.xml
%pyproject_check_import

%files -f %{pyproject_files}
%doc README.md
%{_bindir}/day41
%{_datadir}/applications/%{app_id}.desktop
%{_datadir}/icons/hicolor/scalable/apps/%{app_id}.svg
%{_datadir}/kio/servicemenus/%{app_id}.*.desktop
# Owned here too: nautilus-python need not be installed.
%dir %{_datadir}/nautilus-python
%dir %{_datadir}/nautilus-python/extensions
%{_datadir}/nautilus-python/extensions/day41_menu.py
%{_metainfodir}/%{app_id}.metainfo.xml

%changelog
* Fri Jan 01 2027 cgillinger <https://github.com/cgillinger/day41> - 0.12.0-1
- 7z and ZIP volumes, editing 7z and TAR, fast search in packed files, Benchmark, toolbar buttons, themes, settings export, ClamAV recommended

* Fri Jan 01 2027 cgillinger <https://github.com/cgillinger/day41> - 0.11.0-1
- Wizard, Info on disk, reports and print, convert archives, Linux SFX, virus scan

* Fri Jan 01 2027 cgillinger <https://github.com/cgillinger/day41> - 0.10.0-1
- Session password, Security and Integration settings, error log, help topics, time filters

* Fri Jan 01 2027 cgillinger <https://github.com/cgillinger/day41> - 0.9.0-1
- Folder tree, favorites and history, disk list, address list, select by mask, column choice, flat and list view

* Fri Jan 01 2027 cgillinger <https://github.com/cgillinger/day41> - 0.8.0-1
- Name encoding for old archives, ask before overwrite, volume set repair, unpack limits for ZIP/7z/TAR, Shift+Del, comment from disk

* Fri Jan 01 2027 cgillinger <https://github.com/cgillinger/day41> - 0.7.0-1
- Nautilus menu, drag out of archives, no sleep on GNOME, Dolphin menu order

* Fri Jan 01 2027 cgillinger <https://github.com/cgillinger/day41> - 0.6.0-1
- A first start that copes with every mishap, and a warning about an old rar

* Fri Jan 01 2027 cgillinger <https://github.com/cgillinger/day41> - 0.5.0-1
- Find in files and archives, and a Settings window

* Thu Dec 31 2026 cgillinger <https://github.com/cgillinger/day41> - 0.4.0-1
- ZIP, 7z, TAR and other formats

* Thu Dec 31 2026 cgillinger <https://github.com/cgillinger/day41> - 0.3.1-1
- Progress while an archive is copied, and support for rclone mounts

* Thu Dec 31 2026 cgillinger <https://github.com/cgillinger/day41> - 0.3.0-1
- Sandbox around rar, sound or notification when done, and two fixes

* Thu Dec 31 2026 cgillinger <https://github.com/cgillinger/day41> - 0.2.1-1
- No automatic sleep during jobs, and a notification when a long job is done

* Thu Dec 31 2026 cgillinger <https://github.com/cgillinger/day41> - 0.2.0-1
- Password help, adding by drag and drop, and small fixes

* Thu Dec 31 2026 cgillinger <https://github.com/cgillinger/day41> - 0.1.1-1
- Show the Day 41 menu directly in Dolphin's right-click menu

* Thu Dec 31 2026 cgillinger <https://github.com/cgillinger/day41> - 0.1.0-1
- First public beta

* Wed Dec 30 2026 cgillinger <https://github.com/cgillinger/day41> - 0.0.1-1
- First package
