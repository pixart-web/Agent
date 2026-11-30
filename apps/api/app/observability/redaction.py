"""Logging filter that masks credentials and personal data before a record is written.

Installed on the root logger by the API and the worker/dispatcher entry points. It is a safety
net: code already avoids logging bodies, prompts and documents; this catches mistakes.
"""

import logging
import re

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\bbearer\s+[a-z0-9._~+/=-]{8,}"), "Bearer [redacted]"),
    (re.compile(r"\beyJ[a-zA-Z0-9_-]{8,}\.[a-zA-Z0-9_-]{8,}\.[a-zA-Z0-9_-]{8,}"), "[jwt]"),
    (re.compile(r"\bgAAAAA[a-zA-Z0-9_=-]{20,}"), "[fernet]"),
    (
        re.compile(
            r"(?i)\b(password|passwd|secret|token|api[_-]?key|authorization)\b(\s*[=:]\s*)"
            r"(\"[^\"]*\"|'[^']*'|\S+)"
        ),
        r"\1\2[redacted]",
    ),
    (
        re.compile(r"(?i)(postgres(?:ql)?(?:\+\w+)?|redis)://([^:/\s]+):[^@\s]+@"),
        r"\1://\2:[redacted]@",
    ),
    # Email local parts; machine names such as Celery node ids (kiko@host.local) are kept.
    (
        re.compile(
            r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@"
            r"(?![A-Za-z0-9.-]*\.(?:local|localdomain|lan|internal|home\.arpa)\b)"
            r"([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b"
        ),
        r"\1***@\2",
    ),
)


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        cleaned = redact(message)
        if cleaned != message:
            record.msg = cleaned
            record.args = ()
        return True


def install() -> None:
    root = logging.getLogger()
    if not any(isinstance(item, RedactingFilter) for item in root.filters):
        root.addFilter(RedactingFilter())
    for handler in root.handlers:
        if not any(isinstance(item, RedactingFilter) for item in handler.filters):
            handler.addFilter(RedactingFilter())
