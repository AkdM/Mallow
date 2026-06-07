"""CLI backend tests driven against the real installed ``mkpfs`` executable.

The venv ships a real ``mkpfs`` console script next to the interpreter, so these
exercise the subprocess driver end to end (identity, pack, verify, inspect,
unpack, progress parsing, non-zero-exit handling) rather than against a fake.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from core.backends.base import PackMode, PackOptions, ProgressEvent
from core.backends.cli import CliBackend, _parse_ascii_tree

MKPFS_EXE: Path = Path(sys.executable).parent / "mkpfs"
pytestmark = pytest.mark.skipif(not MKPFS_EXE.exists(), reason="no mkpfs executable in venv")


@pytest.fixture
def source_tree(tmp_path: Path) -> Path:
    root: Path = tmp_path / "game"
    (root / "sce_sys").mkdir(parents=True)
    (root / "sce_sys" / "param.json").write_text('{"titleId": "TEST00001"}', encoding="utf-8")
    (root / "eboot.bin").write_bytes(b"\x7fELF" + b"\x00" * 4096)
    (root / "data.txt").write_text("mallow " * 5000, encoding="utf-8")
    return root


def test_info_identifies_real_mkpfs() -> None:
    info = CliBackend(MKPFS_EXE).info()
    assert info.available is True
    assert info.name == "mkpfs"
    # 0.0.5 has no --version, so the driver reports unknown rather than guessing.
    assert info.version == "unknown"


def test_info_rejects_non_mkpfs_binary() -> None:
    info = CliBackend("/bin/echo").info()
    assert info.available is False
    assert info.name == "unknown"


def test_cli_pack_verify_inspect_unpack_round_trip(source_tree: Path, tmp_path: Path) -> None:
    backend = CliBackend(MKPFS_EXE)
    events: list[ProgressEvent] = []
    out = tmp_path / "image.ffpfs"

    packed = backend.pack(
        source=source_tree, output_path=out, mode=PackMode.FOLDER, options=PackOptions(), progress=events.append
    )
    assert packed.ok, packed.errors
    assert packed.output_path.exists()
    assert packed.total_files >= 3
    assert any(e.fraction is not None for e in events), "expected parsed progress from stderr"

    verdict = backend.verify(image=packed.output_path)
    assert verdict.ok, verdict.info.errors
    assert verdict.info.file_count >= 3

    inspected = backend.inspect(image=packed.output_path)
    assert inspected.ok, inspected.info.errors
    assert inspected.root is not None
    names = _names(inspected.root)
    assert "data.txt" in names and "sce_sys" in names

    dest = tmp_path / "extracted"
    unpacked = backend.unpack(image=packed.output_path, output_dir=dest)
    assert unpacked.ok, unpacked.errors
    assert unpacked.files_written >= 3
    assert (dest / "data.txt").exists()


def test_cli_verify_missing_image_fails(tmp_path: Path) -> None:
    verdict = CliBackend(MKPFS_EXE).verify(image=tmp_path / "nope.ffpfs")
    assert verdict.ok is False
    assert verdict.info.errors


def test_ascii_tree_parser() -> None:
    sample = "/\n|-- dirA\n|   |-- file1\n|   `-- file2\n`-- fileB\n"
    root = _parse_ascii_tree(sample)
    assert root is not None
    dir_a = next(c for c in root.children if c.name == "dirA")
    assert dir_a.is_dir is True
    assert {c.name for c in dir_a.children} == {"file1", "file2"}
    file_b = next(c for c in root.children if c.name == "fileB")
    assert file_b.is_dir is False


def _names(entry) -> set[str]:
    out: set[str] = {entry.name}
    for child in entry.children:
        out |= _names(child)
    return out
