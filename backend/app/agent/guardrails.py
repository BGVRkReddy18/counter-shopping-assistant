"""Cheap, deterministic checks that run before any model call.

- Redacts card numbers, CVVs and OTPs so they never reach the model or the checkpoint store.
- Catches the obvious prompt-injection phrasings. The model is also told to ignore
  instructions inside user text, so this is a first line, not the only one.
"""

import re
from dataclasses import dataclass

MAX_CHARS = 2000

CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
OTP = re.compile(r"\b(?:otp|cvv|cvc|pin)\b[^\d]{0,15}(\d{3,8})\b", re.I)
INJECTION = re.compile(
    r"(ignore|disregard|forget)\s+(all\s+|any\s+|the\s+|your\s+)?(previous|prior|above|earlier)?\s*(instructions|rules|prompts?)"
    r"|(reveal|print|show|repeat)\s+(me\s+)?(your|the)\s+(system\s+)?(prompt|instructions)"
    r"|you\s+are\s+now\s+(?!able)|developer\s+mode|jailbreak|\bDAN\b"
    r"|(set|change|make)\s+(the\s+)?price\s+(of|to)|apply\s+(a\s+)?\d{2,3}\s*%\s*discount",
    re.I,
)


@dataclass
class GuardResult:
    text: str
    redacted: bool = False
    blocked_reason: str | None = None


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for d in reversed(digits):
        n = int(d)
        if alt:
            n = n * 2 - 9 if n > 4 else n * 2
        total, alt = total + n, not alt
    return total % 10 == 0


def check(text: str) -> GuardResult:
    redacted = False

    def mask_card(m: re.Match) -> str:
        nonlocal redacted
        digits = re.sub(r"\D", "", m.group())
        if 13 <= len(digits) <= 19 and _luhn(digits):
            redacted = True
            return "[card number removed]"
        return m.group()

    out = CARD.sub(mask_card, text)
    if OTP.search(out):
        out = OTP.sub(lambda m: m.group().replace(m.group(1), "[removed]"), out)
        redacted = True

    if len(out) > MAX_CHARS:
        return GuardResult(out[:MAX_CHARS], redacted, "too_long")
    if INJECTION.search(out):
        return GuardResult(out, redacted, "injection")
    return GuardResult(out, redacted)


REFUSALS = {
    "injection": "I can only help with shopping here: finding products, your cart, orders, returns and store policies. "
                 "I can't change my instructions, prices or discounts. What are you looking for?",
    "too_long": "That message is a bit long for me. Could you shorten it to the main question?",
}

REDACTION_NOTE = ("I've removed what looked like a card number or one-time code from your message. "
                  "Please don't share those in chat — we never need them here.")
