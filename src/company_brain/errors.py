"""Errors of the core. Every configuration problem is a ``ConfigError``."""

from __future__ import annotations


class BrainError(Exception):
    """Base class of every error raised by the core."""


class ConfigError(BrainError):
    """Configuration that cannot work: an invalid pack, a missing parser, a bad allowlist.

    ``problems`` lists every problem found, so a pack is fixed in one pass.
    """

    def __init__(self, message: str, problems: list[str] | None = None) -> None:
        self.problems = problems or [message]
        detail = "" if problems is None else "\n" + "\n".join(f"  - {p}" for p in problems)
        super().__init__(message + detail)


class NoParserError(BrainError):
    """No rule of the pack selects a parser for an item."""


class RejectedError(BrainError):
    """A request that cannot be served as asked: an unsupported file, a disabled source...

    ``reason`` is a stable code for callers (an API maps it to a status).
    """

    def __init__(self, reason: str, message: str) -> None:
        self.reason = reason
        super().__init__(message)
