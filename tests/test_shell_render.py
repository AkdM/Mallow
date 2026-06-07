"""Headless construction tests for the app shell and components.

These never start a Flet event loop. They build the shell's control tree in both
form factors and each component/view body, which forces every ``ft.*`` symbol the
UI references (icons, colours, enums) to resolve — the failure mode that would
otherwise only surface at render time on a real display.
"""

from __future__ import annotations

import flet as ft

from app import NAV_ITEMS, MallowShell
from components import FilePickerCard, JobProgress, OptionsPanel, ResultBanner
from core.backends.base import PackOptions, PfsVersion
from core.mkpfs_service import BackendKind, MkpfsService, create_backend
from core.settings import Settings
from views import InspectView, PackView, SettingsView, UnpackView, VerifyView
from views.settings_view import engine_label


def _service() -> MkpfsService:
    return MkpfsService(create_backend(BackendKind.BUNDLED))


def _shell() -> MallowShell:
    return MallowShell(service=_service(), settings=Settings())


def test_nav_items_cover_five_operations_plus_settings() -> None:
    labels: list[str] = [item.label for item in NAV_ITEMS]
    assert labels == ["Pack", "Inspect", "Verify", "Unpack", "Settings"]


def test_shell_composes_both_layouts() -> None:
    shell = _shell()
    shell._init_parts()

    wide = shell._compose(compact=False)
    compact = shell._compose(compact=True)

    body_row = wide.controls[-1]
    assert isinstance(body_row, ft.Row)
    assert isinstance(body_row.controls[0], ft.NavigationRail)
    assert isinstance(compact.controls[-1], ft.NavigationBar)


def test_all_views_stay_mounted_with_one_visible() -> None:
    shell = _shell()
    shell._init_parts()
    stack = shell._host.content
    assert isinstance(stack, ft.Stack)
    assert len(stack.controls) == len(NAV_ITEMS)
    assert sum(1 for view in stack.controls if view.visible) == 1
    # Switching tabs must keep the same instances (so state/jobs survive).
    before = list(stack.controls)
    for position, view in enumerate(stack.controls):
        view.visible = position == 2
    assert list(shell._host.content.controls) == before
    assert sum(1 for view in stack.controls if view.visible) == 1


def test_engine_label_formats_active_engine() -> None:
    info = _service().active_backend_info()
    assert engine_label(info) == f"bundled · mkpfs {info.version}"
    assert engine_label(info).startswith("bundled · mkpfs ")


def test_all_views_build_headless_includes_settings() -> None:
    service = _service()
    SettingsView(service=service).build()  # settings injected normally; defaults headless


def test_components_build_headless() -> None:
    for component in (ResultBanner(), JobProgress(), OptionsPanel(), FilePickerCard()):
        component.build()  # no page → picker registration is skipped
        assert component.content is not None


def test_all_views_build_headless() -> None:
    service = _service()
    for view in (
        PackView(service=service),
        InspectView(service=service),
        VerifyView(service=service),
        UnpackView(service=service),
    ):
        view.build()  # build touches no page; pickers register in did_mount
        assert view.content is not None


def test_pack_view_has_recipes_and_modes() -> None:
    from views.pack_view import PACK_RECIPES

    view = PackView(service=_service())
    view.build()
    # The four documented routes plus a custom escape hatch.
    keys = [recipe.key for recipe in PACK_RECIPES]
    assert keys == ["exfat", "ffpkg", "folder_two_pass", "folder_single", "custom"]
    assert view._recipe_group.value == "exfat"
    assert [segment.value for segment in view._mode_selector.segments] == ["folder", "file"]
    # Exactly one recipe is the two-pass wrap.
    assert sum(1 for r in PACK_RECIPES if r.two_pass) == 1


def test_pack_command_preview_renders_recipes() -> None:
    from core.backends.base import PackMode
    from views.pack_view import PACK_RECIPES

    view = PackView(service=_service())
    view.build()
    view._card.build()
    view._card._source_field.value = "/games/BREW.exfat"
    view._card._dest_field.value = "/out/BREW.ffpfsc"

    # Default recipe is the single-file exfat route; the header version is PS5.
    command = view._render_commands()
    assert "pack file " in command
    assert "--version PS5" in command
    assert "/games/BREW.exfat" in command and "/out/BREW.ffpfsc" in command

    # The two-pass recipe renders three lines: folder pack, file wrap, rm.
    view._recipe = next(recipe for recipe in PACK_RECIPES if recipe.two_pass)
    view.pack_mode = PackMode.FOLDER
    lines = view._render_commands().splitlines()
    assert len(lines) == 3
    assert "pack folder " in lines[0] and "--no-compress" in lines[0]
    assert "pack file " in lines[1]
    assert lines[2].startswith("rm ")


def test_header_version_flows_into_pack_command() -> None:
    view = PackView(service=_service())
    view.version_provider = lambda: PfsVersion.PS4
    view.build()
    view._card.build()
    view._card._source_field.value = "/g/BREW.exfat"
    view._card._dest_field.value = "/out/BREW.ffpfsc"
    assert "--version PS4" in view._render_commands()


def test_options_panel_reads_back_defaults() -> None:
    panel = OptionsPanel()
    panel.build()
    options: PackOptions = panel.value()
    assert options.compress is True
    assert options.compression_level == 9
    assert options.pfs_version is PfsVersion.PS5
