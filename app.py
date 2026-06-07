"""App shell: window setup, theming, navigation, and view switching.

``main`` is the Flet entry point (called by ``main.py`` via ``ft.run``). It
configures the page and mounts a :class:`MallowShell`, which owns the persistent
chrome — top bar with the active-engine label and a light/dark toggle, plus a
NavigationRail on wide windows that collapses to a bottom NavigationBar on narrow
ones — and swaps the active operation view into a single content host.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import flet as ft

from core.backends.base import MkpfsBackend, PfsVersion
from core.mkpfs_service import BackendKind, MkpfsService, create_backend
from core.settings import Settings, default_settings_path, load_settings
from flet_helpers import py_state
from theme import (
    COMPACT_WIDTH_BREAKPOINT,
    FONT,
    FONTS,
    MONO_FONT,
    RADIUS,
    SPACING,
    dark_theme,
    light_theme,
)
from views import InspectView, PackView, SettingsView, UnpackView, VerifyView
from views.settings_view import engine_label

WINDOW_TITLE: str = "Mallow — MkPFS GUI"
WINDOW_MIN_WIDTH: int = 480
WINDOW_MIN_HEIGHT: int = 520


@dataclass(frozen=True)
class NavItem:
    """One navigation entry binding a label and icons to a view factory.

    Attributes:
        label: Text shown in the rail/bar.
        icon: Unselected-state glyph.
        selected_icon: Selected-state glyph.
        factory: Builds the view control (given the service) the first time the
            entry is shown.
    """

    label: str
    icon: ft.IconData
    selected_icon: ft.IconData
    factory: Callable[[MkpfsService], ft.Control]


# The five MkPFS operations plus settings, in nav order. Views that don't yet
# use the service simply ignore it until their milestone wires them up.
NAV_ITEMS: list[NavItem] = [
    NavItem("Pack", ft.Icons.FOLDER_ZIP_OUTLINED, ft.Icons.FOLDER_ZIP, lambda s: PackView(service=s)),
    NavItem("Inspect", ft.Icons.ACCOUNT_TREE_OUTLINED, ft.Icons.ACCOUNT_TREE, lambda s: InspectView(service=s)),
    NavItem("Verify", ft.Icons.FACT_CHECK_OUTLINED, ft.Icons.FACT_CHECK, lambda s: VerifyView(service=s)),
    NavItem("Unpack", ft.Icons.UNARCHIVE_OUTLINED, ft.Icons.UNARCHIVE, lambda s: UnpackView(service=s)),
    NavItem("Settings", ft.Icons.SETTINGS_OUTLINED, ft.Icons.SETTINGS, lambda s: SettingsView(service=s)),
]


def build_initial_backend(settings: Settings) -> MkpfsBackend:
    """Build the backend the settings ask for, falling back to bundled.

    A configured custom CLI that no longer validates (moved, deleted, replaced)
    must never block startup — in that case the bundled engine is used instead.

    Args:
        settings: The loaded user settings.

    Returns:
        A ready backend; bundled unless a valid custom CLI is configured.
    """
    if settings.backend_kind is BackendKind.CLI and settings.cli_path:
        try:
            cli_backend: MkpfsBackend = create_backend(BackendKind.CLI, cli_path=Path(settings.cli_path))
            if cli_backend.info().available:
                return cli_backend
        except Exception:  # any failure → safe fallback, never crash startup
            pass
    return create_backend(BackendKind.BUNDLED)


@ft.control(kw_only=True)
class MallowShell(ft.Container):
    """Persistent app chrome with responsive navigation and a content host.

    Attributes:
        service: The MkPFS service handed to each view.
        settings: Loaded user settings (for the settings view).
        settings_path: Where the settings view persists changes.
        pfs_version: App-wide PFS profile version chosen in the header toggle.
        selected_index: Index into :data:`NAV_ITEMS` of the active view.
    """

    service: MkpfsService = py_state()
    settings: Settings = py_state()
    settings_path: Path | None = py_state(None)
    pfs_version: PfsVersion = py_state(PfsVersion.PS5)
    selected_index: int = py_state(0)

    def build(self) -> None:
        """Construct the chrome, mount the first view, and wire resize handling."""
        self.expand = True
        self._init_parts()
        if self.page is not None:
            self.page.on_resize = self._on_page_resize
        self._compact = self._is_compact()
        self.content = self._compose(compact=self._compact)

    # --- construction (page-independent, so it is unit-testable) ------------

    def _init_parts(self) -> None:
        """Build the views, content host, and top bar (no page required)."""
        self._views: list[ft.Control] = [item.factory(self.service) for item in NAV_ITEMS]
        # Inject cross-cutting wiring into the views that need it: the settings
        # view gets persistence + a chip-refresh callback; the pack view gets the
        # header's PFS-version provider (and we keep a handle to refresh it live).
        self._pack_view: PackView | None = None
        for view in self._views:
            if isinstance(view, SettingsView):
                view.settings = self.settings
                view.settings_path = self.settings_path
                view.on_backend_changed = self._set_engine_label
            elif isinstance(view, PackView):
                view.version_provider = lambda: self.pfs_version
                self._pack_view = view
        # All views stay mounted; switching tabs only toggles visibility. Swapping
        # a single host's content instead would unmount the outgoing view, wiping
        # its state (e.g. a running job's progress) and confusing Flet's diff.
        for index, view in enumerate(self._views):
            view.visible = index == self.selected_index
        self._host: ft.Container = ft.Container(
            content=ft.Stack(controls=self._views, expand=True),
            expand=True,
        )
        self._compact: bool = False
        self._topbar: ft.Control = self._make_topbar()

    def _make_topbar(self) -> ft.Control:
        """Build the top bar: wordmark, active-engine label, theme toggle."""
        self._theme_button: ft.IconButton = ft.IconButton(
            icon=ft.Icons.LIGHT_MODE_OUTLINED,  # start dark → offer light
            icon_size=18,
            tooltip="Toggle light / dark",
            on_click=self._toggle_theme,
        )
        self._engine_text: ft.Text = ft.Text(
            value=engine_label(self.service.active_backend_info()),
            size=FONT.small,
            font_family=MONO_FONT,
            color=ft.Colors.ON_SURFACE_VARIANT,
        )
        self._version_selector: ft.SegmentedButton = ft.SegmentedButton(
            selected=[self.pfs_version.value],
            show_selected_icon=False,
            on_change=self._on_version_change,
            segments=[ft.Segment(value=version.value, label=ft.Text(version.value)) for version in PfsVersion],
        )
        return ft.Container(
            padding=ft.Padding(left=SPACING.md, right=SPACING.sm, top=SPACING.xs, bottom=SPACING.xs),
            content=ft.Row(
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.INVENTORY_2_OUTLINED, color=ft.Colors.PRIMARY, size=18),
                    ft.Container(width=SPACING.xs),
                    ft.Text(value="Mallow", size=FONT.title, weight=ft.FontWeight.BOLD),
                    ft.Container(expand=True),
                    ft.Text(value="PFS", size=FONT.small, color=ft.Colors.ON_SURFACE_VARIANT),
                    ft.Container(width=SPACING.xs),
                    self._version_selector,
                    ft.Container(width=SPACING.md),
                    self._engine_text,
                    ft.Container(width=SPACING.sm),
                    self._theme_button,
                ],
            ),
        )

    def _make_rail(self) -> ft.NavigationRail:
        """Build the desktop side navigation rail."""
        return ft.NavigationRail(
            selected_index=self.selected_index,
            label_type=ft.NavigationRailLabelType.ALL,
            min_width=84,
            group_alignment=-0.9,
            destinations=[
                ft.NavigationRailDestination(icon=item.icon, selected_icon=item.selected_icon, label=item.label)
                for item in NAV_ITEMS
            ],
            on_change=self._on_nav_change,
        )

    def _make_bar(self) -> ft.NavigationBar:
        """Build the mobile bottom navigation bar."""
        return ft.NavigationBar(
            selected_index=self.selected_index,
            destinations=[
                ft.NavigationBarDestination(icon=item.icon, selected_icon=item.selected_icon, label=item.label)
                for item in NAV_ITEMS
            ],
            on_change=self._on_nav_change,
        )

    def _compose(self, *, compact: bool) -> ft.Control:
        """Assemble the full chrome for the given form factor.

        Args:
            compact: When True, use a bottom NavigationBar (phone); otherwise a
                side NavigationRail (desktop).

        Returns:
            The column that becomes this container's content.
        """
        if compact:
            return ft.Column(
                spacing=0,
                expand=True,
                controls=[self._topbar, ft.Divider(height=1), self._host, self._make_bar()],
            )
        return ft.Column(
            spacing=0,
            expand=True,
            controls=[
                self._topbar,
                ft.Divider(height=1),
                ft.Row(
                    spacing=0,
                    expand=True,
                    controls=[self._make_rail(), ft.VerticalDivider(width=1), self._host],
                ),
            ],
        )

    # --- behaviour ----------------------------------------------------------

    def _is_compact(self) -> bool:
        """Return True when the window is narrow enough for the bottom bar."""
        width: float = (self.page.width if self.page and self.page.width else 1000.0)
        return width < COMPACT_WIDTH_BREAKPOINT

    def _on_nav_change(self, e: ft.ControlEvent) -> None:
        """Show the selected view by toggling visibility (views stay mounted)."""
        index: int = int(e.data)
        if index == self.selected_index:
            return
        self.selected_index = index
        for position, view in enumerate(self._views):
            view.visible = position == index
        self.update()

    def _on_page_resize(self, e: ft.ControlEvent) -> None:
        """Swap between rail and bar layouts when crossing the breakpoint."""
        compact: bool = self._is_compact()
        if compact == self._compact:
            return
        self._compact = compact
        self.content = self._compose(compact=compact)
        self.update()

    def _set_engine_label(self, label: str) -> None:
        """Update the status-bar engine chip after a backend switch."""
        self._engine_text.value = label
        self._engine_text.update()

    def _on_version_change(self, e: ft.ControlEvent) -> None:
        """Apply the header PFS-version toggle and refresh the pack command."""
        selected: list[str] = list(self._version_selector.selected)
        self.pfs_version = PfsVersion(selected[0]) if selected else PfsVersion.PS5
        if self._pack_view is not None:
            self._pack_view.on_version_changed()

    def _toggle_theme(self, e: ft.ControlEvent) -> None:
        """Flip the page between light and dark mode."""
        if self.page is None:
            return
        going_dark: bool = self.page.theme_mode is not ft.ThemeMode.DARK
        self.page.theme_mode = ft.ThemeMode.DARK if going_dark else ft.ThemeMode.LIGHT
        self._theme_button.icon = ft.Icons.LIGHT_MODE_OUTLINED if going_dark else ft.Icons.DARK_MODE_OUTLINED
        self.page.update()


def main(page: ft.Page) -> None:
    """Flet entry point: configure the window and mount the shell.

    Args:
        page: The Flet page provided by ``ft.run``.
    """
    page.title = WINDOW_TITLE
    page.fonts = FONTS
    page.theme = light_theme()
    page.dark_theme = dark_theme()
    page.theme_mode = ft.ThemeMode.DARK  # dev-tool dark-first; the header toggle flips it
    page.padding = 0
    if page.window is not None:
        page.window.min_width = WINDOW_MIN_WIDTH
        page.window.min_height = WINDOW_MIN_HEIGHT

    settings: Settings = load_settings()
    service: MkpfsService = MkpfsService(build_initial_backend(settings))
    page.add(MallowShell(service=service, settings=settings, settings_path=default_settings_path()))
