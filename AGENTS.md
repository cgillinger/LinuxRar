# Working on LinuxRar

- Architecture decisions: `docs/architecture/`. Read ADR 0001 and 0002 before touching backends.
- Setup: `uv venv --python /usr/bin/python3 --system-site-packages .venv && uv pip install -e ".[dev]"`.
- Checks: `ruff check . && ruff format --check . && mypy && pytest`.
- Engine tests need RARLAB's `rar`: set `LINUXRAR_RAR=/path/to/rar`. They are skipped without it, and a skipped test verifies nothing.
- Never commit RARLAB binaries, `rarreg.key`, passwords or private archives.
- Never put a password in argv, logs, settings or exception text.
- Treat every archive, and every name in it, as hostile.
- Keep planned, implemented, tested and verified apart in docs and reports.
- Work on branches and merge to `main` when checks pass.
