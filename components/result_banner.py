"""ResultBanner — a themed success/failure/cancelled summary."""

from __future__ import annotations

import flet as ft

from theme import RADIUS, SPACING


@ft.control
class ResultBanner(ft.Container):
    """A dismissible status panel shown after an operation finishes.

    Hidden until one of :meth:`show_success`, :meth:`show_failure`, or
    :meth:`show_cancelled` is called. Colours come from the active theme so the
    banner reads in both light and dark mode.
    """

    def build(self) -> None:
        """Lay out the icon, title, and body; start hidden."""
        self.visible = False
        self.padding = SPACING.md
        self.border_radius = RADIUS.md
        self._icon: ft.Icon = ft.Icon(ft.Icons.INFO_OUTLINE)
        self._title: ft.Text = ft.Text(weight=ft.FontWeight.BOLD, size=16)
        self._body: ft.Column = ft.Column(spacing=SPACING.xs, tight=True)
        self.content = ft.Row(
            vertical_alignment=ft.CrossAxisAlignment.START,
            spacing=SPACING.sm,
            controls=[
                self._icon,
                ft.Column(
                    spacing=SPACING.xs,
                    expand=True,
                    controls=[self._title, self._body],
                ),
            ],
        )

    def _show(
        self,
        *,
        icon: ft.IconData,
        fg: str,
        bg: str,
        title: str,
        lines: list[str],
    ) -> None:
        self._icon.icon = icon
        self._icon.color = fg
        self._title.value = title
        self._title.color = fg
        self.bgcolor = bg
        self._body.controls = [
            ft.Text(value=line, size=13, color=fg, selectable=True) for line in lines
        ]
        self.visible = True
        self.update()

    def show_success(self, *, title: str, lines: list[str]) -> None:
        """Show a success summary."""
        self._show(
            icon=ft.Icons.CHECK_CIRCLE,
            fg=ft.Colors.GREEN_900,
            bg=ft.Colors.GREEN_100,
            title=title,
            lines=lines,
        )

    def show_failure(self, *, title: str, lines: list[str]) -> None:
        """Show a failure summary with the collected error lines."""
        self._show(
            icon=ft.Icons.ERROR,
            fg=ft.Colors.ON_ERROR_CONTAINER,
            bg=ft.Colors.ERROR_CONTAINER,
            title=title,
            lines=lines,
        )

    def show_cancelled(self, *, title: str, lines: list[str]) -> None:
        """Show a neutral cancelled summary."""
        self._show(
            icon=ft.Icons.CANCEL,
            fg=ft.Colors.ON_SECONDARY_CONTAINER,
            bg=ft.Colors.SECONDARY_CONTAINER,
            title=title,
            lines=lines,
        )

    def hide(self) -> None:
        """Hide the banner."""
        self.visible = False
        self.update()
