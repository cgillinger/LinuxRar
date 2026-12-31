# ADR 0009: Password help

Status: accepted by the product owner; first released in 0.2.0 (2026-12-31).

- The purpose is that a user can get a strong password that can be remembered,
  and is told when their own is easy to guess.
- Words are drawn independently with Python's `secrets` from EFF's long list of
  7,776 words (CC BY 4.0, unchanged). A word may come twice.
- The list is the same for everyone and public. The strength is counted as if the
  attacker has it: about 12.9 bits a word, 77 bits for the standard six.
- Only the number of words can be chosen, 5 to 12. Four words (52 bits) fall below
  our own limit for "easy to guess" (60 bits). Twelve always fit in RAR's limit of
  127 characters.
- The check for easy passwords is a rough estimate. It **warns and never blocks**,
  and silence is not a promise that a password is strong.
- The made password is shown, so that it can be written down. It is never saved,
  logged or put in a profile.
- The words are English, because no Swedish list with a clear free license has
  been found.
