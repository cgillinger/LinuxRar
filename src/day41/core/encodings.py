"""Code pages that the names in old archives can be read in (ADR 0013)."""

# Names that both iconv, which libarchive converts with, and Python know.
NAME_ENCODINGS = (
    "CP437",
    "CP850",
    "CP852",
    "CP866",
    "CP1250",
    "CP1251",
    "CP1252",
    "ISO-8859-1",
    "ISO-8859-2",
    "ISO-8859-15",
    "SHIFT_JIS",
    "GBK",
    "BIG5",
    "EUC-KR",
)
