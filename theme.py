"""App-wide theme: dev-tool design tokens plus light/dark ``Theme`` builders.

Mallow wraps a CLI, so it leans into a dev-tool look: dark-first, dense
(compact visual density), flat panels separated by hairlines rather than tinted
floating cards, a single accent colour, and a monospace family for *data*
(paths, commands, hashes, sizes, the tree). UI labels use the system sans.

One seed colour drives the Material 3 accent; surfaces stay near-neutral because
components avoid heavy container tints and use ``DIVIDER``/``OUTLINE`` hairlines.
"""

from __future__ import annotations

from dataclasses import dataclass

import flet as ft

# Mallow-flower pink-violet, used sparingly as the single accent (primary action,
# active nav, focus, progress) — not as a surface wash.
SEED_COLOR: str = "#C2477F"

# Monospace family for data. Registered on the page from FONTS at startup; if the
# download is unavailable it falls back to the platform default.
MONO_FONT: str = "Roboto Mono"
FONTS: dict[str, str] = {
    MONO_FONT: "https://github.com/google/fonts/raw/main/apache/robotomono/static/RobotoMono-Regular.ttf",
}

# Below this window width we show a bottom NavigationBar (phone shape); at or
# above it, a side NavigationRail (desktop shape). See app.MallowShell.
COMPACT_WIDTH_BREAKPOINT: int = 760


@dataclass(frozen=True)
class Spacing:
    """Tight spacing scale in logical pixels (dev-tool density)."""

    xs: int = 4
    sm: int = 8
    md: int = 12
    lg: int = 16
    xl: int = 24


@dataclass(frozen=True)
class Radius:
    """Small corner-radius scale — crisp, tool-like, not pill-shaped."""

    sm: int = 4
    md: int = 6
    lg: int = 10


@dataclass(frozen=True)
class FontSize:
    """Compact type scale. Section headers are small; data is mono at `data`."""

    title: int = 15
    header: int = 13
    body: int = 13
    label: int = 12
    data: int = 12
    small: int = 11


SPACING: Spacing = Spacing()
RADIUS: Radius = Radius()
FONT: FontSize = FontSize()


def _theme() -> ft.Theme:
    """Shared Material 3 theme: seeded accent, compact density, system font."""
    return ft.Theme(
        color_scheme_seed=SEED_COLOR,
        use_material3=True,
        visual_density=ft.VisualDensity.COMPACT,
    )


def light_theme() -> ft.Theme:
    """Build the light theme (compact, seeded accent)."""
    return _theme()


def dark_theme() -> ft.Theme:
    """Build the dark theme (compact, seeded accent) — the default mode."""
    return _theme()
