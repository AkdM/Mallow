"""In-process MkPFS backend — the default, fully-supported engine.

This backend imports the bundled ``mkpfs`` library and calls its API directly,
translating between Mallow's neutral types (``base.py``) and MkPFS's own
dataclasses. It is the contract every other backend is measured against.

Two MkPFS realities from ``docs/mkpfs-api-notes.md`` shape this code:

- ``build_pfs`` exposes no progress hook and constructs its own ``Progress``
  internally. To report pack progress we temporarily swap ``mkpfs.pfs.Progress``
  for a capturing subclass (it is resolved from the module namespace, so the
  swap is seen by the running build). That same subclass checks the cancel token
  and raises to abort — the only way to interrupt a build mid-run. ``build_pfs``
  catches ``Exception``, removes its ``.tmp`` artifact, and re-raises, so the
  abort leaves no partial image behind.
- No library call accepts a cancel token, so cancellation is honoured only where
  the capturing progress runs (the scan and compress phases). That is coarse but
  real; the write phase is brief.
"""

from __future__ import annotations

import importlib.metadata
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

from mkpfs import consts
from mkpfs import pfs as mkpfs_pfs
from mkpfs.pfs import (
    BuildError,
    BuildStats,
    PFSImageInspection,
    build_pfs,
    choose_auto_fit_block_size,
    extract_pfs_image,
    inspect_pfs_image,
    parse_ekpfs_key_hex,
    verify_pfs_image,
)
from mkpfs.pbar import Progress as _MkpfsProgress
from mkpfs.utils import is_power_of_two, normalize_output_path

from .base import (
    BackendInfo,
    BackendKind,
    CancelToken,
    ImageInfo,
    InspectResult,
    PackMode,
    PackOptions,
    PackResult,
    PfsVersion,
    ProgressCallback,
    ProgressEvent,
    TreeEntry,
    UnpackResult,
    VerifyResult,
)

# Smallest/largest block sizes mkpfs accepts (mirrors cli._run_pack_build).
_MIN_BLOCK_SIZE: int = 0x1000
_MAX_BLOCK_SIZE: int = 0x200000
_DEFAULT_BLOCK_SIZE: int = 65536


class _Cancelled(Exception):
    """Internal signal raised from the capturing progress to abort a build."""


class _CapturingProgress(_MkpfsProgress):
    """A ``Progress`` that forwards updates to a callback and honours cancel.

    It deliberately does not write to stderr (the GUI does not want the bar),
    and raises :class:`_Cancelled` the moment the cancel token is set.
    """

    def __init__(self, *, on_event: ProgressCallback | None, cancel: CancelToken | None) -> None:
        super().__init__(enabled=False)
        self._on_event: ProgressCallback | None = on_event
        self._cancel: CancelToken | None = cancel

    def _check_cancel(self) -> None:
        if self._cancel is not None and self._cancel.is_set():
            raise _Cancelled()

    def step(self, phase: str, done: int, total: int, bytes_processed: int = 0) -> None:
        self._check_cancel()
        if self._on_event is None:
            return
        total_safe: int = max(total, 1)
        fraction: float = max(0.0, min(1.0, done / total_safe))
        self._on_event(
            ProgressEvent(
                phase=phase,
                done=done,
                total=total,
                fraction=fraction,
                bytes_processed=bytes_processed,
            )
        )

    def status(self, message: str) -> None:
        self._check_cancel()
        if self._on_event is None:
            return
        text: str = message.strip()
        self._on_event(ProgressEvent(phase="status", message=text or None))


@contextmanager
def _patched_progress(
    on_event: ProgressCallback | None, cancel: CancelToken | None
) -> Iterator[None]:
    """Swap ``mkpfs.pfs.Progress`` for a capturing factory for the duration."""
    original = mkpfs_pfs.Progress

    def factory(enabled: bool = True, width: int = 32) -> _CapturingProgress:
        return _CapturingProgress(on_event=on_event, cancel=cancel)

    mkpfs_pfs.Progress = factory
    try:
        yield
    finally:
        mkpfs_pfs.Progress = original


@contextmanager
def _staged_single_file(source_file: Path, temp_root: Path | None) -> Iterator[Path]:
    """Yield a temp directory holding one link to ``source_file`` (no copy).

    Mirrors mkpfs's own single-file staging: hard-link when possible, symlink as
    a fallback. The library only packs directories, so a one-file pack is a pack
    of a directory that contains exactly that file.
    """
    base: Path = temp_root or Path(tempfile.gettempdir())
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=str(base)) as staging_dir:
        staged: Path = Path(staging_dir) / source_file.name
        try:
            os.link(src=source_file, dst=staged)
        except OSError:
            try:
                staged.symlink_to(target=source_file)
            except OSError as exc:
                raise BuildError(
                    "Unable to stage source file without copying (hard link and symlink both failed)"
                ) from exc
        yield Path(staging_dir)


def _resolve_block_size(block_size: str | int, build_root: Path) -> int:
    """Resolve an ``"auto"``/``"auto-fit"``/int block size to a validated int."""
    resolved: int
    if isinstance(block_size, str):
        token: str = block_size.strip().lower()
        if token == "auto":
            resolved = _DEFAULT_BLOCK_SIZE
        elif token in {"auto-fit", "auto_fit"}:
            resolved = choose_auto_fit_block_size(build_root)
        else:
            try:
                resolved = int(block_size)
            except ValueError as exc:
                raise BuildError("block_size must be an integer, 'auto', or 'auto-fit'") from exc
    else:
        resolved = int(block_size)

    if not is_power_of_two(resolved):
        raise BuildError("block_size must be a power of two")
    if resolved < _MIN_BLOCK_SIZE or resolved > _MAX_BLOCK_SIZE:
        raise BuildError(f"block_size must be between {_MIN_BLOCK_SIZE} and {_MAX_BLOCK_SIZE}")
    return resolved


def _desired_suffix(mode: PackMode, source: Path) -> str:
    """Pick the output extension the CLI would: ``.ffpfs`` for a game folder."""
    if mode is PackMode.FILE:
        return ".ffpfsc"
    return ".ffpfs" if (source / "sce_sys" / "param.json").exists() else ".ffpfsc"


def _inspection_to_image_info(inspection: PFSImageInspection) -> ImageInfo:
    """Translate an MkPFS inspection into Mallow's neutral ``ImageInfo``."""
    header = inspection.header
    mode: int | None = header.mode if header is not None else None
    return ImageInfo(
        image=inspection.image,
        size_bytes=inspection.size_bytes,
        version=header.version if header is not None else None,
        version_label=inspection.version_label,
        block_size=header.block_size if header is not None else None,
        magic=header.magic if header is not None else None,
        mode=mode,
        signed=bool(mode & consts.PFS_MODE_SIGNED) if mode is not None else False,
        encrypted=bool(mode & consts.PFS_MODE_ENCRYPTED) if mode is not None else False,
        case_insensitive=bool(mode & consts.PFS_MODE_CASE_INSENSITIVE) if mode is not None else False,
        inode_count=len(inspection.inodes),
        file_count=len(inspection.file_inodes),
        dir_count=len(inspection.dir_inodes),
        compressed_files=inspection.compressed_files,
        checked_files=inspection.checked_files,
        data_crc32=inspection.data_crc32,
        manifest_sha256=inspection.manifest_sha256,
        logical_file_bytes=inspection.logical_file_bytes,
        stored_file_bytes=inspection.stored_file_bytes,
        errors=list(inspection.errors),
        warnings=list(inspection.warnings),
    )


def _build_tree(inspection: PFSImageInspection) -> TreeEntry | None:
    """Turn an inspection's parsed dirents into a neutral ``TreeEntry`` tree.

    The library returns the whole tree in one parse (no lazy API), so this walks
    it eagerly from the root inode, attaching per-file sizes from the inode table
    and sorting directories before files. A visited set guards against a
    malformed image whose directory entries form a cycle.

    Returns:
        The root entry (name ``"/"``), or ``None`` when the image has no tree.
    """
    if not inspection.has_tree:
        return None

    inodes = inspection.inodes
    dirents = inspection.dirents_by_inode

    def node_for(inode_number: int, name: str, is_dir: bool, visited: frozenset[int]) -> TreeEntry:
        entry: TreeEntry = TreeEntry(name=name, is_dir=is_dir, inode_number=inode_number)
        if is_dir:
            if inode_number in visited:
                return entry
            next_visited: frozenset[int] = visited | {inode_number}
            children: list[TreeEntry] = []
            for dirent in dirents.get(inode_number, []):
                if dirent.name in (".", ".."):
                    continue
                child_is_dir: bool = dirent.type_code == consts.DIRENT_TYPE_DIRECTORY
                children.append(node_for(dirent.inode_number, dirent.name, child_is_dir, next_visited))
            children.sort(key=lambda e: (not e.is_dir, e.name.lower(), e.name))
            entry.children = children
        elif 0 <= inode_number < len(inodes):
            inode = inodes[inode_number]
            entry.logical_size = max(0, inode.logical_size)
            entry.stored_size = max(0, inode.stored_size)
            entry.compressed = inode.is_compressed
        return entry

    return node_for(inspection.uroot_inode, "/", True, frozenset())


class BundledBackend:
    """The in-process MkPFS engine. Implements ``MkpfsBackend``."""

    def info(self) -> BackendInfo:
        """Return the bundled engine's identity and pinned version."""
        try:
            version: str = importlib.metadata.version("mkpfs")
        except importlib.metadata.PackageNotFoundError:
            version = "unknown"
        return BackendInfo(
            kind=BackendKind.BUNDLED,
            name="mkpfs",
            version=version,
            available=True,
            detail="in-process import of the bundled mkpfs library",
        )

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
        """Build an image from a folder or single file. Never raises to the UI."""
        try:
            return self._pack(
                source=source,
                output_path=output_path,
                mode=mode,
                options=options,
                progress=progress,
                cancel=cancel,
            )
        except _Cancelled:
            return PackResult(ok=False, output_path=output_path, errors=["Packing cancelled."])
        except BuildError as exc:
            return PackResult(ok=False, output_path=output_path, errors=[str(exc)])
        except Exception as exc:  # last-resort guard: a backend must not crash the UI
            return PackResult(ok=False, output_path=output_path, errors=[f"unexpected error: {exc}"])

    def _pack(
        self,
        *,
        source: Path,
        output_path: Path,
        mode: PackMode,
        options: PackOptions,
        progress: ProgressCallback | None,
        cancel: CancelToken | None,
    ) -> PackResult:
        source = source.expanduser().resolve()
        if mode is PackMode.FOLDER and not source.is_dir():
            raise BuildError(f"source folder does not exist: {source}")
        if mode is PackMode.FILE and not source.is_file():
            raise BuildError(f"source file does not exist: {source}")

        if options.ekpfs_key and not options.encrypted:
            raise BuildError("an EKPFS key requires encryption to be enabled")

        suffix: str = _desired_suffix(mode, source)
        resolved_output, _changed = normalize_output_path(
            str(output_path), suffix, adjust=options.adjust_output_extension
        )
        resolved_output = resolved_output.expanduser().resolve()

        # Non-interactive overwrite handling (the library's prompt is CLI-only).
        if resolved_output.exists():
            if not options.dry_run:
                # Allow re-packing over an existing image; clear it and any stale
                # partial so the library's final rename always succeeds.
                with suppress(OSError):
                    resolved_output.unlink()
            with suppress(OSError):
                Path(str(resolved_output) + ".tmp").unlink()

        temp_root: Path | None = Path(options.temp_folder).expanduser() if options.temp_folder else None
        pfs_version: int = (
            consts.PFS_VERSION_PS5 if options.pfs_version is PfsVersion.PS5 else consts.PFS_VERSION_PS4
        )
        min_file_gain: int = (
            100 - int(options.max_compressed_ratio) if options.max_compressed_ratio is not None else 0
        )
        ekpfs: bytes = parse_ekpfs_key_hex(options.ekpfs_key)

        if mode is PackMode.FILE:
            with _staged_single_file(source, temp_root) as build_root:
                stats: BuildStats = self._run_build(
                    build_root=build_root,
                    output_path=resolved_output,
                    options=options,
                    pfs_version=pfs_version,
                    min_file_gain=min_file_gain,
                    ekpfs=ekpfs,
                    temp_root=temp_root,
                    progress=progress,
                    cancel=cancel,
                )
        else:
            stats = self._run_build(
                build_root=source,
                output_path=resolved_output,
                options=options,
                pfs_version=pfs_version,
                min_file_gain=min_file_gain,
                ekpfs=ekpfs,
                temp_root=temp_root,
                progress=progress,
                cancel=cancel,
            )

        result: PackResult = PackResult(
            ok=True,
            output_path=stats.output_path,
            total_files=stats.total_files,
            uncompressed_total_size=stats.uncompressed_total_size,
            stored_total_size=stats.stored_total_size,
            compressed_files=stats.compressed_files,
            uncompressed_files=stats.uncompressed_files,
            actual_gain_pct=stats.actual_gain_pct,
            max_possible_gain_pct=stats.max_possible_gain_pct,
            block_size=stats.block_size,
            block_alignment_waste=stats.block_alignment_waste,
            elapsed_seconds=stats.elapsed_seconds,
        )

        if options.verify_after and not options.dry_run:
            if progress is not None:
                progress(ProgressEvent(phase="status", message="Verifying packed image..."))
            verdict: VerifyResult = self.verify(
                image=stats.output_path,
                ekpfs_key=options.ekpfs_key,
                new_crypt=options.new_crypt,
            )
            result.errors.extend(verdict.info.errors)
            result.warnings.extend(verdict.info.warnings)
            result.ok = not result.errors

        return result

    def _run_build(
        self,
        *,
        build_root: Path,
        output_path: Path,
        options: PackOptions,
        pfs_version: int,
        min_file_gain: int,
        ekpfs: bytes,
        temp_root: Path | None,
        progress: ProgressCallback | None,
        cancel: CancelToken | None,
    ) -> BuildStats:
        """Resolve the block size and run ``build_pfs`` under captured progress."""
        block_size: int = _resolve_block_size(options.block_size, build_root)
        with _patched_progress(progress, cancel):
            return build_pfs(
                source_root=build_root,
                output_path=output_path,
                block_size=block_size,
                pfs_version=pfs_version,
                inode_bits=options.inode_bits,
                case_insensitive=options.case_insensitive,
                signed=options.signed,
                compress=options.compress,
                threshold_gain=options.threshold_gain,
                cpu_count=options.cpu_count,
                zlib_level=options.compression_level,
                dry_run=options.dry_run,
                verbose=options.verbose,
                encrypted=options.encrypted,
                new_crypt=options.new_crypt,
                ekpfs=ekpfs,
                skip_executable_compression=options.skip_executable_compression,
                min_file_gain=min_file_gain,
                min_compress_size=options.min_compress_size,
                temp_folder=temp_root,
            )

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
        """Verify an image; on bad input returns a failed verdict, never raises."""
        try:
            ekpfs: bytes = parse_ekpfs_key_hex(ekpfs_key)
        except ValueError as exc:
            return VerifyResult(ok=False, info=ImageInfo(image=image, errors=[str(exc)]))

        inspection: PFSImageInspection = verify_pfs_image(
            image=image,
            source=source,
            expected_crc32=expected_crc32,
            expected_manifest_sha256=expected_manifest_sha256,
            ekpfs=ekpfs,
            new_crypt=new_crypt,
        )
        info: ImageInfo = _inspection_to_image_info(inspection)
        return VerifyResult(ok=not info.errors, info=info, checked_files=inspection.checked_files)

    def inspect(
        self,
        *,
        image: Path,
        ekpfs_key: str | None = None,
        new_crypt: bool = False,
        progress: ProgressCallback | None = None,
        cancel: CancelToken | None = None,
    ) -> InspectResult:
        """Inspect an image and parse its filesystem tree.

        Never raises on bad input; an unreadable image comes back as a failed
        result carrying the parse errors.
        """
        try:
            ekpfs: bytes = parse_ekpfs_key_hex(ekpfs_key)
        except ValueError as exc:
            return InspectResult(ok=False, info=ImageInfo(image=image, errors=[str(exc)]))

        inspection: PFSImageInspection = inspect_pfs_image(image=image, ekpfs=ekpfs, new_crypt=new_crypt)
        info: ImageInfo = _inspection_to_image_info(inspection)
        return InspectResult(ok=not info.errors, info=info, root=_build_tree(inspection))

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

        Extract accepts a ``Progress`` instance, so the capturing progress gives
        both per-file updates and real cancellation here (unlike pack). The
        library refuses to overwrite existing files; ``overwrite`` first removes
        only the files this image would write — precise, never a blanket rmtree
        of the user's directory.
        """
        try:
            ekpfs: bytes = parse_ekpfs_key_hex(ekpfs_key)
        except ValueError as exc:
            return UnpackResult(ok=False, output_path=output_dir, errors=[str(exc)])

        output_dir = output_dir.expanduser().resolve()

        if overwrite and output_dir.exists():
            self._clear_collisions(image=image, output_dir=output_dir, ekpfs=ekpfs, new_crypt=new_crypt)

        capturing: _CapturingProgress | None = (
            _CapturingProgress(on_event=progress, cancel=cancel)
            if (progress is not None or cancel is not None)
            else None
        )
        try:
            result = extract_pfs_image(
                image=image,
                output_path=output_dir,
                progress=capturing,
                ekpfs=ekpfs,
                new_crypt=new_crypt,
            )
        except _Cancelled:
            return UnpackResult(
                ok=False,
                output_path=output_dir,
                errors=["Unpack cancelled (partially-extracted files may remain)."],
            )
        except Exception as exc:  # never crash the UI
            return UnpackResult(ok=False, output_path=output_dir, errors=[f"unexpected error: {exc}"])

        return UnpackResult(
            ok=not result.errors,
            output_path=result.output_path or output_dir,
            files_written=result.files_written,
            directories_created=result.directories_created,
            bytes_written=result.bytes_written,
            errors=list(result.errors),
            warnings=list(result.warnings),
        )

    def _clear_collisions(self, *, image: Path, output_dir: Path, ekpfs: bytes, new_crypt: bool) -> None:
        """Delete only the files this image would extract over (precise overwrite)."""
        inspection: PFSImageInspection = inspect_pfs_image(image=image, ekpfs=ekpfs, new_crypt=new_crypt)
        if inspection.errors:
            return
        for rel_path in inspection.file_inodes:
            target: Path = output_dir / rel_path
            if target.is_file():
                with suppress(OSError):
                    target.unlink()
