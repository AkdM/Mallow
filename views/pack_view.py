"""Pack view — guided "recipes" for non-advanced users, plus a custom mode."""

from __future__ import annotations

import shlex
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import flet as ft

from components.file_picker_card import FilePickerCard
from components.job_progress import JobProgress
from components.options_panel import OptionsPanel
from components.result_banner import ResultBanner
from core.backends.base import PfsVersion, ProgressEvent
from core.backends.cli import pack_flags
from core.jobs import Job, run_job
from core.mkpfs_service import MkpfsService, PackMode, PackOptions, PackResult
from flet_helpers import py_state
from formatting import human_size
from theme import FONT, MONO_FONT, RADIUS, SPACING


def _section(title: str, content: ft.Control) -> ft.Control:
    """A flat, labelled section: a small caps-y header over its content.

    Replaces the old tinted "cards" — the dev-tool look groups by a label and
    whitespace, not by floating panels.
    """
    return ft.Column(
        spacing=SPACING.sm,
        controls=[
            ft.Text(
                value=title.upper(),
                size=FONT.small,
                weight=ft.FontWeight.W_600,
                color=ft.Colors.ON_SURFACE_VARIANT,
            ),
            content,
        ],
    )


# Key used by the "Custom (advanced)" choice, which reveals the manual controls.
_CUSTOM_KEY: str = "custom"

# Program shown in the command preview
_PROGRAM: list[str] = ["mkpfs"]
# Placeholders shown before a source/destination is chosen.
_SOURCE_PLACEHOLDER: str = "{SOURCE}"
_DEST_PLACEHOLDER: str = "{OUTPUT.ffpfsc}"


@dataclass(frozen=True)
class PackRecipe:
    """A one-click packing preset that mirrors a known-good mkpfs command.

    Attributes:
        key: Stable identifier used by the radio selector.
        title: Short label shown to the user.
        description: One- or two-line explanation of what the recipe does.
        mode: Folder vs single-file source.
        two_pass: When True, pack the folder uncompressed, then wrap that image
            in a compressed container (mkpfs's most reliable folder route).
        options_factory: Builds the PackOptions for a single-pass recipe.
    """

    key: str
    title: str
    description: str
    mode: PackMode
    two_pass: bool = False
    options_factory: Callable[[], PackOptions] = field(default=PackOptions)


def _file_options() -> PackOptions:
    """Defaults for `mkpfs pack file` (compress on); version comes from the header."""
    return PackOptions()


def _folder_options() -> PackOptions:
    """Defaults for `mkpfs pack folder` (single-pass); version from the header."""
    return PackOptions()


# The four documented "Works with ShadowMountPlus" routes, plus a custom escape
# hatch. Order follows the documented options 1–4.
PACK_RECIPES: list[PackRecipe] = [
    PackRecipe(
        key="exfat",
        title="Single file: .exfat → .ffpfsc  (maximum compatibility)",
        description="Wrap an exFAT image (e.g. BREW1234.exfat) into a compressed PFS container. "
        "The most broadly compatible route.",
        mode=PackMode.FILE,
        options_factory=_file_options,
    ),
    PackRecipe(
        key="ffpkg",
        title="Single file: .ffpkg → .ffpfsc",
        description="Wrap an .ffpkg package into a compressed PFS container.",
        mode=PackMode.FILE,
        options_factory=_file_options,
    ),
    PackRecipe(
        key="folder_two_pass",
        title="Game folder → .ffpfsc  (two-pass wrap, recommended)",
        description="Pack the folder uncompressed, then wrap that image in a compressed container. "
        "Two passes, but the most reliable route for a game folder.",
        mode=PackMode.FOLDER,
        two_pass=True,
    ),
    PackRecipe(
        key="folder_single",
        title="Game folder → .ffpfsc  (single-pass, experimental)",
        description="Pack the folder straight into a compressed image in one pass. Faster, but experimental.",
        mode=PackMode.FOLDER,
        options_factory=_folder_options,
    ),
    PackRecipe(
        key=_CUSTOM_KEY,
        title="Custom (advanced)",
        description="Choose folder or single-file yourself and tune every compression and version option.",
        mode=PackMode.FOLDER,
    ),
]
_RECIPE_BY_KEY: dict[str, PackRecipe] = {recipe.key: recipe for recipe in PACK_RECIPES}


@ft.control(kw_only=True)
class PackView(ft.Container):
    """Pack a source into a PFS image, guided by a recipe or a custom setup.

    Non-advanced users pick one of the documented recipes; the view then locks
    the source type and options to match a known-good command. "Custom" reveals
    the folder/file selector and the full options panel. Everything runs on a
    background thread with progress, cancel, and a result banner.

    Attributes:
        service: The MkPFS service the view packs through.
        pack_mode: Active source mode (driven by the recipe, or the custom toggle).
    """

    service: MkpfsService = py_state()
    pack_mode: PackMode = py_state(PackMode.FOLDER)
    # Returns the app-wide PFS profile version (set by the header toggle). The
    # shell injects the real provider; the default keeps the view usable alone.
    version_provider: Callable[[], PfsVersion] = py_state(lambda: PfsVersion.PS5)

    def build(self) -> None:
        """Compose the recipe selector, pickers, advanced panel, and run UI."""
        self.expand = True
        self.padding = SPACING.lg
        self._recipe: PackRecipe = PACK_RECIPES[0]
        self.pack_mode = self._recipe.mode

        self._recipe_group: ft.RadioGroup = ft.RadioGroup(
            value=self._recipe.key,
            on_change=self._on_recipe_change,
            content=ft.Column(spacing=SPACING.sm, controls=[self._recipe_row(recipe) for recipe in PACK_RECIPES]),
        )
        self._card: FilePickerCard = FilePickerCard(pick_mode=self.pack_mode, on_change=self._on_inputs_changed)

        # Advanced controls, shown only for the "Custom" recipe.
        self._mode_selector: ft.SegmentedButton = ft.SegmentedButton(
            selected=[self.pack_mode.value],
            show_selected_icon=False,
            on_change=self._on_mode_change,
            segments=[
                ft.Segment(value=PackMode.FOLDER.value, label=ft.Text("Folder"), icon=ft.Icon(ft.Icons.FOLDER)),
                ft.Segment(
                    value=PackMode.FILE.value, label=ft.Text("Single file"), icon=ft.Icon(ft.Icons.INSERT_DRIVE_FILE)
                ),
            ],
        )
        self._options: OptionsPanel = OptionsPanel(on_change=self._update_command)
        self._advanced: ft.Container = ft.Container(
            visible=False,
            content=ft.Column(spacing=SPACING.md, controls=[self._mode_selector, self._options]),
        )

        self._pack_button: ft.FilledButton = ft.FilledButton(
            content="Pack", icon=ft.Icons.FOLDER_ZIP, on_click=self._start_pack, disabled=True
        )
        self._progress: JobProgress = JobProgress()
        self._banner: ResultBanner = ResultBanner()
        self._job: Job | None = None
        self._clipboard: ft.Clipboard = ft.Clipboard()

        form: ft.Column = ft.Column(
            scroll=ft.ScrollMode.AUTO,
            expand=True,
            spacing=SPACING.lg,
            controls=[
                ft.Text(value="Pack", size=FONT.title, weight=ft.FontWeight.BOLD),
                _section("Route", self._recipe_group),
                _section("Files", self._card),
                self._advanced,
                ft.Row(alignment=ft.MainAxisAlignment.END, controls=[self._pack_button]),
                self._progress,
                self._banner,
            ],
        )
        self.content = ft.Column(expand=True, spacing=SPACING.md, controls=[form, self._command_panel()])

    def _command_panel(self) -> ft.Control:
        """A pinned, terminal-style preview of the equivalent mkpfs command(s)."""
        self._command_text: ft.Text = ft.Text(
            value=self._render_commands(),
            size=FONT.data,
            font_family=MONO_FONT,
            selectable=True,
            color=ft.Colors.ON_SURFACE,
        )
        return ft.Container(
            padding=SPACING.md,
            border_radius=RADIUS.sm,
            bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
            border=ft.Border.all(1, ft.Colors.OUTLINE_VARIANT),
            content=ft.Column(
                spacing=SPACING.xs,
                controls=[
                    ft.Row(
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.TERMINAL, size=14, color=ft.Colors.ON_SURFACE_VARIANT),
                            ft.Container(width=SPACING.xs),
                            ft.Text(
                                value="command",
                                size=FONT.small,
                                font_family=MONO_FONT,
                                color=ft.Colors.ON_SURFACE_VARIANT,
                            ),
                            ft.Container(expand=True),
                            ft.IconButton(
                                icon=ft.Icons.CONTENT_COPY,
                                icon_size=14,
                                tooltip="Copy command",
                                on_click=self._copy_command,
                            ),
                        ],
                    ),
                    self._command_text,
                ],
            ),
        )

    def did_mount(self) -> None:
        """Register the clipboard service once mounted."""
        self.page.services.append(self._clipboard)

    def _recipe_row(self, recipe: PackRecipe) -> ft.Control:
        """One radio option: a title with an indented description beneath it."""
        return ft.Column(
            spacing=0,
            controls=[
                ft.Radio(value=recipe.key, label=recipe.title),
                ft.Container(
                    padding=ft.Padding(left=32, right=0, top=0, bottom=SPACING.xs),
                    content=ft.Text(value=recipe.description, size=12, color=ft.Colors.ON_SURFACE_VARIANT),
                ),
            ],
        )

    # --- recipe / mode ------------------------------------------------------

    def _on_recipe_change(self, e: ft.ControlEvent) -> None:
        self._recipe = _RECIPE_BY_KEY.get(self._recipe_group.value or "", PACK_RECIPES[0])
        is_custom: bool = self._recipe.key == _CUSTOM_KEY
        self._advanced.visible = is_custom
        self._advanced.update()
        # Drive the source type from the recipe (custom uses its own selector).
        target_mode: PackMode = PackMode(self._mode_selector.selected[0]) if is_custom else self._recipe.mode
        self.pack_mode = target_mode
        self._card.set_mode(target_mode)
        self._refresh_ready()
        self._update_command()

    def _on_mode_change(self, e: ft.ControlEvent) -> None:
        selected: list[str] = list(self._mode_selector.selected)
        self.pack_mode = PackMode(selected[0]) if selected else PackMode.FOLDER
        self._card.set_mode(self.pack_mode)
        self._refresh_ready()
        self._update_command()

    def _on_inputs_changed(self) -> None:
        """Source/destination changed: re-evaluate readiness and the command."""
        self._refresh_ready()
        self._update_command()

    # --- command preview ----------------------------------------------------

    def _update_command(self) -> None:
        """Refresh the pinned command preview from the current state."""
        self._command_text.value = self._render_commands()
        self._command_text.update()

    def _render_commands(self) -> str:
        """Render the equivalent mkpfs command(s) for the current selection."""
        source = self._card.source_path
        destination = self._card.destination_path
        source_arg: str = str(source) if source is not None else _SOURCE_PLACEHOLDER
        dest_arg: str = str(destination) if destination is not None else _DEST_PLACEHOLDER
        recipe: PackRecipe = self._recipe

        version: PfsVersion = self.version_provider()

        def line(mode: PackMode, options: PackOptions, src: str, dst: str) -> str:
            options.pfs_version = version  # the header toggle is the single source
            return shlex.join([*_PROGRAM, "pack", mode.value, *pack_flags(mode, options), src, dst])

        if recipe.two_pass:
            intermediate: str = (
                str(destination.parent / f".{destination.stem}.pass1.tmp.dat")
                if destination is not None
                else "pfs_image.dat"
            )
            return "\n".join(
                [
                    line(
                        PackMode.FOLDER,
                        PackOptions(compress=False, adjust_output_extension=False),
                        source_arg,
                        intermediate,
                    ),
                    line(PackMode.FILE, PackOptions(), intermediate, dest_arg),
                    f"rm {shlex.quote(intermediate)}",
                ]
            )

        options: PackOptions = self._options.value() if recipe.key == _CUSTOM_KEY else recipe.options_factory()
        return line(self.pack_mode, options, source_arg, dest_arg)

    def on_version_changed(self) -> None:
        """Refresh the command preview when the header version toggle changes."""
        self._update_command()

    async def _copy_command(self, e: ft.ControlEvent) -> None:
        await self._clipboard.set(self._command_text.value)

    # --- enable/disable -----------------------------------------------------

    def _refresh_ready(self) -> None:
        if not self._is_running():
            self._pack_button.disabled = not self._card.is_ready
            self._pack_button.update()

    def _is_running(self) -> bool:
        return self._job is not None and not self._job.is_done

    def _set_running(self, running: bool) -> None:
        self._pack_button.disabled = running or not self._card.is_ready
        self._pack_button.update()
        self._card.set_enabled(not running)
        self._recipe_group.disabled = running
        self._recipe_group.update()
        self._advanced.disabled = running
        self._advanced.update()

    # --- run ----------------------------------------------------------------

    def _start_pack(self, e: ft.ControlEvent) -> None:
        source = self._card.source_path
        destination = self._card.destination_path
        if source is None or destination is None:
            return

        recipe: PackRecipe = self._recipe
        version: PfsVersion = self.version_provider()  # captured once for this run
        self._banner.hide()
        self._set_running(True)
        self._progress.start()

        if recipe.two_pass:
            def work(cancel_token: object) -> PackResult:
                return self._run_two_pass(
                    source=source, destination=destination, version=version, cancel=cancel_token
                )
        else:
            mode: PackMode = self.pack_mode
            options: PackOptions = self._options.value() if recipe.key == _CUSTOM_KEY else recipe.options_factory()
            options.pfs_version = version

            def work(cancel_token: object) -> PackResult:
                return self.service.pack(
                    source=source,
                    output_path=destination,
                    mode=mode,
                    options=options,
                    progress=self._progress.on_event,
                    cancel=cancel_token,
                )

        self._job = run_job(spawner=self.page.run_thread, work=work, on_finish=self._on_finish)
        self._progress.on_cancel = self._job.request_cancel

    def _run_two_pass(
        self, *, source: Path, destination: Path, version: PfsVersion, cancel: object
    ) -> PackResult:
        """Pack the folder uncompressed, then wrap it in a compressed container.

        Mirrors the documented two-pass command: an uncompressed intermediate
        image is built, then file-packed into the final compressed ``.ffpfsc``,
        and the intermediate is always removed. Both passes use the header's
        chosen PFS version.
        """
        intermediate: Path = destination.parent / f".{destination.stem}.pass1.tmp.dat"
        try:
            self._progress.on_event(ProgressEvent(phase="status", message="Pass 1 of 2 — packing folder (uncompressed)…"))
            pass1: PackResult = self.service.pack(
                source=source,
                output_path=intermediate,
                mode=PackMode.FOLDER,
                options=PackOptions(compress=False, adjust_output_extension=False, pfs_version=version),
                progress=self._progress.on_event,
                cancel=cancel,
            )
            if not pass1.ok:
                return pass1

            self._progress.on_event(ProgressEvent(phase="status", message="Pass 2 of 2 — wrapping into a compressed image…"))
            return self.service.pack(
                source=pass1.output_path,
                output_path=destination,
                mode=PackMode.FILE,
                options=PackOptions(pfs_version=version),
                progress=self._progress.on_event,
                cancel=cancel,
            )
        finally:
            try:
                intermediate.unlink(missing_ok=True)
            except OSError:
                pass

    def _on_finish(self, result: PackResult | None, error: BaseException | None) -> None:
        """Report the outcome (runs on the worker thread; UI updates are safe)."""
        self._progress.finish()
        self._set_running(False)

        if error is not None:
            self._banner.show_failure(title="Pack failed", lines=[str(error)])
            return
        if result is None:
            self._banner.show_failure(title="Pack failed", lines=["No result was returned."])
            return
        if self._job is not None and self._job.is_cancel_requested and not result.ok:
            self._banner.show_cancelled(title="Packing cancelled", lines=["No image was written."])
            return
        if result.ok:
            self._banner.show_success(title="Image packed", lines=self._success_lines(result))
        else:
            self._banner.show_failure(title="Pack failed", lines=result.errors or ["Unknown error."])

    def _success_lines(self, result: PackResult) -> list[str]:
        lines: list[str] = [
            f"Output: {result.output_path}",
            f"Files: {result.total_files:,}   "
            f"Uncompressed: {human_size(result.uncompressed_total_size)}   "
            f"Stored: {human_size(result.stored_total_size)}",
            f"Size reduction: {result.actual_gain_pct:.1f}%   Elapsed: {result.elapsed_seconds:.2f}s",
        ]
        if result.warnings:
            lines.append(f"Warnings: {len(result.warnings)}")
        return lines
