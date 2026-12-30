<img src="src/day41/resources/day41.svg" alt="Day 41 icon: a strapped stack of calendar pages showing 41" width="128" align="right">

# Day 41 – native RAR archive manager GUI for Linux

[![Status: early development](https://img.shields.io/badge/status-early%20development-orange)](#project-status)
[![Platform: Linux](https://img.shields.io/badge/platform-Linux%20x86--64-blue?logo=linux&logoColor=white)](#planned-features)
[![Primary target: Fedora](https://img.shields.io/badge/primary%20target-Fedora-51A2DA?logo=fedora&logoColor=white)](#planned-features)
[![Tested with: a real WinRAR key (obviously)](https://img.shields.io/badge/tested%20with-a%20real%20WinRAR%20key%20(obviously)-8455bd)](#wait-how-on-earth-does-that-work)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Last commit](https://img.shields.io/github/last-commit/cgillinger/day41)](https://github.com/cgillinger/day41/commits/main)
[![Open issues](https://img.shields.io/github/issues/cgillinger/day41)](https://github.com/cgillinger/day41/issues)
[![Stars](https://img.shields.io/github/stars/cgillinger/day41)](https://github.com/cgillinger/day41/stargazers)

> **We bought WinRAR! We are the heroes!**
>
> But then we happened to switch to Linux, and there we stood.
>
> Now it's time again: this Linux version works with your WinRAR key. In fact, it even **requires** it! (like old WinRAR did)

*Early development: there is no packaged release yet. See [Project status](#project-status).*

![Day 41 showing the contents of a RAR archive, with the buttons Add, Extract To, Test, Find and Info](docs/images/main-window.png)

## Why "Day 41"?

RARLAB lets you try RAR free for 40 days. Day 41 is the day the heroes buy a license.

The app does what old WinRAR did:

- **Days 1–40:** try everything without a key.
- **From day 41:** RARLAB's terms require a license. Without a key, Day 41 reminds you every time you start it. You can close the reminder and carry on, but you know what the heroes do.
- **With your key:** no reminder. Ever.

## Wait, how on earth does that work?

It is less mysterious than it sounds:

1. **RAR already exists for Linux.** RARLAB, the makers of WinRAR, publish an official `rar` program for Linux. It just has no windows or buttons.
2. **It is the same license.** RARLAB's license agreement covers RAR "and its Windows version - WinRAR". Home users may use their license on all computers they own; business users need one license per computer.
3. **Day 41 adds the missing part.** It will be the graphical interface, while RARLAB's own program does the compression and checks your key.

**Tested with a real WinRAR key (obviously).** A key bought for Windows in 2017 registers RAR 7.30 for Linux without any tricks.

**And no, this project does not steal WinRAR keys.** Day 41 is designed so that your key stays on your computer: it is only put where RARLAB's program looks for it, and is never sent to us or anyone else. The source code is public, so you will be able to check. Day 41 does not contain, share or generate keys, and it does not bypass the license check. No key? [Buy one from RARLAB](https://www.rarlab.com/).

## What is Day 41?

**Day 41 aims to be a native graphical archive manager for Linux that creates, extracts, encrypts and repairs RAR archives using RARLAB's official `rar` command-line engine.** It is meant for people who own a WinRAR license, have moved to Linux, and want a desktop application without Wine or Windows binaries.

## Project status

**Early development. There is no packaged release yet**, but it runs from the source code. Working today, tested against RARLAB's RAR 7.30 on Fedora:

- browse folders and archives in one window, with a layout WinRAR users will recognise
- create and update RAR archives: compression levels, dictionary, solid, volumes, recovery record, encryption
- extract everything or selected files, with overwrite prompts, and test archives
- repair damaged archives, add recovery records and rebuild missing volumes
- view and open files inside archives, delete, rename, comment and lock
- optionally keep Linux tags, extra permissions and sparse files, which plain RAR drops
- progress with pause and cancel
- import your WinRAR key, and the 40-day evaluation period

Everything else below is a goal, not working functionality.

### Install the RPM (Fedora)

*Coming with the first beta: there is no download yet.*

```sh
sudo dnf install ./day41-*.noarch.rpm
```

The package adds Day 41 to the application menu and a "Day 41" submenu to Dolphin's right-click menu. It does not include RARLAB's `rar`: download "RAR for Linux" from [rarlab.com](https://www.rarlab.com/download.htm) and copy `rar` and `unrar` to `/usr/local/bin` or `~/.local/bin`.

To build the package from a checkout (needs `rpm-build`, `python3-devel`, `pyproject-rpm-macros`, `python3-setuptools`, `python3-pyside6`, `desktop-file-utils`, `appstream`):

```sh
packaging/build-rpm.sh ~/rpms
```

### Run it from source

You need Python 3.12 or later, PySide6, and RARLAB's `rar` and `unrar` in your `PATH` ([download](https://www.rarlab.com/download.htm)).

```sh
git clone https://github.com/cgillinger/day41.git
cd day41
python3 -m venv .venv
.venv/bin/pip install .
.venv/bin/day41
```

## Planned features

- **Feels like home:** familiar layout, words and keyboard shortcuts for WinRAR users
- **Full RAR workflow:** create, open, extract, update, rename, test and comment archives
- **Recovery and repair:** recovery records, recovery volumes, repair of damaged archives and reconstruction of missing volumes
- **Compression control:** compression levels, large dictionaries, solid archives, multithreading, split volumes and saved profiles
- **Encryption:** AES-256 with optional file name encryption, without exposing passwords in process lists or logs
- **Your own license:** uses your existing WinRAR key (`rarreg.key`) through RARLAB's normal license mechanism
- **More formats:** ZIP, 7z, TAR (gz, bz2, xz, zst), GZIP, Zstandard and read-only ISO
- **Desktop integration:** Wayland, KDE Plasma with Dolphin, and GNOME with Files (Nautilus)
- **Private by design:** no telemetry, no ads and no required network connection
- **Languages:** English and Swedish

## FAQ

### Why are you messing about with licenses and all that jazz?

Because this project is specifically for all the dozens of us who actually paid for WinRAR. The rest of you can go and use 7-Zip like everybody else.

### So what do I actually get for paying?

The right to keep using it, and a clear conscience. We found no secret bonus features.

What the publisher, win.rar GmbH, says:

- Licenses are ["perpetual and valid for a lifetime"](https://www.win-rar.com/license-perpetual-subscription.html). No subscription.
- After the 40-day trial, using WinRAR without a license is "in violation of our EULA". Yes, even if nothing stops you.
- Buying one helps "support the further development and customer support".
- The same page says that staying up to date requires a paid Support & Maintenance Package with 12 months of upgrades and updates. If you have an older license, check with win.rar GmbH what applies to yours.
- The [license agreement](https://www.rarlab.com/license.htm) lets home users use their license on all computers they own. Business users need one per computer.

What it means in Day 41:

| | With a key | No key, days 1–40 | No key, from day 41 |
|---|---|---|---|
| Open, test and extract | Yes | Yes | Yes |
| Create, change and repair RAR | Yes | Yes | Yes, but RARLAB's terms require a license |
| Reminder at every start | No | No | Yes |
| Title bar | Peace and quiet | "evaluation copy, day N of 40" | "evaluation copy, evaluation period over" |

### Is there a WinRAR for Linux?

RARLAB publishes RAR for Linux as a command-line program, not as a graphical application. Day 41 is intended to provide an independent graphical interface on top of it.

### Will Day 41 include the RAR engine?

No. RAR is proprietary software. You will install it yourself from the [official RARLAB download page](https://www.rarlab.com/download.htm), and its own license terms apply.

### Will it bypass the RAR license?

No. Day 41 will not reimplement, modify or circumvent RAR's compression or license validation.

## Contributing

Ideas and use cases are welcome as [issues](https://github.com/cgillinger/day41/issues). Never attach a `rarreg.key` file, a password or a private archive to an issue.

## License

Day 41's own code is released under the [MIT License](LICENSE). RARLAB's `rar` program is separate, proprietary software with its own license.

## Disclaimer

Day 41 is an independent project. It is not affiliated with, endorsed by or sponsored by RARLAB or win.rar GmbH. RAR and WinRAR are names belonging to their respective owners.
