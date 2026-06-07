"""Backend-neutral types and the ``MkpfsBackend`` protocol.

This module is the seam between Mallow's UI and any MkPFS engine. Every backend
(the in-process bundled library, a user-supplied CLI binary) speaks in the
neutral dataclasses defined here, so views and components never import ``mkpfs``
directly. If the MkPFS API or CLI changes, the translation stays inside the
``core/backends`` package and these types stay stable.

See ``docs/mkpfs-api-notes.md`` for the pinned MkPFS 0.0.5 surface these types
are modelled on.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable, Protocol, runtime_checkable

# A progress sink. Backends emit ProgressEvent values; the job runner forwards
# them to the UI. Pack progress is best-effort (the library exposes no hook —
# see docs/mkpfs-api-notes.md §2), extract progress is per-file, and
# inspect/verify emit nothing (run them as indeterminate jobs).
ProgressCallback = Callable[["ProgressEvent"], None]

# Cancellation is cooperative and coarse for the bundled backend (it can only be
# honoured at call boundaries), and clean for the CLI backend (kill the process).
CancelToken = threading.Event


class BackendKind(str, Enum):
    """Which engine produced a result."""

    BUNDLED = "bundled"
    CLI = "cli"


class PackMode(str, Enum):
    """Pack a whole directory tree, or stage a single file as the tree."""

    FOLDER = "folder"
    FILE = "file"


class PfsVersion(str, Enum):
    """PFS profile version. Maps to ``consts.PFS_VERSION_PS4/PS5`` (1/2)."""

    PS4 = "PS4"
    PS5 = "PS5"


@dataclass
class ProgressEvent:
    """A single progress update from a running operation.

    Attributes:
        phase: Logical phase name, e.g. ``"scan"``, ``"compress"``, ``"extract"``.
        done: Completed units within the phase.
        total: Total units within the phase (``0`` when unknown).
        fraction: Normalized ``0.0``–``1.0`` progress, or ``None`` when the
            operation is indeterminate (inspect/verify report no granular work).
        bytes_processed: Bytes handled so far, when the backend reports them.
        message: Optional free-form status line (e.g. "Compressing 412 files...").
    """

    phase: str
    done: int = 0
    total: int = 0
    fraction: float | None = None
    bytes_processed: int = 0
    message: str | None = None


@dataclass
class BackendInfo:
    """Identity and capability summary for an engine.

    Attributes:
        kind: Bundled vs CLI.
        name: Engine name, expected to be ``"mkpfs"``.
        version: Detected version string, or ``"unknown"`` when a CLI binary
            exposes no version (MkPFS 0.0.5 has no ``--version`` — see API notes).
        available: Whether the engine is usable right now.
        detail: Human-readable source (import path, executable path, error text).
    """

    kind: BackendKind
    name: str
    version: str
    available: bool
    detail: str = ""


@dataclass
class PackOptions:
    """Neutral packing options, mapped to ``build_pfs`` arguments by a backend.

    Defaults follow the effective MkPFS defaults documented in
    ``docs/mkpfs-api-notes.md`` §3, with one deliberate divergence: ``pfs_version``
    defaults to PS5 (Mallow's reason to exist) rather than the CLI's PS4. The
    value is always passed explicitly so the divergence is intentional, not
    accidental.

    Attributes:
        compress: Enable PFSC block compression.
        compression_level: Zlib level, ``0``–``9``.
        skip_executable_compression: Store ``eboot*.bin``/``*.prx``/``*.sprx`` raw.
        max_compressed_ratio: Max PFSC size as percent of raw (``0``–``100``), or
            ``None`` to disable; a backend converts it to ``min_file_gain``.
        min_compress_size: Files smaller than this many bytes are stored raw.
        threshold_gain: Minimum per-block gain percent to keep a compressed block.
        block_size: ``"auto"`` (65536), ``"auto-fit"``, or a power-of-two int in
            ``[4096, 2097152]``. A backend resolves the strings before calling.
        pfs_version: Target PFS profile.
        inode_bits: ``32`` or ``64``.
        case_insensitive: Set the case-insensitive mode bit.
        signed: Build a signed image.
        encrypted: Encrypt filesystem blocks (AES-XTS).
        ekpfs_key: Optional 64-hex EKPFS key; only valid when ``encrypted``.
        new_crypt: Use the alternate newCrypt EKPFS derivation.
        cpu_count: Worker count for compression; ``0`` means auto.
        require_game_files: Enforce ``sce_sys/param.json`` + ``eboot.bin``
            (folder packs only; ignored for single-file packs).
        temp_folder: Directory for temporary pack artifacts, or ``None`` for the
            system temp folder.
        adjust_output_extension: Auto-adjust the output suffix (``.ffpfs`` for a
            real game folder, ``.ffpfsc`` otherwise).
        verify_after: Run a verify pass after a successful pack (chained call).
        dry_run: Scan/layout/report only; write no image.
        verbose: Emit verbose per-file decisions.
    """

    compress: bool = True
    compression_level: int = 9
    skip_executable_compression: bool = True
    max_compressed_ratio: int | None = None
    min_compress_size: int = 0
    threshold_gain: int = 0
    block_size: str | int = "auto"
    pfs_version: PfsVersion = PfsVersion.PS5
    inode_bits: int = 32
    case_insensitive: bool = True
    signed: bool = False
    encrypted: bool = False
    ekpfs_key: str | None = None
    new_crypt: bool = False
    cpu_count: int = 0
    require_game_files: bool = False
    temp_folder: str | None = None
    adjust_output_extension: bool = True
    verify_after: bool = False
    dry_run: bool = False
    verbose: bool = False


@dataclass
class PackResult:
    """Outcome of a pack operation.

    A backend populates this from ``BuildStats`` on success, or from a caught
    ``BuildError`` on failure (the library raises rather than returning errors —
    see API notes §1.1). ``ok`` is ``True`` only when no errors were collected.

    Attributes:
        ok: Whether the pack (and optional verify) succeeded.
        output_path: Final image path written (post extension adjustment).
        total_files: Files packed.
        uncompressed_total_size: Sum of raw logical bytes.
        stored_total_size: Sum of stored (possibly compressed) bytes.
        compressed_files: Files stored compressed.
        uncompressed_files: Files stored raw.
        actual_gain_pct: Achieved size reduction percent.
        max_possible_gain_pct: Reduction if every file used PFSC.
        block_size: Resolved block size in bytes.
        block_alignment_waste: Padding bytes lost to block alignment.
        elapsed_seconds: Wall-clock build time.
        errors: Fatal/validation messages (empty when ``ok``).
        warnings: Non-fatal messages.
    """

    ok: bool
    output_path: Path
    total_files: int = 0
    uncompressed_total_size: int = 0
    stored_total_size: int = 0
    compressed_files: int = 0
    uncompressed_files: int = 0
    actual_gain_pct: float = 0.0
    max_possible_gain_pct: float = 0.0
    block_size: int = 0
    block_alignment_waste: int = 0
    elapsed_seconds: float = 0.0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class TreeEntry:
    """One node in a parsed PFS filesystem tree.

    Sizes are ``None`` when the producing backend cannot supply them (the CLI
    backend scrapes ``mkpfs tree`` text and only recovers names + kind — see API
    notes §5).

    Attributes:
        name: Entry name (no path).
        is_dir: Whether this is a directory.
        inode_number: Source inode number.
        logical_size: Uncompressed payload size in bytes, when known.
        stored_size: On-disk stored size in bytes, when known.
        compressed: Whether the payload is stored compressed, when known.
        children: Child entries (directories only).
    """

    name: str
    is_dir: bool
    inode_number: int = -1
    logical_size: int | None = None
    stored_size: int | None = None
    compressed: bool | None = None
    children: list["TreeEntry"] = field(default_factory=list)


@dataclass
class ImageInfo:
    """Header-level and aggregate metadata for an image.

    Aggregate counts/hashes are populated only by inspect/verify (the full parse);
    a cheap header-only probe leaves them at their defaults.

    Attributes:
        image: Image path.
        size_bytes: File size on disk.
        version: Numeric PFS version, when the header parsed.
        version_label: ``"PS4"``/``"PS5"``/``""``.
        block_size: Header block size, when known.
        magic: Header magic value, when known.
        mode: Header mode bitfield, when known.
        signed: Signed mode bit set.
        encrypted: Encrypted mode bit set.
        case_insensitive: Case-insensitive mode bit set.
        inode_count: Parsed inode count (inspect/verify only).
        file_count: File count (inspect/verify only).
        dir_count: Directory count (inspect/verify only).
        compressed_files: Compressed-file count (inspect/verify only).
        checked_files: Files whose payload hashes were verified.
        data_crc32: Cumulative payload CRC32 (inspect/verify only).
        manifest_sha256: Manifest SHA256 (inspect/verify only).
        logical_file_bytes: Total logical payload bytes (inspect/verify only).
        stored_file_bytes: Total stored payload bytes (inspect/verify only).
        errors: Parse/validation errors.
        warnings: Non-fatal warnings.
    """

    image: Path
    size_bytes: int = 0
    version: int | None = None
    version_label: str = ""
    block_size: int | None = None
    magic: int | None = None
    mode: int | None = None
    signed: bool = False
    encrypted: bool = False
    case_insensitive: bool = False
    inode_count: int = 0
    file_count: int = 0
    dir_count: int = 0
    compressed_files: int = 0
    checked_files: int = 0
    data_crc32: int = 0
    manifest_sha256: str = ""
    logical_file_bytes: int = 0
    stored_file_bytes: int = 0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class InspectResult:
    """Result of inspecting an image (metadata + filesystem tree).

    Attributes:
        ok: Whether inspection found no errors.
        info: Header and aggregate metadata.
        root: Filesystem tree root, or ``None`` when the image exposes no tree.
    """

    ok: bool
    info: ImageInfo
    root: TreeEntry | None = None


@dataclass
class VerifyResult:
    """Result of verifying an image (inspect plus optional comparisons).

    Verify is inspect with source/hash comparisons layered on (API notes §1.2);
    ``ok`` is the pass/fail verdict.

    Attributes:
        ok: ``True`` when verification passed (no errors).
        info: Header and aggregate metadata, including any mismatch errors.
        checked_files: Number of file payloads hash-checked.
    """

    ok: bool
    info: ImageInfo
    checked_files: int = 0


@dataclass
class UnpackResult:
    """Result of extracting an image to a directory.

    The library refuses to overwrite existing files (API notes §1.4); a backend
    surfaces that as ``ok=False`` with explanatory errors rather than raising.

    Attributes:
        ok: Whether extraction succeeded.
        output_path: Destination directory, when extraction started.
        files_written: Files written.
        directories_created: Directories created.
        bytes_written: Total logical bytes written.
        errors: Fatal/validation messages.
        warnings: Non-fatal messages.
    """

    ok: bool
    output_path: Path | None = None
    files_written: int = 0
    directories_created: int = 0
    bytes_written: int = 0
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@runtime_checkable
class MkpfsBackend(Protocol):
    """The contract every MkPFS engine implements.

    Concrete backends arrive in later milestones: ``bundled.py`` (M2) and
    ``cli.py`` (M6). The service layer (``core/mkpfs_service.py``) selects one and
    the rest of the app talks only to this protocol.

    Long-running methods accept an optional ``progress`` sink and ``cancel``
    token. Honouring ``cancel`` is best-effort for the bundled backend and clean
    for the CLI backend (see API notes §2).
    """

    def info(self) -> BackendInfo:
        """Return engine identity, version, and availability."""
        ...

    def pack(
        self,
        *,
        source: Path,
        output_path: Path,
        mode: PackMode,
        options: PackOptions,
        progress: ProgressCallback | None = None,
        cancel: CancelToken | None = None,
    ) -> PackResult:
        """Build an image from a source folder or single file.

        Args:
            source: Source directory (folder mode) or file (file mode).
            output_path: Requested output image path; the backend may adjust the
                extension when ``options.adjust_output_extension`` is set.
            mode: Folder or single-file packing.
            options: Packing options.
            progress: Optional progress sink (best-effort for pack).
            cancel: Optional cancellation token.

        Returns:
            The pack outcome, including build statistics or errors.
        """
        ...

    def verify(
        self,
        *,
        image: Path,
        source: Path | None = None,
        expected_crc32: int | None = None,
        expected_manifest_sha256: str | None = None,
        ekpfs_key: str | None = None,
        new_crypt: bool = False,
        progress: ProgressCallback | None = None,
        cancel: CancelToken | None = None,
    ) -> VerifyResult:
        """Validate image structure, payload hashes, and optional source match.

        Args:
            image: Image to verify.
            source: Optional source tree to compare against.
            expected_crc32: Optional expected cumulative payload CRC32.
            expected_manifest_sha256: Optional expected manifest SHA256 digest.
            ekpfs_key: Optional 64-hex EKPFS key for encrypted images.
            new_crypt: Use the alternate newCrypt key derivation.
            progress: Optional progress sink (verify reports none; indeterminate).
            cancel: Optional cancellation token.

        Returns:
            The verification verdict and metadata.
        """
        ...

    def inspect(
        self,
        *,
        image: Path,
        ekpfs_key: str | None = None,
        new_crypt: bool = False,
        progress: ProgressCallback | None = None,
        cancel: CancelToken | None = None,
    ) -> InspectResult:
        """Open an image and return its metadata and filesystem tree.

        Args:
            image: Image to inspect.
            ekpfs_key: Optional 64-hex EKPFS key for encrypted images.
            new_crypt: Use the alternate newCrypt key derivation.
            progress: Optional progress sink (inspect reports none; indeterminate).
            cancel: Optional cancellation token.

        Returns:
            Metadata and the parsed tree (when present).
        """
        ...

    def unpack(
        self,
        *,
        image: Path,
        output_dir: Path,
        overwrite: bool = False,
        ekpfs_key: str | None = None,
        new_crypt: bool = False,
        progress: ProgressCallback | None = None,
        cancel: CancelToken | None = None,
    ) -> UnpackResult:
        """Extract an image's contents into a directory.

        Args:
            image: Image to extract.
            output_dir: Destination directory.
            overwrite: Permit writing into a non-empty destination.
            ekpfs_key: Optional 64-hex EKPFS key for encrypted images.
            new_crypt: Use the alternate newCrypt key derivation.
            progress: Optional progress sink (per-file for extract).
            cancel: Optional cancellation token.

        Returns:
            The extraction outcome.
        """
        ...
