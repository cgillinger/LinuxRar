<img src="src/day41/resources/day41.svg" alt="Day 41 icon: a strapped stack of calendar pages showing 41" width="128" align="right">

# Day 41 – native RAR archive manager GUI for Linux

[![Status: public beta](https://img.shields.io/badge/status-public%20beta-yellow)](#project-status)
[![Latest beta](https://img.shields.io/github/v/release/cgillinger/day41?include_prereleases&label=latest%20beta&color=yellow)](https://github.com/cgillinger/day41/releases)
[![Platform: Linux](https://img.shields.io/badge/platform-Linux%20x86--64-blue?logo=linux&logoColor=white)](#what-it-does)
[![Primary target: Fedora](https://img.shields.io/badge/primary%20target-Fedora-51A2DA?logo=fedora&logoColor=white)](#what-it-does)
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

**The beta is out, and you are welcome to test it:** [download Day 41 0.12.0 beta for Fedora 44](https://github.com/cgillinger/day41/releases/tag/v0.12.0) or [run it from source](#run-it-from-source). Tell us what breaks in an [issue](https://github.com/cgillinger/day41/issues).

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
3. **Day 41 adds the missing part.** It is the graphical interface, while RARLAB's own program does the compression and checks your key.

**Tested with a real WinRAR key (obviously).** A key bought for Windows in 2017 registers RAR 7.30 for Linux without any tricks.

**And no, this project does not steal WinRAR keys.** Your key stays on your computer: it is only put where RARLAB's program looks for it, and is never sent to us or anyone else. The source code is public, so you can check. Day 41 does not contain, share or generate keys, and it does not bypass the license check.

**We don't sell WinRAR licenses.** Not here, not anywhere, and we earn nothing if you buy one. Licenses are sold by [RARLAB](https://www.rarlab.com/) through its official publisher, win.rar GmbH. If anyone offers you a WinRAR key in the name of Day 41, it isn't us.

## What is Day 41?

**Day 41 is a native graphical archive manager for Linux that creates, extracts, encrypts and repairs RAR archives using RARLAB's official `rar` command-line engine.** It also handles ZIP, 7z, TAR and other common formats, without `rar`. It is meant for people who own a WinRAR license, have moved to Linux, and want a desktop application without Wine or Windows binaries.

## What it does

- **Feels like home:** layout, words and keyboard shortcuts that WinRAR users recognise. Folders and archives share one window.
- **Create and update:** compression levels, dictionary size, solid archives, volumes, exclusions and saved profiles
- **Other formats too:** creates ZIP, 7z and TAR (GZ, BZ2, XZ, ZST), also 7z and ZIP in volumes, changes them, and opens ISO, CAB, ARJ, LZH, CPIO, DEB and RPM. These need no `rar` and no license. [Details](docs/architecture/0011-other-formats.md).
- **Extract and test:** everything or selected files, with overwrite prompts, pause and cancel. An archive that would fill the disk is stopped, whatever its format.
- **Work inside archives:** view, open, edit, delete, rename, comment, lock, copy and paste, drag files out to a file manager (RAR; ZIP has all but lock; 7z and TAR have delete, rename and add; the rest can be viewed and copied from)
- **The window:** folder tree, flat view, details or names-only list, your choice of columns, favorites, recent archives, selection by mask, and a filter field for the open archive
- **Old Windows archives:** file names stored in CP437, CP866, Windows-1251 or another code page can be read as they were meant (Options → Name encoding)
- **Find:** search by name, text or hex, in folders and inside archives; thousands of small `.gz` logs are searched in seconds
- **Your way:** choose and order the toolbar buttons, pick a light, dark or system theme, and carry settings, profiles and favorites to another computer with File → Export settings (never passwords or keys)
- **Tools:** a Wizard for unpacking, creating and adding; Convert archives between RAR, ZIP, 7z and TAR; Linux self-extractors with RARLAB's module, and removing the module from one; reports as text or HTML; printing the file list; a virus scan of the unpacked contents with ClamAV, which the RPM brings along; the scan tells you the one command that fetches its signatures; Benchmark measures the installed engine on a fixed data set (Day 41's own figures, not WinRAR's)
- **Repair (RAR):** recovery records, recovery volumes, repair of damaged archives and volume sets, and rebuilding of missing volumes, with a plain answer to what was saved. Open any volume of a set and Day 41 starts from the first and names the one that is missing; old `.r00` names work too.
- **Sandbox:** `rar` and the programs for other formats can only reach what they need for the job (Linux 6.2 or later), so a malicious archive that you open or extract cannot change your other files. [How it works and its limits](docs/architecture/0010-sandbox.md).
- **Encryption:** AES-256 for RAR, ZIP and 7z. RAR and 7z can hide the file names too. Passwords stay out of process lists and logs. Day 41 can make a password of random words that you can remember, and warns about ones that are easy to guess. A session password (Ctrl+P) is kept for the open archive until the window closes, and is never saved.
- **Better than plain RAR on Linux:** can keep file tags, extra permissions and sparse files, which `rar` drops without a word
- **Your own license:** imports your existing WinRAR key (`rarreg.key`)
- **Desktop:** application menu, a right-click menu in KDE's Dolphin and GNOME's Files, and Settings → Integration to make Day 41 the default for each format
- **Help:** built-in help topics (F1) in English and Swedish, and an error log that never holds passwords
- **Private:** no telemetry, no ads, no network connection needed
- **Languages:** English and Swedish

## Project status

**Day 41 is in public beta. The latest version is [0.12.0](https://github.com/cgillinger/day41/releases/tag/v0.12.0).** This is a hobby project. The functions above are tested against RARLAB's RAR 7.30 on Fedora 44. Use copies of important files until the beta has proved itself.

Not there yet:

- ACE archives, and CAB and LZH with compressed data (only stored samples are tested)
- split ZIP sets made by WinRAR (`.z01`) are read but not verified against a real one

The goal is everything WinRAR does that makes sense on Linux. The [checklist](docs/research/winrar-parity.md) shows what is done and what is left.

### Install the RPM (Fedora)

The package adds Day 41 to the application menu and a "Day 41" submenu to Dolphin's right-click menu. It also brings ClamAV for the virus scan (leave it out with `--setopt=install_weak_deps=False`); the virus signatures are fetched once you run `sudo systemctl enable --now clamav-freshclam`. It does not include RARLAB's `rar`, which is only needed for RAR archives. If you do not have it, Day 41 opens RARLAB's download page for you at the first start, finds the file you downloaded, shows you RARLAB's license, and installs it in your home folder if you accept. You can also download "RAR for Linux" from [rarlab.com](https://www.rarlab.com/download.htm) yourself and copy `rar` and `unrar` to `/usr/local/bin` or `~/.local/bin`.

**Coming, not yet available:** the intended way is through Fedora COPR, so that `dnf` also brings you updates:

```sh
sudo dnf copr enable cgillinger/day41
sudo dnf install day41
```

Until then, download the `.rpm` file from [the releases page](https://github.com/cgillinger/day41/releases) and install it:

```sh
sudo dnf install ~/Downloads/day41-0.12.0-1.fc44.noarch.rpm
```

The package is built for Fedora 44 and is not signed. To build it yourself from a checkout (needs `rpm-build`, `python3-devel`, `pyproject-rpm-macros`, `python3-setuptools`, `python3-pyside6`, `desktop-file-utils`, `appstream`):

```sh
packaging/build-rpm.sh ~/rpms
sudo dnf install ~/rpms/day41-*.noarch.rpm
```

### Run it from source

You need Python 3.12 or later and PySide6. For formats other than RAR you also need libarchive and `7z` (package `7zip`) from your distribution. If you do not have RARLAB's `rar`, Day 41 helps you get it.

```sh
git clone https://github.com/cgillinger/day41.git
cd day41
python3 -m venv .venv
.venv/bin/pip install .
.venv/bin/day41
```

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

### Can I buy a license from you?

No. Day 41 is free and we don't sell licenses. You buy yours from [RARLAB](https://www.rarlab.com/). Questions about payment, lost keys and what your license covers go to them too.

### Is there a WinRAR for Linux?

RARLAB publishes RAR for Linux as a command-line program, not as a graphical application. Day 41 is an independent graphical interface on top of it.

### Does Day 41 include the RAR engine?

No. RAR is proprietary software. You download it yourself from the [official RARLAB download page](https://www.rarlab.com/download.htm), and its own license terms apply. Day 41 can put the downloaded file in place for you.

### Does it bypass the RAR license?

No. Day 41 does not reimplement, modify or circumvent RAR's compression or license validation.

### The code is open, so can't I just rip out that nag screen about needing a license?

Sure. It's MIT, it's Python, it's one dialog. Nothing stops you.

But then you've lost the hero badge, and at that point you might as well use 7-Zip like everybody else. The whole point of Day 41 is that the heroes bought WinRAR. Without that, it's just another archive manager with a hole where the swagger used to be.

(Also: the reminder is Day 41 telling you what RARLAB's terms say. Removing the reminder doesn't remove the terms. Respect people's work. It really isn't that expensive.)

### Does the password maker give everyone the same words?

No. Every press of the button draws new words at random, with the operating system's secure random generator. What everyone shares is the list they are drawn from: 7,776 English words, published by the Electronic Frontier Foundation.

The list is meant to be public. The strength comes from the draw, and is counted as if an attacker already has the list. The standard six words give about 220 thousand billion billion combinations (77 bits).

- **Use the words as they come.** Swapping in your own, or pressing until you like the result, makes the password easier to guess.
- **Write it down.** Day 41 does not save it, and files with a lost password cannot be recovered.

## Contributing

Ideas and use cases are welcome as [issues](https://github.com/cgillinger/day41/issues). Never attach a `rarreg.key` file, a password or a private archive to an issue.

## License

Day 41's own code is released under the [MIT License](LICENSE). The word list for passwords is [EFF's long word list](https://www.eff.org/dice) by the Electronic Frontier Foundation, unchanged, under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). RARLAB's `rar` program is separate, proprietary software with its own license.

## Disclaimer

Day 41 is an independent project. It is not affiliated with, endorsed by or sponsored by RARLAB or win.rar GmbH. RAR and WinRAR are names belonging to their respective owners.
