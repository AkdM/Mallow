"""OptionsPanel — packing options that read/write a neutral PackOptions."""

from __future__ import annotations

from collections.abc import Callable

import flet as ft

from core.backends.base import PackOptions
from flet_helpers import py_state
from theme import RADIUS, SPACING


@ft.control(kw_only=True)
class OptionsPanel(ft.Container):
    """Compression, version, and advanced packing options.

    Defaults come straight from :class:`PackOptions` (sourced from MkPFS's own
    defaults; see ``docs/mkpfs-api-notes.md`` §3). :meth:`value` reads the current
    control state back into a :class:`PackOptions`.

    Attributes:
        on_change: Called whenever any option changes, so the owner can refresh
            (e.g. the live command preview).
    """

    on_change: Callable[[], None] | None = py_state(None)

    def build(self) -> None:
        """Build the common options plus an advanced expansion section."""
        defaults: PackOptions = PackOptions()

        self._compress = ft.Switch(label="Compress (PFSC)", value=defaults.compress, on_change=self._on_compress_toggle)
        self._level = ft.Slider(
            min=0,
            max=9,
            divisions=9,
            value=defaults.compression_level,
            label="{value}",
            on_change=self._fire_change,
        )
        self._skip_exec = ft.Checkbox(
            label="Store executables uncompressed (eboot/.prx/.sprx)",
            value=defaults.skip_executable_compression,
            on_change=self._fire_change,
        )
        self._case_insensitive = ft.Checkbox(
            label="Case-insensitive", value=defaults.case_insensitive, on_change=self._fire_change
        )
        self._verify_after = ft.Checkbox(
            label="Verify after packing", value=defaults.verify_after, on_change=self._fire_change
        )
        self._inode64 = ft.Checkbox(
            label="64-bit inodes", value=defaults.inode_bits == 64, on_change=self._fire_change
        )
        self._min_compress = ft.TextField(
            label="Min compress size (bytes)",
            value=str(defaults.min_compress_size),
            width=220,
            keyboard_type=ft.KeyboardType.NUMBER,
            on_change=self._fire_change,
        )
        self._max_ratio = ft.TextField(
            label="Max compressed ratio (%)",
            hint_text="blank = off",
            value="" if defaults.max_compressed_ratio is None else str(defaults.max_compressed_ratio),
            width=220,
            keyboard_type=ft.KeyboardType.NUMBER,
            on_change=self._fire_change,
        )

        self._level_row = ft.Row(
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(value="Level", size=13, width=48),
                ft.Container(content=self._level, expand=True),
            ],
        )
        self._sync_level_enabled()

        self.content = ft.Column(
            spacing=SPACING.sm,
            controls=[
                self._compress,
                self._level_row,
                ft.ExpansionTile(
                    title=ft.Text("Advanced options"),
                    affinity=ft.TileAffinity.LEADING,
                    controls=[
                        ft.Container(
                            padding=SPACING.sm,
                            content=ft.Column(
                                spacing=SPACING.sm,
                                controls=[
                                    self._skip_exec,
                                    self._case_insensitive,
                                    self._inode64,
                                    self._verify_after,
                                    ft.Row(
                                        spacing=SPACING.md,
                                        controls=[self._min_compress, self._max_ratio],
                                    ),
                                ],
                            ),
                        )
                    ],
                ),
            ],
        )
        self.padding = SPACING.sm
        self.border_radius = RADIUS.md
        self.bgcolor = ft.Colors.SURFACE_CONTAINER_HIGH

    def _on_compress_toggle(self, e: ft.ControlEvent) -> None:
        self._sync_level_enabled()
        self.update()
        self._fire_change(e)

    def _sync_level_enabled(self) -> None:
        self._level.disabled = not self._compress.value

    def _fire_change(self, e: ft.ControlEvent | None = None) -> None:
        if self.on_change is not None:
            self.on_change()

    def value(self) -> PackOptions:
        """Read the current control state into a :class:`PackOptions`.

        Returns defaults if called before the panel has been built (mounted).
        """
        if not hasattr(self, "_compress"):
            return PackOptions()
        return PackOptions(
            compress=bool(self._compress.value),
            compression_level=int(self._level.value),
            skip_executable_compression=bool(self._skip_exec.value),
            max_compressed_ratio=_parse_optional_int(self._max_ratio.value),
            min_compress_size=_parse_int(self._min_compress.value, default=0),
            inode_bits=64 if self._inode64.value else 32,
            case_insensitive=bool(self._case_insensitive.value),
            verify_after=bool(self._verify_after.value),
        )


def _parse_int(text: str | None, *, default: int) -> int:
    """Parse an int from a field, falling back to ``default`` on junk input."""
    try:
        return max(0, int((text or "").strip()))
    except ValueError:
        return default


def _parse_optional_int(text: str | None) -> int | None:
    """Parse an optional int; blank or junk means ``None`` (option disabled)."""
    stripped: str = (text or "").strip()
    if not stripped:
        return None
    try:
        return max(0, min(100, int(stripped)))
    except ValueError:
        return None
