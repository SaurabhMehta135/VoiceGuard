import re
import unicodedata

# Retain the surrounding language needed for evaluation. Apply before storage and outbound use.
DIGITS = re.compile(r"(?<!\d)\d(?:[ -]?\d){3,}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}", re.IGNORECASE)
SECRET = re.compile(
    r"\b(otp|pin|password|passcode|secret|api[_ -]?key)\s*(?:=|:|\bis\b)\s*[^\s,;.!?]+",
    re.IGNORECASE,
)
OPAQUE = re.compile(r"\b(?:customer|account|cust|acct)[_-][a-zA-Z0-9_.:-]+", re.IGNORECASE)
BEARER = re.compile(r"\bbearer\s+[a-z0-9._~+/-]{8,}=*", re.IGNORECASE)


def normalize(text: str) -> str:
    clean = unicodedata.normalize("NFKC", text)
    return " ".join("".join(char for char in clean if unicodedata.category(char) != "Cf").split())


def redact(text: str) -> str:
    clean = normalize(text)
    clean = BEARER.sub("Bearer [REDACTED]", clean)
    clean = SECRET.sub(r"\1 [REDACTED]", clean)
    clean = EMAIL.sub("[EMAIL]", clean)
    clean = OPAQUE.sub("[IDENTIFIER]", clean)
    return DIGITS.sub("[NUMBER]", clean)
