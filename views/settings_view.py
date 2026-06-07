"""Settings view — choose the MkPFS engine (bundled or custom CLI) (M6)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import flet as ft

from components.result_banner import ResultBanner
from core.backends.base import BackendInfo, BackendKind
from core.jobs import run_job
from core.mkpfs_service import MkpfsService, create_backend
from core.settings import Settings, save_settings
from flet_helpers import py_state
from theme import RADIUS, SPACING


def engine_label(info: BackendInfo) -> str:
    """Format an engine label for the status bar, e.g. ``"bundled · mkpfs 0.0.5"``."""
    return f"{info.kind.value} · {info.name} {info.version}"


@ft.control(kw_only=True)
class SettingsView(ft.Container):
    """Pick the engine and validate a user-supplied ``mkpfs`` executable.

    The bundled engine is always available and the safe default. The custom-CLI
    option is desktop-only (hidden on mobile, which has no external executable to
    run) and is applied only after the chosen binary validates.

    Attributes:
        service: The shared service whose backend this view swaps.
        settings: Current persisted settings (engine + CLI path).
        settings_path: Where to persist changes (None → default location).
        on_backend_changed: Called with a fresh engine label after a swap, so the
            shell can refresh its status chip.
    """

    service: MkpfsService = py_state()
    settings: Settings | None = py_state(None)
    settings_path: Path | None = py_state(None)
    on_backend_changed: Callable[[str], None] | None = py_state(None)

    def build(self) -> None:
        """Compose the engine selector, custom-CLI section, and status."""
        self.expand = True
        self.padding = SPACING.lg
        # Injected by the shell before mount; default for headless construction.
        self.settings = self.settings or Settings()

        self._picker: ft.FilePicker = ft.FilePicker()
        self._selector: ft.SegmentedButton = ft.SegmentedButton(
            selected=[self.settings.backend_kind.value],
            show_selected_icon=False,
            on_change=self._on_select,
            segments=[
                ft.Segment(value=BackendKind.BUNDLED.value, label=ft.Text("Bundled"), icon=ft.Icon(ft.Icons.INVENTORY_2)),
                ft.Segment(value=BackendKind.CLI.value, label=ft.Text("Custom CLI"), icon=ft.Icon(ft.Icons.TERMINAL)),
            ],
        )
        self._exe_field: ft.TextField = ft.TextField(
            label="mkpfs executable", read_only=True, expand=True, value=self.settings.cli_path or ""
        )
        self._validate_button: ft.FilledButton = ft.FilledButton(
            content="Validate & use", icon=ft.Icons.CHECK, on_click=self._validate
        )
        self._spinner: ft.ProgressRing = ft.ProgressRing(visible=False, width=18, height=18, stroke_width=2)
        self._cli_section: ft.Container = ft.Container(
            content=ft.Column(
                spacing=SPACING.sm,
                controls=[
                    ft.Text(
                        value="Point Mallow at another mkpfs build. It is validated before use; "
                        "options it can't support are reported rather than passed blindly.",
                        size=12,
                        color=ft.Colors.ON_SURFACE_VARIANT,
                    ),
                    ft.Row(
                        vertical_alignment=ft.CrossAxisAlignment.END,
                        spacing=SPACING.sm,
                        controls=[
                            self._exe_field,
                            ft.OutlinedButton(content="Browse…", icon=ft.Icons.FILE_OPEN, on_click=self._browse),
                            self._validate_button,
                            self._spinner,
                        ],
                    ),
                ],
            ),
            padding=SPACING.md,
            border_radius=RADIUS.md,
            bgcolor=ft.Colors.SURFACE_CONTAINER_HIGH,
            visible=self.settings.backend_kind is BackendKind.CLI,
        )
        self._active_text: ft.Text = ft.Text(size=13, weight=ft.FontWeight.W_500)
        self._banner: ResultBanner = ResultBanner()

        self.content = ft.Column(
            scroll=ft.ScrollMode.AUTO,
            spacing=SPACING.md,
            controls=[
                ft.Text(value="Settings", size=24, weight=ft.FontWeight.BOLD),
                ft.Text(value="Engine", size=16, weight=ft.FontWeight.W_500),
                self._selector,
                self._cli_section,
                self._active_text,
                self._banner,
            ],
        )

    def did_mount(self) -> None:
        """Register the picker, hide the CLI option on mobile, show the engine."""
        self.page.services.append(self._picker)
        if self._is_mobile():
            self._selector.visible = False
            self._cli_section.visible = False
        self._refresh_active_label()
        self.update()

    # --- handlers -----------------------------------------------------------

    def _on_select(self, e: ft.ControlEvent) -> None:
        chosen: str = (list(self._selector.selected) or [BackendKind.BUNDLED.value])[0]
        if chosen == BackendKind.BUNDLED.value:
            self._cli_section.visible = False
            self._apply_bundled()
        else:
            # Reveal the CLI section; the switch happens only once a binary validates.
            self._cli_section.visible = True
            self.update()

    def _apply_bundled(self) -> None:
        self.service.set_backend(create_backend(BackendKind.BUNDLED))
        self.settings.backend_kind = BackendKind.BUNDLED
        self._persist()
        self._refresh_active_label()
        self._banner.show_success(title="Using the bundled engine", lines=["The in-process mkpfs library is active."])
        self.update()

    async def _browse(self, e: ft.ControlEvent) -> None:
        files = await self._picker.pick_files(dialog_title="Choose an mkpfs executable", allow_multiple=False)
        if files:
            self._exe_field.value = files[0].path
            self.update()

    def _validate(self, e: ft.ControlEvent) -> None:
        path: str = (self._exe_field.value or "").strip()
        if not path:
            self._banner.show_failure(title="No executable", lines=["Choose an mkpfs executable first."])
            return
        self._banner.hide()
        self._set_validating(True)

        def work(cancel_token: object) -> BackendInfo:
            return create_backend(BackendKind.CLI, cli_path=Path(path)).info()

        run_job(spawner=self.page.run_thread, work=work, on_finish=self._on_validated)

    def _on_validated(self, info: BackendInfo | None, error: BaseException | None) -> None:
        self._set_validating(False)
        if error is not None or info is None:
            self._banner.show_failure(title="Validation failed", lines=[str(error) if error else "No result."])
            return
        if not info.available:
            self._banner.show_failure(title="Not a usable mkpfs", lines=[info.detail])
            self._selector.selected = [self.settings.backend_kind.value]  # revert the toggle
            self._selector.update()
            return

        path: str = (self._exe_field.value or "").strip()
        self.service.set_backend(create_backend(BackendKind.CLI, cli_path=Path(path)))
        self.settings.backend_kind = BackendKind.CLI
        self.settings.cli_path = path
        self._persist()
        self._refresh_active_label()
        self._banner.show_success(
            title="Custom CLI active",
            lines=[f"Detected {info.name} {info.version}.", f"Path: {info.detail}"],
        )

    # --- helpers ------------------------------------------------------------

    def _set_validating(self, busy: bool) -> None:
        self._spinner.visible = busy
        self._validate_button.disabled = busy
        self.update()

    def _refresh_active_label(self) -> None:
        info: BackendInfo = self.service.active_backend_info()
        label: str = engine_label(info)
        self._active_text.value = f"Active engine: {label}"
        self._active_text.update()
        if self.on_backend_changed is not None:
            self.on_backend_changed(label)

    def _persist(self) -> None:
        save_settings(self.settings, self.settings_path)

    def _is_mobile(self) -> bool:
        platform_name: str = str(getattr(self.page, "platform", "")).lower()
        return "android" in platform_name or "ios" in platform_name
