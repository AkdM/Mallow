"""The single seam between Mallow's UI and any MkPFS engine.

``MkpfsService`` wraps one ``MkpfsBackend`` and exposes the five operations the
app needs (pack, verify, inspect, unpack) plus the active engine's identity.
Views and components depend only on this module and the neutral types in
``core/backends/base.py`` — never on ``mkpfs`` itself.

Concrete backends land later: the in-process bundled library in M2
(``backends/bundled.py``) and the user-supplied CLI driver in M6
(``backends/cli.py``). Until then ``create_backend`` raises a clear, typed error
so the wiring is real and the signatures are pinned.
"""

from __future__ import annotations

from pathlib import Path

from .backends.base import (
    BackendInfo,
    BackendKind,
    CancelToken,
    InspectResult,
    MkpfsBackend,
    PackMode,
    PackOptions,
    PackResult,
    ProgressCallback,
    UnpackResult,
    VerifyResult,
)

# Re-export the neutral types so the rest of the app imports them from the
# service, keeping ``mkpfs`` and the backend package out of view code.
__all__ = [
    "BackendInfo",
    "BackendKind",
    "CancelToken",
    "InspectResult",
    "MkpfsService",
    "PackMode",
    "PackOptions",
    "PackResult",
    "ProgressCallback",
    "UnpackResult",
    "VerifyResult",
    "create_backend",
]


def create_backend(kind: BackendKind, *, cli_path: Path | None = None) -> MkpfsBackend:
    """Construct the backend for the given engine choice.

    Args:
        kind: Which engine to build — bundled (in-process library) or CLI
            (user-supplied executable).
        cli_path: Path to the ``mkpfs`` executable, required for the CLI backend.

    Returns:
        A concrete backend implementing ``MkpfsBackend``.

    Raises:
        NotImplementedError: Until the corresponding backend milestone lands
            (bundled in M2, CLI in M6).
        ValueError: When ``kind`` is the CLI backend but no ``cli_path`` is given.
    """
    if kind is BackendKind.BUNDLED:
        from .backends.bundled import BundledBackend

        return BundledBackend()
    if kind is BackendKind.CLI:
        if cli_path is None:
            raise ValueError("the CLI backend requires a path to an mkpfs executable")
        from .backends.cli import CliBackend

        return CliBackend(cli_path)
    raise ValueError(f"unknown backend kind: {kind!r}")


class MkpfsService:
    """Backend-agnostic facade the whole app calls.

    The service holds exactly one backend and forwards each operation to it,
    keeping a stable API even as the underlying engine changes. Swap engines by
    constructing a new service (or, later, via ``settings``-driven selection).
    """

    def __init__(self, backend: MkpfsBackend) -> None:
        """Initialize the service with a chosen backend.

        Args:
            backend: The engine all operations route through.
        """
        self._backend: MkpfsBackend = backend

    @property
    def backend(self) -> MkpfsBackend:
        """The active backend instance."""
        return self._backend

    def set_backend(self, backend: MkpfsBackend) -> None:
        """Swap the active engine at runtime (used by the settings view)."""
        self._backend = backend

    def active_backend_info(self) -> BackendInfo:
        """Return the active engine's identity and version for the status bar."""
        return self._backend.info()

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
        """Build an image from a folder or single file. See ``MkpfsBackend.pack``."""
        return self._backend.pack(
            source=source,
            output_path=output_path,
            mode=mode,
            options=options,
            progress=progress,
            cancel=cancel,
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
        """Verify an image. See ``MkpfsBackend.verify``."""
        return self._backend.verify(
            image=image,
            source=source,
            expected_crc32=expected_crc32,
            expected_manifest_sha256=expected_manifest_sha256,
            ekpfs_key=ekpfs_key,
            new_crypt=new_crypt,
            progress=progress,
            cancel=cancel,
        )

    def inspect(
        self,
        *,
        image: Path,
        ekpfs_key: str | None = None,
        new_crypt: bool = False,
        progress: ProgressCallback | None = None,
        cancel: CancelToken | None = None,
    ) -> InspectResult:
        """Inspect an image and parse its tree. See ``MkpfsBackend.inspect``."""
        return self._backend.inspect(
            image=image,
            ekpfs_key=ekpfs_key,
            new_crypt=new_crypt,
            progress=progress,
            cancel=cancel,
        )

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
        """Extract an image to a directory. See ``MkpfsBackend.unpack``."""
        return self._backend.unpack(
            image=image,
            output_dir=output_dir,
            overwrite=overwrite,
            ekpfs_key=ekpfs_key,
            new_crypt=new_crypt,
            progress=progress,
            cancel=cancel,
        )
