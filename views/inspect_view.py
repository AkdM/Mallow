"""Inspect view — open an image and browse its contents as a tree (M3)."""

from __future__ import annotations

from pathlib import Path

import flet as ft

from components.pfs_tree import PfsTree
from components.result_banner import ResultBanner
from core.jobs import run_job
from core.mkpfs_service import InspectResult, MkpfsService
from flet_helpers import py_state
from formatting import human_size
from theme import RADIUS, SPACING


@ft.control(kw_only=True)
class InspectView(ft.Container):
    """Open a PFS image and render its filesystem as a lazy tree.

    Inspection fully parses and hashes the image, so it runs on a background
    thread (it reports no progress, so the UI shows an indeterminate spinner;
    there is no cancel token in the library).

    Attributes:
        service: The MkPFS service used to inspect.
    """

    service: MkpfsService = py_state()

    def build(self) -> None:
        """Compose the open bar, metadata summary, tree, and banner."""
        self.expand = True
        self.padding = SPACING.lg

        self._picker: ft.FilePicker = ft.FilePicker()
        self._path_field: ft.TextField = ft.TextField(label="Image file", read_only=True, expand=True)
        self._open_button: ft.FilledButton = ft.FilledButton(
            content="Open", icon=ft.Icons.FOLDER_OPEN, on_click=self._open, disabled=True
        )
        self._spinner: ft.ProgressRing = ft.ProgressRing(visible=False, width=18, height=18, stroke_width=2)
        self._summary: ft.Container = ft.Container(visible=False)
        self._tree: PfsTree = PfsTree()
        self._banner: ResultBanner = ResultBanner()

        self.content = ft.Column(
            spacing=SPACING.md,
            expand=True,
            controls=[
                ft.Text(value="Inspect", size=24, weight=ft.FontWeight.BOLD),
                ft.Row(
                    vertical_alignment=ft.CrossAxisAlignment.END,
                    spacing=SPACING.sm,
                    controls=[
                        self._path_field,
                        ft.OutlinedButton(content="Browse…", icon=ft.Icons.FILE_OPEN, on_click=self._browse),
                        self._open_button,
                        self._spinner,
                    ],
                ),
                self._summary,
                self._banner,
                ft.Container(content=self._tree, expand=True),
            ],
        )

    def did_mount(self) -> None:
        """Register the file picker once mounted."""
        self.page.services.append(self._picker)

    # --- handlers -----------------------------------------------------------

    async def _browse(self, e: ft.ControlEvent) -> None:
        files = await self._picker.pick_files(
            dialog_title="Choose a PFS image",
            allow_multiple=False,
            allowed_extensions=["ffpfs", "ffpfsc"],
        )
        if not files:
            return
        self._path_field.value = files[0].path
        self._open_button.disabled = False
        self.update()

    def _open(self, e: ft.ControlEvent) -> None:
        text: str = (self._path_field.value or "").strip()
        if not text:
            return
        image: Path = Path(text)

        self._banner.hide()
        self._summary.visible = False
        self._summary.update()
        self._set_loading(True)

        def work(cancel_token: object) -> InspectResult:
            return self.service.inspect(image=image)

        run_job(spawner=self.page.run_thread, work=work, on_finish=self._on_finish)

    def _on_finish(self, result: InspectResult | None, error: BaseException | None) -> None:
        self._set_loading(False)
        if error is not None:
            self._tree.set_root(None)
            self._banner.show_failure(title="Could not open image", lines=[str(error)])
            return
        if result is None:
            self._banner.show_failure(title="Could not open image", lines=["No result was returned."])
            return

        self._populate_summary(result)
        self._tree.set_root(result.root)

        errors: list[str] = result.info.errors
        warnings: list[str] = result.info.warnings
        if errors:
            title: str = f"Image has {len(errors)} error(s)"
            if warnings:
                title += f", {len(warnings)} warning(s)"
            self._banner.show_failure(title=title, lines=(errors + warnings)[:12])
        elif warnings:
            self._banner.show_cancelled(
                title=f"Opened with {len(warnings)} warning(s)", lines=warnings[:12]
            )

    # --- helpers ------------------------------------------------------------

    def _set_loading(self, loading: bool) -> None:
        self._spinner.visible = loading
        self._open_button.disabled = loading or not (self._path_field.value or "").strip()
        self.update()

    def _populate_summary(self, result: InspectResult) -> None:
        info = result.info
        rows: list[tuple[str, str]] = [
            ("Version", f"{info.version_label} ({info.version})" if info.version is not None else "—"),
            ("Block size", f"{info.block_size:,} bytes" if info.block_size else "—"),
            ("Image size", human_size(info.size_bytes)),
            ("Files / Dirs", f"{info.file_count:,} / {info.dir_count:,}"),
            ("Compressed files", f"{info.compressed_files:,}"),
            ("Logical / Stored", f"{human_size(info.logical_file_bytes)} / {human_size(info.stored_file_bytes)}"),
            ("Data CRC32", f"0x{info.data_crc32:08X}"),
            ("Manifest SHA256", info.manifest_sha256 or "—"),
        ]
        self._summary.content = ft.Column(
            spacing=SPACING.xs,
            controls=[
                ft.Row(
                    controls=[
                        ft.Text(value=label, size=12, width=150, color=ft.Colors.ON_SURFACE_VARIANT),
                        ft.Text(value=value, size=12, expand=True, selectable=True),
                    ]
                )
                for label, value in rows
            ],
        )
        self._summary.padding = SPACING.md
        self._summary.border_radius = RADIUS.md
        self._summary.bgcolor = ft.Colors.SURFACE_CONTAINER_HIGH
        self._summary.visible = True
        self._summary.update()
