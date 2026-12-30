# LinuxRar – native RAR archive manager GUI for Linux

[![Status: planning](https://img.shields.io/badge/status-planning-orange)](#project-status)
[![Platform: Linux](https://img.shields.io/badge/platform-Linux%20x86--64-blue?logo=linux&logoColor=white)](#planned-features)
[![Primary target: Fedora](https://img.shields.io/badge/primary%20target-Fedora-51A2DA?logo=fedora&logoColor=white)](#planned-features)
[![Last commit](https://img.shields.io/github/last-commit/cgillinger/LinuxRar)](https://github.com/cgillinger/LinuxRar/commits/main)
[![Open issues](https://img.shields.io/github/issues/cgillinger/LinuxRar)](https://github.com/cgillinger/LinuxRar/issues)
[![Stars](https://img.shields.io/github/stars/cgillinger/LinuxRar)](https://github.com/cgillinger/LinuxRar/stargazers)

**LinuxRar aims to be a native graphical archive manager for Linux that creates, extracts, encrypts and repairs RAR archives using RARLAB's official `rar` command-line engine.** It is meant for people who own a WinRAR license, have moved to Linux, and want a desktop application without Wine or Windows binaries.

## Project status

**Planning. There is no usable application yet.** The feasibility study is under way, and the features below are goals, not working functionality. Watch the repository to follow progress.

## Planned features

- **Full RAR workflow:** create, open, extract, update, rename, test and comment archives
- **Recovery and repair:** recovery records, recovery volumes, repair of damaged archives and reconstruction of missing volumes
- **Compression control:** compression levels, large dictionaries, solid archives, multithreading, split volumes and saved profiles
- **Encryption:** AES-256 with optional file name encryption, without exposing passwords in process lists or logs
- **Your own license:** uses an existing `rarreg.key` through RARLAB's normal license mechanism
- **More formats:** ZIP, 7z, TAR (gz, bz2, xz, zst), GZIP, Zstandard and read-only ISO
- **Desktop integration:** Wayland, KDE Plasma with Dolphin, and GNOME with Files (Nautilus)
- **Private by design:** no telemetry, no ads and no required network connection
- **Languages:** English and Swedish

## FAQ

### Is there a WinRAR for Linux?

RARLAB publishes RAR for Linux as a command-line program, not as a graphical application. LinuxRar is intended to provide an independent graphical interface on top of it.

### Will LinuxRar include the RAR engine?

No. RAR is proprietary software. You will install it yourself from the [official RARLAB download page](https://www.rarlab.com/download.htm), and its own license terms apply.

### Will it bypass the RAR license?

No. LinuxRar will not reimplement, modify or circumvent RAR's compression or license validation.

## Contributing

Ideas and use cases are welcome as [issues](https://github.com/cgillinger/LinuxRar/issues). Never attach a `rarreg.key` file, a password or a private archive to an issue.

## Disclaimer

LinuxRar is an independent project. It is not affiliated with, endorsed by or sponsored by RARLAB or win.rar GmbH. RAR and WinRAR are names belonging to their respective owners.
