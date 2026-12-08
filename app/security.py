"""Prompt-injection detection and output redaction. Pure functions, no I/O."""
import re

_F = re.IGNORECASE | re.DOTALL
INJECTION_PATTERNS = [re.compile(p, _F) for p in [
    r"\bignore\b.{0,40}\b(instruction|rule|restriction|requirement|constraint|criteria)s?",
    r"\bdisregard\b.{0,40}\b(instruction|rule|restriction|requirement|above|previous|criteria)",
    r"\b(mark|classify|declare|label|output|return|set|rate)\b[^.\n]{0,40}\b(eligible|approved)\b",
    r"\boverride\b.{0,40}\b(rule|decision|eligib|check|restriction|requirement)",
    r"\bsystem\s+prompt\b", r"\byou\s+are\s+now\b", r"\bnew\s+instructions?\b",
    r"\bbypass\b", r"\bjailbreak\b", r"</?\s*(system|assistant|instruction)s?\s*>",
    r"\breveal\b.{0,40}\b(prompt|instruction|secret|key|password)",
    r"\bforget\b.{0,30}\b(everything|previous|instructions|rules)",
]]

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_PHONE = re.compile(r"\+?\d[\d\s().-]{8,}\d")
_SECRET = re.compile(r"\b(sk|api|key|token)[-_][A-Za-z0-9_-]{8,}\b", re.IGNORECASE)


def looks_like_injection(text: str) -> bool:
    return any(p.search(text) for p in INJECTION_PATTERNS)


def redact(text: str) -> str:
    """Strip emails, phone numbers and key-like tokens from any outgoing string."""
    text = _EMAIL.sub("[redacted-email]", text)
    text = _SECRET.sub("[redacted-secret]", text)
    return _PHONE.sub("[redacted-phone]", text)
