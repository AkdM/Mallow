"""Settings persistence: round-trip, defaults, and corrupt-file tolerance."""

from __future__ import annotations

from pathlib import Path

from core.backends.base import BackendKind
from core.settings import Settings, load_settings, save_settings


def test_round_trip(tmp_path: Path) -> None:
    path: Path = tmp_path / "settings.json"
    save_settings(Settings(backend_kind=BackendKind.CLI, cli_path="/opt/mkpfs"), path)
    loaded = load_settings(path)
    assert loaded.backend_kind is BackendKind.CLI
    assert loaded.cli_path == "/opt/mkpfs"


def test_missing_file_returns_defaults(tmp_path: Path) -> None:
    loaded = load_settings(tmp_path / "absent.json")
    assert loaded.backend_kind is BackendKind.BUNDLED
    assert loaded.cli_path is None


def test_corrupt_file_returns_defaults(tmp_path: Path) -> None:
    path: Path = tmp_path / "settings.json"
    path.write_text("{not valid json", encoding="utf-8")
    loaded = load_settings(path)
    assert loaded.backend_kind is BackendKind.BUNDLED


def test_unknown_backend_value_falls_back(tmp_path: Path) -> None:
    path: Path = tmp_path / "settings.json"
    path.write_text('{"backend_kind": "quantum", "cli_path": null}', encoding="utf-8")
    loaded = load_settings(path)
    assert loaded.backend_kind is BackendKind.BUNDLED
