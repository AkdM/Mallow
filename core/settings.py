"""Persisted user preferences: which engine to use and the custom CLI path.

Stored as JSON under the user's home (``~/.mallow/settings.json``). Loading is
forgiving — a missing or corrupt file yields defaults rather than an error, so a
bad settings file can never stop the app from starting on the bundled engine.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .backends.base import BackendKind


def default_settings_path() -> Path:
    """Return the default settings file location (``~/.mallow/settings.json``)."""
    return Path.home() / ".mallow" / "settings.json"


@dataclass
class Settings:
    """User preferences that survive across runs.

    Attributes:
        backend_kind: The engine to use — bundled (default) or custom CLI.
        cli_path: Path to the user-supplied ``mkpfs`` executable, when chosen.
    """

    backend_kind: BackendKind = BackendKind.BUNDLED
    cli_path: str | None = None

    def to_dict(self) -> dict[str, object]:
        """Serialize to a plain JSON-able dict."""
        return {"backend_kind": self.backend_kind.value, "cli_path": self.cli_path}

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> "Settings":
        """Build settings from a dict, ignoring unknown/invalid fields."""
        kind: BackendKind = BackendKind.BUNDLED
        raw_kind: object = data.get("backend_kind")
        if isinstance(raw_kind, str):
            try:
                kind = BackendKind(raw_kind)
            except ValueError:
                kind = BackendKind.BUNDLED
        raw_path: object = data.get("cli_path")
        cli_path: str | None = raw_path if isinstance(raw_path, str) and raw_path else None
        return cls(backend_kind=kind, cli_path=cli_path)


def load_settings(path: Path | None = None) -> Settings:
    """Load settings from disk, returning defaults when absent or unreadable.

    Args:
        path: Settings file path; defaults to :func:`default_settings_path`.

    Returns:
        The loaded settings, or default settings on any read/parse failure.
    """
    target: Path = path or default_settings_path()
    try:
        raw: dict[str, object] = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Settings()
    if not isinstance(raw, dict):
        return Settings()
    return Settings.from_dict(raw)


def save_settings(settings: Settings, path: Path | None = None) -> None:
    """Write settings to disk, creating the parent directory as needed.

    Args:
        settings: The settings to persist.
        path: Settings file path; defaults to :func:`default_settings_path`.
    """
    target: Path = path or default_settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(settings.to_dict(), indent=2), encoding="utf-8")
