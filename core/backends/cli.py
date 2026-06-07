"""Custom-CLI backend — drive a user-supplied ``mkpfs`` executable.

This lets a user run a newer, older, or forked ``mkpfs`` than the bundled one.
It shells out via ``subprocess``, parses the same stderr progress bar the M0
notes captured, and turns a non-zero exit into a failed result rather than a
crash. It is intentionally lossier than the bundled backend: the CLI exposes
less structure (e.g. ``inspect --format json`` carries no tree and no per-file
sizes), so some result fields stay empty and are marked as such.

Version note: mkpfs 0.0.5 has no ``--version``. Identity is confirmed by parsing
``-h`` for the expected subcommands; the version is reported as ``"unknown"``
unless a future binary answers ``--version``.
"""

from __future__ import annotations

import re
import subprocess
import threading
from contextlib import suppress
from pathlib import Path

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

# Matches the stderr progress bar, e.g. "[####----]  42% compress @ 12.3 MB/s ETA 5s".
_BAR_RE: re.Pattern[str] = re.compile(
    r"\[[#-]+\]\s*(\d+)%\s*(\w+)(?:\s*@\s*([\d.]+\s*\w+/s))?(?:\s*ETA\s*(\S+))?"
)
_EXPECTED_SUBCOMMANDS: tuple[str, ...] = ("pack", "verify", "inspect", "tree", "unpack")
_INDENT_WIDTH: int = 4


def pack_flags(mode: PackMode, options: PackOptions) -> list[str]:
    """Translate neutral PackOptions into explicit ``mkpfs pack`` CLI flags.

    Shared by the CLI backend (to run the command) and the Pack view (to show
    the equivalent command), so the displayed command always matches what runs.
    """
    flags: list[str] = [
        "--compress" if options.compress else "--no-compress",
        "--compression-level",
        str(options.compression_level),
        "--version",
        options.pfs_version.value,
        "--inode-bits",
        str(options.inode_bits),
        "--block-size",
        str(options.block_size),
        "--case-insensitive" if options.case_insensitive else "--case-sensitive",
        "--cpu-count",
        str(options.cpu_count),
        "--threshold-gain",
        str(options.threshold_gain),
        "--min-compress-size",
        str(options.min_compress_size),
    ]
    if options.max_compressed_ratio is not None:
        flags += ["--max-compressed-ratio", str(options.max_compressed_ratio)]
    if not options.adjust_output_extension:
        flags.append("--no-adjust-output-file-extension")
    if options.signed:
        flags.append("--signed")
    if options.encrypted:
        flags.append("--encrypted")
    if options.ekpfs_key:
        flags += ["--ekpfs-key", options.ekpfs_key]
    if options.new_crypt:
        flags.append("--new-crypt")
    if options.temp_folder:
        flags += ["--temp-folder", options.temp_folder]
    if options.dry_run:
        flags.append("--dry-run")
    if options.verify_after:
        flags.append("--verify")
    if mode is PackMode.FOLDER and options.require_game_files:
        flags.append("--require-game-files")
    return flags


class CliBackend:
    """An ``MkpfsBackend`` that runs a user-supplied ``mkpfs`` executable."""

    def __init__(self, executable: str | Path) -> None:
        """Initialize with the path to (or name of) an ``mkpfs`` executable."""
        self._exe: str = str(executable)

    # --- identity -----------------------------------------------------------

    def info(self) -> BackendInfo:
        """Confirm the binary is mkpfs-compatible and report its version.

        Identity is established by running ``-h`` and checking for the expected
        subcommands; the version stays ``"unknown"`` for binaries (like 0.0.5)
        that have no ``--version``.
        """
        try:
            help_text: str = subprocess.run(
                [self._exe, "-h"],
                capture_output=True,
                text=True,
                timeout=20,
            ).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            return BackendInfo(
                kind=BackendKind.CLI,
                name="unknown",
                version="unknown",
                available=False,
                detail=f"could not run {self._exe!r}: {exc}",
            )

        looks_like_mkpfs: bool = all(name in help_text for name in _EXPECTED_SUBCOMMANDS)
        if not looks_like_mkpfs:
            return BackendInfo(
                kind=BackendKind.CLI,
                name="unknown",
                version="unknown",
                available=False,
                detail=f"{self._exe!r} does not look like mkpfs (missing expected subcommands)",
            )

        return BackendInfo(
            kind=BackendKind.CLI,
            name="mkpfs",
            version=self._detect_version(),
            available=True,
            detail=self._exe,
        )

    def _detect_version(self) -> str:
        """Best-effort version detection; ``"unknown"`` when unsupported."""
        with suppress(OSError, subprocess.SubprocessError):
            completed = subprocess.run([self._exe, "--version"], capture_output=True, text=True, timeout=20)
            match = re.search(r"\d+\.\d+\.\d+", completed.stdout + completed.stderr)
            if completed.returncode == 0 and match:
                return match.group(0)
        return "unknown"

    # --- pack ---------------------------------------------------------------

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
        """Pack a folder or file by invoking ``mkpfs pack``."""
        argv: list[str] = [self._exe, "pack", mode.value, *pack_flags(mode, options), str(source), str(output_path)]
        code, out, err = self._run(argv, on_progress=progress, cancel=cancel)

        if cancel is not None and cancel.is_set():
            return PackResult(ok=False, output_path=output_path, errors=["Packing cancelled."])
        if code != 0:
            return PackResult(ok=False, output_path=output_path, errors=_error_lines(err, out, code))

        written: str | None = _search(r"Output path:\s*(.+)", out)
        return PackResult(
            ok=True,
            output_path=Path(written.strip()) if written else output_path,
            total_files=_search_int(r"Total files:\s*([\d,]+)", out),
            actual_gain_pct=_search_float(r"Actual gain achieved:\s*([\d.]+)%", out),
            elapsed_seconds=_search_float(r"Elapsed time:\s*([\d.]+)s", out),
        )

    # --- verify -------------------------------------------------------------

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
        """Verify an image by invoking ``mkpfs verify``."""
        argv: list[str] = [self._exe, "verify", str(image)]
        if source is not None:
            argv += ["--source-dir", str(source)]
        if expected_crc32 is not None:
            argv += ["--expect-crc32", f"{expected_crc32:08X}"]
        if expected_manifest_sha256:
            argv += ["--expect-manifest-sha256", expected_manifest_sha256]
        if ekpfs_key:
            argv += ["--ekpfs-key", ekpfs_key]
        if new_crypt:
            argv.append("--new-crypt")

        code, out, err = self._run(argv)
        info: ImageInfo = self._parse_verify_report(image, out)
        if code != 0:
            info.errors = _error_lines(err, out, code)
        return VerifyResult(ok=code == 0, info=info, checked_files=_search_int(r"Files hash-checked:\s*([\d,]+)", out))

    def _parse_verify_report(self, image: Path, out: str) -> ImageInfo:
        info: ImageInfo = ImageInfo(image=image)
        version: int = _search_int(r"Version:\s*(\d+)", out)
        if version:
            info.version = version
            info.version_label = "PS5" if version == 2 else "PS4"
        info.file_count = _search_int(r"Files:\s*([\d,]+)", out)
        info.dir_count = _search_int(r"Directories:\s*([\d,]+)", out)
        info.compressed_files = _search_int(r"Compressed files:\s*([\d,]+)", out)
        crc: str | None = _search(r"Data CRC32:\s*0x([0-9A-Fa-f]+)", out)
        if crc:
            info.data_crc32 = int(crc, 16)
        manifest: str | None = _search(r"Manifest SHA256:\s*([0-9a-fA-F]+)", out)
        if manifest:
            info.manifest_sha256 = manifest.lower()
        return info

    # --- inspect ------------------------------------------------------------

    def inspect(
        self,
        *,
        image: Path,
        ekpfs_key: str | None = None,
        new_crypt: bool = False,
        progress: ProgressCallback | None = None,
        cancel: CancelToken | None = None,
    ) -> InspectResult:
        """Inspect via ``mkpfs inspect`` + ``mkpfs tree`` (lossy: no sizes)."""
        meta_argv: list[str] = [self._exe, "inspect", "--format", "json", str(image)]
        if ekpfs_key:
            meta_argv += ["--ekpfs-key", ekpfs_key]
        if new_crypt:
            meta_argv.append("--new-crypt")
        meta_code, meta_out, meta_err = self._run(meta_argv)

        info: ImageInfo = ImageInfo(image=image)
        version: int = _search_int(r'"version":\s*(\d+)', meta_out)
        if version:
            info.version = version
            info.version_label = "PS5" if version == 2 else "PS4"
        info.block_size = _search_int(r'"block_size":\s*(\d+)', meta_out) or None
        if meta_code != 0:
            info.errors = _error_lines(meta_err, meta_out, meta_code)
            return InspectResult(ok=False, info=info, root=None)

        tree_argv: list[str] = [self._exe, "tree", str(image)]
        if ekpfs_key:
            tree_argv += ["--ekpfs-key", ekpfs_key]
        if new_crypt:
            tree_argv.append("--new-crypt")
        tree_code, tree_out, _tree_err = self._run(tree_argv)
        root: TreeEntry | None = _parse_ascii_tree(tree_out) if tree_code == 0 else None
        return InspectResult(ok=True, info=info, root=root)

    # --- unpack -------------------------------------------------------------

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
        """Extract an image by invoking ``mkpfs unpack``."""
        argv: list[str] = [self._exe, "unpack", str(image), str(output_dir)]
        if overwrite:
            argv.append("--overwrite")
        if ekpfs_key:
            argv += ["--ekpfs-key", ekpfs_key]
        if new_crypt:
            argv.append("--new-crypt")

        code, out, err = self._run(argv, on_progress=progress, cancel=cancel)
        if cancel is not None and cancel.is_set():
            return UnpackResult(ok=False, output_path=output_dir, errors=["Unpack cancelled."])
        if code != 0:
            return UnpackResult(ok=False, output_path=output_dir, errors=_error_lines(err, out, code))
        return UnpackResult(
            ok=True,
            output_path=output_dir,
            files_written=_search_int(r"Files written:\s*([\d,]+)", out),
            directories_created=_search_int(r"Dirs created:\s*([\d,]+)", out),
            bytes_written=_search_int(r"Bytes written:\s*([\d,]+)", out),
        )

    # --- subprocess plumbing ------------------------------------------------

    def _run(
        self,
        argv: list[str],
        *,
        on_progress: ProgressCallback | None = None,
        cancel: CancelToken | None = None,
    ) -> tuple[int, str, str]:
        """Run a command, streaming stderr for progress; capture stdout fully.

        Returns ``(exit_code, stdout, stderr)``. A set cancel token terminates
        the process. Spawn failures surface as exit code 127.
        """
        try:
            proc: subprocess.Popen[str] = subprocess.Popen(
                argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
            )
        except OSError as exc:
            return 127, "", f"failed to start {self._exe!r}: {exc}"

        stdout_chunks: list[str] = []

        def pump_stdout() -> None:
            assert proc.stdout is not None
            with suppress(Exception):
                for line in proc.stdout:
                    stdout_chunks.append(line)

        reader: threading.Thread = threading.Thread(target=pump_stdout, daemon=True)
        reader.start()
        stderr_text: str = self._pump_stderr(proc, on_progress, cancel)
        reader.join(timeout=5)
        return proc.wait(), "".join(stdout_chunks), stderr_text

    def _pump_stderr(
        self, proc: subprocess.Popen[str], on_progress: ProgressCallback | None, cancel: CancelToken | None
    ) -> str:
        """Read stderr char-by-char, splitting on CR/LF to catch live bar updates."""
        assert proc.stderr is not None
        segments: list[str] = []
        buffer: str = ""
        while True:
            if cancel is not None and cancel.is_set():
                with suppress(Exception):
                    proc.terminate()
                break
            char: str = proc.stderr.read(1)
            if char == "":
                break
            if char in ("\r", "\n"):
                if buffer:
                    self._emit_segment(buffer, on_progress)
                    segments.append(buffer)
                    buffer = ""
            else:
                buffer += char
        if buffer:
            self._emit_segment(buffer, on_progress)
            segments.append(buffer)
        return "\n".join(segments)

    def _emit_segment(self, segment: str, on_progress: ProgressCallback | None) -> None:
        """Turn one stderr segment into a progress event."""
        if on_progress is None:
            return
        match = _BAR_RE.search(segment)
        if match:
            percent: int = int(match.group(1))
            speed: str | None = match.group(3)
            on_progress(
                ProgressEvent(
                    phase=match.group(2),
                    done=percent,
                    total=100,
                    fraction=percent / 100.0,
                    message=f"{match.group(2)} @ {speed}" if speed else None,
                )
            )
        else:
            text: str = segment.strip()
            if text:
                on_progress(ProgressEvent(phase="status", message=text))


# --- module-level parsing helpers ------------------------------------------


def _search(pattern: str, text: str) -> str | None:
    """Return the first capture group of ``pattern`` in ``text``, or None."""
    match = re.search(pattern, text)
    return match.group(1) if match else None


def _search_int(pattern: str, text: str) -> int:
    """Return the first capture group as an int (commas stripped), or 0."""
    raw: str | None = _search(pattern, text)
    if raw is None:
        return 0
    with suppress(ValueError):
        return int(raw.replace(",", ""))
    return 0


def _search_float(pattern: str, text: str) -> float:
    """Return the first capture group as a float, or 0.0."""
    raw: str | None = _search(pattern, text)
    if raw is None:
        return 0.0
    with suppress(ValueError):
        return float(raw)
    return 0.0


def _error_lines(stderr_text: str, stdout_text: str, code: int) -> list[str]:
    """Build a readable error list from a failed run's output."""
    lines: list[str] = [
        line.strip()
        for line in (stderr_text.splitlines() + stdout_text.splitlines())
        if line.strip() and not _BAR_RE.search(line)
    ]
    if not lines:
        lines = [f"mkpfs exited with code {code}"]
    return lines[:12]


def _parse_ascii_tree(tree_out: str) -> TreeEntry | None:
    """Parse ``mkpfs tree`` ASCII output into a names-only TreeEntry.

    The CLI tree carries no sizes and doesn't distinguish an empty directory
    from a file, so a node is treated as a directory only if it has children
    (best-effort; documented lossiness of the CLI backend).
    """
    lines: list[str] = [line for line in tree_out.splitlines() if line.strip()]
    if not lines:
        return None

    root: TreeEntry = TreeEntry(name="/", is_dir=True)
    # Stack of (depth, entry); depth -1 is the root.
    stack: list[tuple[int, TreeEntry]] = [(-1, root)]

    for line in lines:
        stripped: str = line.lstrip()
        if stripped == "/":
            continue
        marker_pos: int = max(line.find("|-- "), line.find("`-- "))
        if marker_pos < 0:
            continue
        depth: int = marker_pos // _INDENT_WIDTH
        name: str = line[marker_pos + 4 :].strip()
        node: TreeEntry = TreeEntry(name=name, is_dir=False)

        while stack and stack[-1][0] >= depth:
            stack.pop()
        parent: TreeEntry = stack[-1][1] if stack else root
        parent.is_dir = True
        parent.children.append(node)
        stack.append((depth, node))

    return root
