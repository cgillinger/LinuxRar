"""Makes untrusted text safe to show. No Qt here."""

from __future__ import annotations

import re

# C0/C1 controls, bidi controls, line/paragraph separators, lone surrogates.
_UNSAFE = re.compile(
    "[\\x00-\\x1f\\x7f-\\x9f\\u061c\\u200e\\u200f\\u2028-\\u202e\\u2066-\\u2069\\ud800-\\udfff]"
)


def escape_text(text: str) -> str:
    """Make characters that could disguise a name visible."""
    return _UNSAFE.sub(lambda m: f"\\u{ord(m[0]):04x}", text)
