"""Verify view — check an image and show a structured pass/fail report (M4)."""

from __future__ import annotations

from pathlib import Path

import flet as ft

from components.result_banner import ResultBanner
from core.jobs import run_job
from core.mkpfs_service import MkpfsService, VerifyResult
from flet_helpers import py_state
from formatting import human_size
from theme import RADIUS, SPACING


@ft.control(kw_only=True)
class VerifyView(ft.Container):
    """Verify an image's structure and payload hashes, optionally vs a source.

    Verification fully parses and hashes the image (no progress, no cancel in the
    library), so it runs on a worker thread behind an indeterminate spinner and
    reports a pass/fail banner plus a detail panel.

    Attributes:
        service: The MkPFS service used to verify.
    """

    service: MkpfsService = py_state()

    def build(self) -> None:
        """Compose the image/source pickers, expected-hash inputs, and report."""
        self.expand = True
        self.padding = SPACING.lg

        self._picker: ft.FilePicker = ft.FilePicker()
        self._image_field: ft.TextField = ft.TextField(label="Image file", read_only=True, expand=True)
        self._source_field: ft.TextField = ft.TextField(
            label="Compare against source folder (optional)", read_only=True, expand=True
        )
        self._expect_crc32: ft.TextField = ft.TextField(label="Expected CRC32 (hex)", hint_text="optional", width=240)
        self._expect_sha256: ft.TextField = ft.TextField(
            label="Expected manifest SHA256", hint_text="optional", width=420
        )
        self._verify_button: ft.FilledButton = ft.FilledButton(
            content="Verify", icon=ft.Icons.FACT_CHECK, on_click=self._start_verify, disabled=True
        )
        self._spinner: ft.ProgressRing = ft.ProgressRing(visible=False, width=18, height=18, stroke_width=2)
        self._banner: ResultBanner = ResultBanner()
        self._details: ft.Container = ft.Container(visible=False)

        self.content = ft.Column(
            scroll=ft.ScrollMode.AUTO,
            spacing=SPACING.md,
            controls=[
                ft.Text(value="Verify", size=24, weight=ft.FontWeight.BOLD),
                ft.Row(
                    vertical_alignment=ft.CrossAxisAlignment.END,
                    spacing=SPACING.sm,
                    controls=[
                        self._image_field,
                        ft.OutlinedButton(content="Browse…", icon=ft.Icons.FILE_OPEN, on_click=self._browse_image),
                    ],
                ),
                ft.Row(
                    vertical_alignment=ft.CrossAxisAlignment.END,
                    spacing=SPACING.sm,
                    controls=[
                        self._source_field,
                        ft.OutlinedButton(content="Choose…", icon=ft.Icons.FOLDER_OPEN, on_click=self._browse_source),
                        ft.IconButton(icon=ft.Icons.CLEAR, tooltip="Clear source", on_click=self._clear_source),
                    ],
                ),
                ft.ExpansionTile(
                    title=ft.Text("Expected hashes (optional)"),
                    affinity=ft.TileAffinity.LEADING,
                    controls=[
                        ft.Container(
                            padding=SPACING.sm,
                            content=ft.Row(spacing=SPACING.md, controls=[self._expect_crc32, self._expect_sha256]),
                        )
                    ],
                ),
                ft.Row(
                    alignment=ft.MainAxisAlignment.END,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=SPACING.sm,
                    controls=[self._spinner, self._verify_button],
                ),
                self._banner,
                self._details,
            ],
        )

    def did_mount(self) -> None:
        """Register the file picker once mounted."""
        self.page.services.append(self._picker)

    # --- handlers -----------------------------------------------------------

    async def _browse_image(self, e: ft.ControlEvent) -> None:
        files = await self._picker.pick_files(
            dialog_title="Choose a PFS image", allow_multiple=False, allowed_extensions=["ffpfs", "ffpfsc"]
        )
        if files:
            self._image_field.value = files[0].path
            self._refresh_ready()

    async def _browse_source(self, e: ft.ControlEvent) -> None:
        path = await self._picker.get_directory_path(dialog_title="Choose the original source folder")
        if path:
            self._source_field.value = path
            self.update()

    def _clear_source(self, e: ft.ControlEvent) -> None:
        self._source_field.value = ""
        self.update()

    def _start_verify(self, e: ft.ControlEvent) -> None:
        image_text: str = (self._image_field.value or "").strip()
        if not image_text:
            return
        image: Path = Path(image_text)
        source_text: str = (self._source_field.value or "").strip()
        source: Path | None = Path(source_text) if source_text else None

        expected_crc32: int | None
        try:
            expected_crc32 = _parse_crc32(self._expect_crc32.value)
        except ValueError:
            self._banner.show_failure(title="Invalid input", lines=["Expected CRC32 must be hex, e.g. 7F528D1F."])
            return
        expected_sha256: str | None = (self._expect_sha256.value or "").strip().lower() or None

        self._banner.hide()
        self._details.visible = False
        self._details.update()
        self._set_loading(True)

        def work(cancel_token: object) -> VerifyResult:
            return self.service.verify(
                image=image,
                source=source,
                expected_crc32=expected_crc32,
                expected_manifest_sha256=expected_sha256,
            )

        run_job(spawner=self.page.run_thread, work=work, on_finish=self._on_finish)

    def _on_finish(self, result: VerifyResult | None, error: BaseException | None) -> None:
        self._set_loading(False)
        if error is not None:
            self._banner.show_failure(title="Verification error", lines=[str(error)])
            return
        if result is None:
            self._banner.show_failure(title="Verification error", lines=["No result was returned."])
            return

        self._populate_details(result)
        if result.ok:
            self._banner.show_success(
                title="Verification passed",
                lines=[f"{result.checked_files:,} file(s) hash-checked, no errors."],
            )
        else:
            self._banner.show_failure(
                title=f"Verification failed — {len(result.info.errors)} error(s)",
                lines=result.info.errors[:12],
            )

    # --- helpers ------------------------------------------------------------

    def _set_loading(self, loading: bool) -> None:
        self._spinner.visible = loading
        self._verify_button.disabled = loading or not (self._image_field.value or "").strip()
        self.update()

    def _refresh_ready(self) -> None:
        self._verify_button.disabled = not (self._image_field.value or "").strip()
        self.update()

    def _populate_details(self, result: VerifyResult) -> None:
        info = result.info
        rows: list[tuple[str, str]] = [
            ("Version", f"{info.version_label} ({info.version})" if info.version is not None else "—"),
            ("Files / Dirs", f"{info.file_count:,} / {info.dir_count:,}"),
            ("Compressed files", f"{info.compressed_files:,}"),
            ("Logical / Stored", f"{human_size(info.logical_file_bytes)} / {human_size(info.stored_file_bytes)}"),
            ("Data CRC32", f"0x{info.data_crc32:08X}"),
            ("Manifest SHA256", info.manifest_sha256 or "—"),
            ("Warnings", str(len(info.warnings))),
        ]
        controls: list[ft.Control] = [
            ft.Row(
                controls=[
                    ft.Text(value=label, size=12, width=150, color=ft.Colors.ON_SURFACE_VARIANT),
                    ft.Text(value=value, size=12, expand=True, selectable=True),
                ]
            )
            for label, value in rows
        ]
        for warning_text in info.warnings[:12]:
            controls.append(ft.Text(value=f"⚠ {warning_text}", size=12, color=ft.Colors.ON_SURFACE_VARIANT))

        self._details.content = ft.Column(spacing=SPACING.xs, controls=controls)
        self._details.padding = SPACING.md
        self._details.border_radius = RADIUS.md
        self._details.bgcolor = ft.Colors.SURFACE_CONTAINER_HIGH
        self._details.visible = True
        self._details.update()


def _parse_crc32(text: str | None) -> int | None:
    """Parse an optional CRC32 hex string into an int, or None when blank."""
    value: str = (text or "").strip().lower()
    if not value:
        return None
    if value.startswith("0x"):
        value = value[2:]
    if not value or len(value) > 8:
        raise ValueError("crc32 out of range")
    return int(value, 16)
