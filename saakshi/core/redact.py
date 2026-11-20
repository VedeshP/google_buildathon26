"""Strip personal data before storing evidence. Never strips amounts or UPI IDs."""

from __future__ import annotations

import re

_EMAIL = re.compile(r"\b[\w.+\-]+@[\w\-]+\.[\w.\-]+\b")
# Indian mobile numbers, optional +91 / 0 prefix. Not when followed by "@" (that is a VPA).
_PHONE = re.compile(r"(?<![\w@.])(?:\+91[\s\-]?|0)?[6-9]\d{4}[\s\-]?\d{5}(?![\w@])")
# 13-19 digit card-like numbers, optionally grouped by spaces or dashes.
_CARD = re.compile(r"(?<![\w@])(?:\d[ \-]?){12,18}\d(?![\w@])")


def redact(text: str) -> str:
    text = _EMAIL.sub("[email]", text)
    text = _CARD.sub("[card]", text)
    text = _PHONE.sub("[phone]", text)
    return text
