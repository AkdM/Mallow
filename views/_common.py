"""Shared building blocks for the operation views.

For M1 every view is an empty placeholder built from one helper, so the shell,
navigation, and theme can be exercised before any operation is wired up. As each
later milestone fills a view, it replaces the placeholder body with real content.
"""

from __future__ import annotations

import flet as ft

from theme import RADIUS, SPACING


def placeholder_body(
    *,
    icon: ft.IconData,
    title: str,
    subtitle: str,
    milestone: str,
) -> ft.Control:
    """Build a centered "not built yet" placeholder for an operation view.

    Args:
        icon: Leading glyph that identifies the operation.
        title: Operation name shown as the heading.
        subtitle: One-line description of what the view will eventually do.
        milestone: Note about which milestone wires the view up.

    Returns:
        A centered column suitable as a view's content while it is a stub.
    """
    return ft.Column(
        controls=[
            ft.Icon(icon, size=64, color=ft.Colors.PRIMARY),
            ft.Text(value=title, size=28, weight=ft.FontWeight.BOLD),
            ft.Container(
                width=460,
                content=ft.Text(
                    value=subtitle,
                    size=15,
                    color=ft.Colors.ON_SURFACE_VARIANT,
                    text_align=ft.TextAlign.CENTER,
                ),
            ),
            ft.Container(height=SPACING.sm),
            ft.Container(
                padding=SPACING.sm,
                border_radius=RADIUS.sm,
                bgcolor=ft.Colors.SECONDARY_CONTAINER,
                content=ft.Row(
                    spacing=SPACING.xs,
                    alignment=ft.MainAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(
                            ft.Icons.CONSTRUCTION,
                            size=16,
                            color=ft.Colors.ON_SECONDARY_CONTAINER,
                        ),
                        ft.Text(
                            value=milestone,
                            size=12,
                            color=ft.Colors.ON_SECONDARY_CONTAINER,
                        ),
                    ],
                ),
            ),
        ],
        alignment=ft.MainAxisAlignment.CENTER,
        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=SPACING.sm,
        expand=True,
    )
