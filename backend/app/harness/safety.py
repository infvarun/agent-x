"""Destructive command & script guardrails for sandboxed Shell / PowerShell / Python execution."""

from __future__ import annotations

import re

_DESTRUCTIVE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\brm\s+-[a-zA-Z]*[rf][a-zA-Z]*\s+(/|~|\$HOME|\.\.|/etc|/usr|/var|/System)", re.I),
     "Recursive/forced file deletion outside the session sandbox is blocked."),
    (re.compile(r"\b(mkfs|fdisk|diskutil\s+erase|parted|wipefs|format-volume|clear-disk)\b", re.I),
     "Disk formatting or partitioning commands are blocked."),
    (re.compile(r"\bdd\s+if=", re.I),
     "Raw block device writes (`dd`) are blocked."),
    (re.compile(r"\b(shutdown|reboot|halt|poweroff|stop-computer|restart-computer)\b", re.I),
     "Host power/shutdown commands are blocked."),
    (re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:"),
     "Fork bombs are blocked."),
    (re.compile(r"\b(curl|wget)\b[^|]*\|\s*(sh|bash|zsh|pwsh|powershell)\b", re.I),
     "Piping remote URLs directly into a shell interpreter is blocked."),
    (re.compile(r"\b(drop\s+database|drop\s+table|truncate\s+table)\b", re.I),
     "Destructive SQL DDL (`DROP` / `TRUNCATE`) is blocked."),
    (re.compile(r"\bgit\s+push\b[^\n]*(--force|-f\b)", re.I),
     "Force-pushing git branches is blocked."),
    (re.compile(r"\bremove-item\b[^\n]*-(recurse|force)[^\n]*(/|\\|c:|~|\.\.)", re.I),
     "Destructive PowerShell `Remove-Item` outside the session sandbox is blocked."),
    (re.compile(r"\bchmod\s+-R\s+777\s+/", re.I),
     "Global recursive permission changes are blocked."),
    (re.compile(r"\bshutil\.rmtree\s*\(\s*['\"](/|~|\.\.)", re.I),
     "Recursive directory deletion outside the session sandbox is blocked."),
    (re.compile(r"\b(sudo|su\s+-|doas)\b", re.I),
     "Privilege escalation (`sudo`/`su`) is blocked."),
]


def check_destructive_command(code_or_command: str) -> str | None:
    """Return a refusal reason if the command/script matches a destructive pattern, else None."""
    text = (code_or_command or "").strip()
    if not text:
        return "Empty command or script."
    for pattern, reason in _DESTRUCTIVE_PATTERNS:
        if pattern.search(text):
            return reason
    return None
