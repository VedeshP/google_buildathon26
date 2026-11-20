"""Strip personal data before storing evidence. Never strips amounts or UPI IDs."""

from __future__ import annotations

import re

_EMAIL = re.compile(r"\b[\w.+\-]+@[\w\-]+\.[\w.\-]+\b")
# Indian mobile numbers, optional +91 / 0 prefix. Not when followed by "@" (that is a VPA).
_PHONE = re.compile(r"(?<![\w@.])(?:\+91[\s\-]?|0)?[6-9]\d{4}[\s\-]?\d{5}(?![\w@])")
# 13-19 digit card-like numbers, optionally grouped by spaces or dashes. Not inside a VPA, an id
# with letters (pay_..., BZ-...) or a decimal amount.
_CARD = re.compile(r"(?<![\w@.\-])(?:\d[ \-]?){12,18}\d(?![\w@]|\.\d)")
# Aadhaar: 12 digits, first digit 2-9, usually grouped 4-4-4.
_AADHAAR = re.compile(r"(?<![\w@.\-])[2-9]\d{3}[ \-]?\d{4}[ \-]?\d{4}(?![\w@]|[ \-]?\d|\.\d)")
# PAN: five letters, four digits, one letter (the 4th letter is the holder type).
_PAN = re.compile(r"\b[A-Z]{3}[ABCFGHLJPTK][A-Z]\d{4}[A-Z]\b")


def redact(text: str) -> str:
    text = _EMAIL.sub("[email]", text)
    text = _CARD.sub("[card]", text)
    text = _AADHAAR.sub("[aadhaar]", text)
    text = _PHONE.sub("[phone]", text)
    text = _PAN.sub("[pan]", text)
    return text
