"""Round-trip tests for the in-process bundled backend.

These run headless (no Flet) and exercise real ``mkpfs`` calls on tiny fixtures:
pack a folder, verify it, pack a single file. They are the correctness anchor
for everything the pack view sits on top of.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from core.backends.base import BackendKind, PackMode, PackOptions, ProgressEvent
from core.backends.bundled import BundledBackend


@pytest.fixture
def source_tree(tmp_path: Path) -> Path:
    """A small source folder with compressible and tiny files."""
    root: Path = tmp_path / "game"
    (root / "sce_sys").mkdir(parents=True)
    (root / "sce_sys" / "param.json").write_text('{"titleId": "TEST00001"}', encoding="utf-8")
    (root / "eboot.bin").write_bytes(b"\x7fELF" + b"\x00" * 4096)
    (root / "data.txt").write_text("mallow " * 5000, encoding="utf-8")
    (root / "nested").mkdir()
    (root / "nested" / "small.bin").write_bytes(b"\x01\x02\x03\x04")
    return root


def test_info_reports_bundled_version() -> None:
    import importlib.metadata

    info = BundledBackend().info()
    assert info.kind is BackendKind.BUNDLED
    assert info.name == "mkpfs"
    assert info.available is True
    # Track whatever mkpfs is installed rather than hard-coding a version.
    assert info.version == importlib.metadata.version("mkpfs")


def test_pack_folder_then_verify(source_tree: Path, tmp_path: Path) -> None:
    backend = BundledBackend()
    events: list[ProgressEvent] = []
    out = tmp_path / "image.ffpfs"

    result = backend.pack(
        source=source_tree,
        output_path=out,
        mode=PackMode.FOLDER,
        options=PackOptions(),
        progress=events.append,
    )

    assert result.ok, result.errors
    # A folder holding sce_sys/param.json is a game → .ffpfs extension.
    assert result.output_path.suffix == ".ffpfs"
    assert result.output_path.exists()
    assert result.total_files >= 3
    assert events, "expected at least one progress event"

    verdict = backend.verify(image=result.output_path)
    assert verdict.ok, verdict.info.errors
    assert verdict.info.file_count >= 3
    assert verdict.checked_files >= 3
    assert verdict.info.version_label in {"PS4", "PS5"}


def test_pack_with_verify_after(source_tree: Path, tmp_path: Path) -> None:
    result = BundledBackend().pack(
        source=source_tree,
        output_path=tmp_path / "checked.ffpfs",
        mode=PackMode.FOLDER,
        options=PackOptions(verify_after=True),
    )
    assert result.ok, result.errors


def test_pack_single_file(tmp_path: Path) -> None:
    src = tmp_path / "payload.bin"
    src.write_bytes(b"marshmallow" * 2000)

    result = BundledBackend().pack(
        source=src,
        output_path=tmp_path / "blob",
        mode=PackMode.FILE,
        options=PackOptions(),
    )
    assert result.ok, result.errors
    # Single-file packs are always compressed containers → .ffpfsc.
    assert result.output_path.suffix == ".ffpfsc"
    assert result.output_path.exists()

    verdict = BundledBackend().verify(image=result.output_path)
    assert verdict.ok, verdict.info.errors


def test_two_pass_wrap_recipe(source_tree: Path, tmp_path: Path) -> None:
    """The documented two-pass route: uncompressed folder image, then wrapped."""
    from core.backends.base import PfsVersion

    backend = BundledBackend()
    intermediate = tmp_path / "pass1.dat"
    pass1 = backend.pack(
        source=source_tree,
        output_path=intermediate,
        mode=PackMode.FOLDER,
        options=PackOptions(compress=False, adjust_output_extension=False, pfs_version=PfsVersion.PS4),
    )
    assert pass1.ok, pass1.errors
    assert pass1.output_path == intermediate  # no extension adjustment

    final = tmp_path / "BREW.ffpfsc"
    pass2 = backend.pack(
        source=pass1.output_path,
        output_path=final,
        mode=PackMode.FILE,
        options=PackOptions(pfs_version=PfsVersion.PS4),
    )
    assert pass2.ok, pass2.errors
    assert backend.verify(image=pass2.output_path).ok


def test_pack_missing_source_is_graceful(tmp_path: Path) -> None:
    result = BundledBackend().pack(
        source=tmp_path / "nope",
        output_path=tmp_path / "x.ffpfsc",
        mode=PackMode.FOLDER,
        options=PackOptions(),
    )
    assert result.ok is False
    assert result.errors


def test_ekpfs_key_without_encryption_is_rejected(source_tree: Path, tmp_path: Path) -> None:
    result = BundledBackend().pack(
        source=source_tree,
        output_path=tmp_path / "x.ffpfs",
        mode=PackMode.FOLDER,
        options=PackOptions(ekpfs_key="00" * 32),
    )
    assert result.ok is False
    assert any("encryption" in e.lower() for e in result.errors)
