"""Unpack view — extract an image back to a folder (M4)."""

from __future__ import annotations

from pathlib import Path

import flet as ft

from components.job_progress import JobProgress
from components.result_banner import ResultBanner
from core.jobs import Job, run_job
from core.mkpfs_service import MkpfsService, UnpackResult
from flet_helpers import py_state
from formatting import human_size
from theme import SPACING


@ft.control(kw_only=True)
class UnpackView(ft.Container):
    """Extract an image's files into a destination folder on a worker thread.

    Extraction reports per-file progress and is genuinely cancellable, so this
    view uses the full :class:`JobProgress` (bar + cancel), unlike inspect.

    Attributes:
        service: The MkPFS service used to extract.
    """

    service: MkpfsService = py_state()

    def build(self) -> None:
        """Compose the image/destination pickers, options, progress, and banner."""
        self.expand = True
        self.padding = SPACING.lg

        self._picker: ft.FilePicker = ft.FilePicker()
        self._image_field: ft.TextField = ft.TextField(label="Image file", read_only=True, expand=True)
        self._dest_field: ft.TextField = ft.TextField(label="Destination folder", read_only=True, expand=True)
        self._overwrite: ft.Checkbox = ft.Checkbox(label="Overwrite existing files in the destination", value=False)
        self._unpack_button: ft.FilledButton = ft.FilledButton(
            content="Unpack", icon=ft.Icons.UNARCHIVE, on_click=self._start_unpack, disabled=True
        )
        self._progress: JobProgress = JobProgress()
        self._banner: ResultBanner = ResultBanner()
        self._job: Job | None = None

        self.content = ft.Column(
            scroll=ft.ScrollMode.AUTO,
            spacing=SPACING.md,
            controls=[
                ft.Text(value="Unpack", size=24, weight=ft.FontWeight.BOLD),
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
                        self._dest_field,
                        ft.OutlinedButton(content="Choose…", icon=ft.Icons.FOLDER_OPEN, on_click=self._browse_dest),
                    ],
                ),
                self._overwrite,
                ft.Row(alignment=ft.MainAxisAlignment.END, controls=[self._unpack_button]),
                self._progress,
                self._banner,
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

    async def _browse_dest(self, e: ft.ControlEvent) -> None:
        path = await self._picker.get_directory_path(dialog_title="Choose a destination folder")
        if path:
            self._dest_field.value = path
            self._refresh_ready()

    def _start_unpack(self, e: ft.ControlEvent) -> None:
        image_text: str = (self._image_field.value or "").strip()
        dest_text: str = (self._dest_field.value or "").strip()
        if not image_text or not dest_text:
            return
        image: Path = Path(image_text)
        dest: Path = Path(dest_text)
        overwrite: bool = bool(self._overwrite.value)

        self._banner.hide()
        self._set_running(True)
        self._progress.start()

        def work(cancel_token: object) -> UnpackResult:
            return self.service.unpack(
                image=image,
                output_dir=dest,
                overwrite=overwrite,
                progress=self._progress.on_event,
                cancel=cancel_token,
            )

        self._job = run_job(spawner=self.page.run_thread, work=work, on_finish=self._on_finish)
        self._progress.on_cancel = self._job.request_cancel

    def _on_finish(self, result: UnpackResult | None, error: BaseException | None) -> None:
        self._progress.finish()
        self._set_running(False)
        if error is not None:
            self._banner.show_failure(title="Unpack failed", lines=[str(error)])
            return
        if result is None:
            self._banner.show_failure(title="Unpack failed", lines=["No result was returned."])
            return
        if self._job is not None and self._job.is_cancel_requested and not result.ok:
            self._banner.show_cancelled(title="Unpack cancelled", lines=result.errors or ["Stopped."])
            return
        if result.ok:
            self._banner.show_success(
                title="Image unpacked",
                lines=[
                    f"Destination: {result.output_path}",
                    f"Files: {result.files_written:,}   Dirs: {result.directories_created:,}   "
                    f"Written: {human_size(result.bytes_written)}",
                ],
            )
        else:
            self._banner.show_failure(title="Unpack failed", lines=result.errors or ["Unknown error."])

    # --- helpers ------------------------------------------------------------

    def _refresh_ready(self) -> None:
        ready: bool = bool((self._image_field.value or "").strip()) and bool((self._dest_field.value or "").strip())
        self._unpack_button.disabled = not ready
        self.update()

    def _set_running(self, running: bool) -> None:
        ready: bool = bool((self._image_field.value or "").strip()) and bool((self._dest_field.value or "").strip())
        self._unpack_button.disabled = running or not ready
        self._unpack_button.update()
