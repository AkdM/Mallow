"""Unpack and verify tests: round-trip extraction and corruption detection."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.backends.base import PackMode, PackOptions
from core.backends.bundled import BundledBackend


@pytest.fixture
def packed_image(tmp_path: Path) -> Path:
    root: Path = tmp_path / "game"
    (root / "sce_sys").mkdir(parents=True)
    (root / "sce_sys" / "param.json").write_text('{"titleId": "TEST00001"}', encoding="utf-8")
    (root / "eboot.bin").write_bytes(b"\x7fELF" + b"\x00" * 4096)
    (root / "data.txt").write_text("mallow " * 5000, encoding="utf-8")
    out: Path = tmp_path / "image.ffpfs"
    result = BundledBackend().pack(source=root, output_path=out, mode=PackMode.FOLDER, options=PackOptions())
    assert result.ok, result.errors
    return result.output_path


def test_unpack_round_trip(packed_image: Path, tmp_path: Path) -> None:
    dest: Path = tmp_path / "extracted"
    result = BundledBackend().unpack(image=packed_image, output_dir=dest)

    assert result.ok, result.errors
    assert result.files_written >= 3
    assert (dest / "data.txt").read_text(encoding="utf-8") == "mallow " * 5000
    assert (dest / "eboot.bin").exists()
    assert (dest / "sce_sys" / "param.json").exists()


def test_unpack_refuses_existing_then_overwrites(packed_image: Path, tmp_path: Path) -> None:
    dest: Path = tmp_path / "extracted"
    first = BundledBackend().unpack(image=packed_image, output_dir=dest)
    assert first.ok, first.errors

    # Without overwrite, the library refuses to clobber existing files.
    second = BundledBackend().unpack(image=packed_image, output_dir=dest)
    assert second.ok is False
    assert second.errors

    # With overwrite, the colliding files are cleared first and it succeeds.
    third = BundledBackend().unpack(image=packed_image, output_dir=dest, overwrite=True)
    assert third.ok, third.errors


def test_verify_good_image_passes(packed_image: Path) -> None:
    verdict = BundledBackend().verify(image=packed_image)
    assert verdict.ok, verdict.info.errors
    assert verdict.checked_files >= 3


def test_verify_detects_corruption(packed_image: Path) -> None:
    data: bytearray = bytearray(packed_image.read_bytes())
    # Corrupt bytes deep in the payload region, past the header/inode tables.
    for offset in range(len(data) // 2, min(len(data), len(data) // 2 + 2048)):
        data[offset] ^= 0xFF
    packed_image.write_bytes(bytes(data))

    verdict = BundledBackend().verify(image=packed_image)
    assert verdict.ok is False
    assert verdict.info.errors


def test_verify_against_matching_source(packed_image: Path, tmp_path: Path) -> None:
    verdict = BundledBackend().verify(image=packed_image, source=tmp_path / "game")
    assert verdict.ok, verdict.info.errors
