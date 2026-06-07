"""Inspect/tree tests: pack a fixture, then inspect it and walk the tree."""

from __future__ import annotations

from pathlib import Path

import pytest

from components.pfs_tree import PfsTree
from core.backends.base import PackMode, PackOptions, TreeEntry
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


def _flatten(entry: TreeEntry) -> list[str]:
    names: list[str] = [entry.name]
    for child in entry.children:
        names.extend(_flatten(child))
    return names


def test_inspect_returns_tree_with_files(packed_image: Path) -> None:
    result = BundledBackend().inspect(image=packed_image)
    assert result.ok, result.info.errors
    assert result.root is not None
    assert result.root.name == "/"

    names: list[str] = _flatten(result.root)
    assert "data.txt" in names
    assert "eboot.bin" in names
    assert "sce_sys" in names

    # Files carry sizes; the sce_sys directory carries children, not a size.
    data_txt = next(_find(result.root, "data.txt"))
    assert data_txt.is_dir is False
    assert data_txt.logical_size and data_txt.logical_size > 0


def test_inspect_missing_file_is_graceful(tmp_path: Path) -> None:
    result = BundledBackend().inspect(image=tmp_path / "nope.ffpfs")
    assert result.ok is False
    assert result.info.errors
    assert result.root is None


def test_pfs_tree_builds_from_root(packed_image: Path) -> None:
    root = BundledBackend().inspect(image=packed_image).root
    tree = PfsTree(root=root)
    tree.build()
    assert tree.content is not None
    # Re-pointing the root must not raise (set_root calls update only when mounted,
    # so exercise the render path directly).
    tree.root = None
    tree._render()


def _find(entry: TreeEntry, name: str):
    if entry.name == name:
        yield entry
    for child in entry.children:
        yield from _find(child, name)
