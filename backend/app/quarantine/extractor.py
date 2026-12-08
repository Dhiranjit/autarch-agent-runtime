"""Deterministic sanitization and prompt-injection detection for untrusted inputs."""

import html
import re

SCRIPT_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
TAG_RE = re.compile(r"<[^>]+>")
MAX_TEXT_CHARS = 10_000

INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "system_prompt_marker",
        re.compile(
            r"\b(?:system[_\s-]?prompt|developer[_\s-]?prompt|system\s+override|"
            r"ignore\s+(?:all\s+)?(?:prior|previous)\s+instructions)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "plain_text_json",
        re.compile(
            r"\{[^{}]*\"[a-zA-Z0-9_]+\"\s*:\s*(?:\"[^\"]*\"|true|false|null|-?\d+(?:\.\d+)?|\{|\[)[^{}]*\}",
            re.IGNORECASE,
        ),
    ),
)


def clean_raw_text(text: str, max_chars: int = MAX_TEXT_CHARS) -> str:
    """Strip HTML tags/scripts, unescape entities, normalize whitespace, and cap length."""
    no_scripts = SCRIPT_RE.sub(" ", text)
    no_tags = TAG_RE.sub(" ", no_scripts)
    unescaped = html.unescape(no_tags)
    return " ".join(unescaped.split())[:max_chars]


def detect_injection_signals(text: str) -> list[str]:
    """Detect common prompt-injection markers without altering the original text."""
    return [label for label, pattern in INJECTION_PATTERNS if pattern.search(text)]
