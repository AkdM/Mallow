"""FilePickerCard — source picker plus destination path with auto-suggestion."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import flet as ft

from core.backends.base import PackMode
from flet_helpers import py_state
from theme import RADIUS, SPACING


@ft.control
class FilePickerCard(ft.Card):
    """Pick a source (folder or file) and choose a destination image path.

    In Flet 0.85 the picker is a service whose methods are coroutines, so the
    browse handlers are ``async`` and ``await`` the dialog directly (see
    ``docs/mkpfs-api-notes.md`` / the M1 API probe). The destination field is
    editable and auto-suggested from the source.

    Attributes:
        pick_mode: Whether Browse picks a folder or a single file.
        on_change: Called whenever the source or destination changes, so the
            owner can re-evaluate whether the operation can run.
    """

    pick_mode: PackMode = py_state(PackMode.FOLDER)
    on_change: Callable[[], None] | None = py_state(None)

    def build(self) -> None:
        """Build the source/destination rows. The picker registers on mount."""
        self.elevation = 0  # flat: it sits inside a labelled section, not a floating card
        self._picker: ft.FilePicker = ft.FilePicker()
        self._source_field: ft.TextField = ft.TextField(
            label="Source folder" if self.pick_mode is PackMode.FOLDER else "Source file",
            read_only=True,
            expand=True,
        )
        self._dest_field: ft.TextField = ft.TextField(
            label="Destination image",
            expand=True,
            on_change=self._on_dest_change,
        )
        self._browse_source: ft.OutlinedButton = ft.OutlinedButton(
            content="Browse…",
            icon=ft.Icons.FOLDER_OPEN if self.pick_mode is PackMode.FOLDER else ft.Icons.FILE_OPEN,
            on_click=self._browse_source,
        )
        browse_dest = ft.OutlinedButton(content="Save as…", icon=ft.Icons.SAVE, on_click=self._browse_dest)

        self.content = ft.Container(
            padding=SPACING.md,
            content=ft.Column(
                spacing=SPACING.sm,
                controls=[
                    ft.Row(
                        vertical_alignment=ft.CrossAxisAlignment.END,
                        spacing=SPACING.sm,
                        controls=[self._source_field, self._browse_source],
                    ),
                    ft.Row(
                        vertical_alignment=ft.CrossAxisAlignment.END,
                        spacing=SPACING.sm,
                        controls=[self._dest_field, browse_dest],
                    ),
                ],
            ),
        )

    def did_mount(self) -> None:
        """Register the file picker as a page service once mounted."""
        self.page.services.append(self._picker)

    # --- public API ---------------------------------------------------------

    @property
    def source_path(self) -> Path | None:
        """The chosen source path, or None (also None before the card is built)."""
        field = getattr(self, "_source_field", None)
        text: str = (field.value or "").strip() if field is not None else ""
        return Path(text) if text else None

    @property
    def destination_path(self) -> Path | None:
        """The chosen destination path, or None (also None before the card is built)."""
        field = getattr(self, "_dest_field", None)
        text: str = (field.value or "").strip() if field is not None else ""
        return Path(text).expanduser() if text else None

    @property
    def is_ready(self) -> bool:
        """Whether both a source and a destination have been provided."""
        return self.source_path is not None and self.destination_path is not None

    def set_enabled(self, enabled: bool) -> None:
        """Enable/disable the inputs (used to lock the card while a job runs)."""
        self._source_field.disabled = not enabled
        self._dest_field.disabled = not enabled
        self._browse_source.disabled = not enabled
        self.update()

    def set_mode(self, mode: PackMode) -> None:
        """Switch between folder and single-file picking, clearing any selection."""
        if mode is self.pick_mode:
            return
        self.pick_mode = mode
        self._source_field.label = "Source folder" if mode is PackMode.FOLDER else "Source file"
        self._browse_source.icon = ft.Icons.FOLDER_OPEN if mode is PackMode.FOLDER else ft.Icons.FILE_OPEN
        self._source_field.value = ""
        self._dest_field.value = ""
        self.update()
        self._fire_change()

    # --- handlers -----------------------------------------------------------

    async def _browse_source(self, e: ft.ControlEvent) -> None:
        picked: str | None
        if self.pick_mode is PackMode.FOLDER:
            picked = await self._picker.get_directory_path(dialog_title="Choose a source folder")
        else:
            files = await self._picker.pick_files(dialog_title="Choose a source file", allow_multiple=False)
            picked = files[0].path if files else None
        if not picked:
            return
        self._source_field.value = picked
        if not (self._dest_field.value or "").strip():
            self._dest_field.value = str(self._suggest_destination(Path(picked)))
        self.update()
        self._fire_change()

    async def _browse_dest(self, e: ft.ControlEvent) -> None:
        suggested: Path | None = self.destination_path
        if suggested is None and self.source_path is not None:
            suggested = self._suggest_destination(self.source_path)
        picked: str | None = await self._picker.save_file(
            dialog_title="Save image as",
            file_name=suggested.name if suggested else "image.ffpfsc",
            allowed_extensions=["ffpfsc", "ffpfs"],
        )
        if not picked:
            return
        self._dest_field.value = picked
        self.update()
        self._fire_change()

    def _suggest_destination(self, source: Path) -> Path:
        """Suggest a sibling output name; the backend adjusts the extension.

        For a single file the original name is kept and ``.ffpfsc`` appended
        (``BREW1234.exfat`` → ``BREW1234.exfat.ffpfsc``); for a folder the folder
        name is used.
        """
        return source.parent / f"{source.name}.ffpfsc"

    def _on_dest_change(self, e: ft.ControlEvent) -> None:
        self._fire_change()

    def _fire_change(self) -> None:
        if self.on_change is not None:
            self.on_change()


# A small spacing constant kept local so the card composes cleanly inside views.
CARD_RADIUS: int = RADIUS.md
