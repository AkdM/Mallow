"""PfsTree — a lazily-expanding browser for a parsed image filesystem."""

from __future__ import annotations

import flet as ft

from core.backends.base import TreeEntry
from flet_helpers import py_state
from formatting import human_size
from theme import RADIUS, SPACING

# Pixels of indentation per tree depth.
_INDENT_STEP: int = 18


@ft.control(kw_only=True)
class _TreeNode(ft.Column):
    """One row in the tree; directories build their children on first expand.

    The whole tree is already parsed in memory, but the *controls* are created
    lazily so opening a huge image doesn't build thousands of widgets up front
    (plan §5: lazy-load children).

    Attributes:
        entry: The filesystem entry this row represents.
        depth: Nesting depth, for indentation.
    """

    entry: TreeEntry = py_state()
    depth: int = py_state(0)

    def build(self) -> None:
        """Build the header row; the children column fills in on expand."""
        self.spacing = 0
        self._expanded: bool = False
        self._built: bool = False
        has_children: bool = self.entry.is_dir and bool(self.entry.children)

        self._chevron: ft.Icon = ft.Icon(
            ft.Icons.CHEVRON_RIGHT if has_children else ft.Icons.REMOVE,
            size=18,
            color=ft.Colors.ON_SURFACE_VARIANT if has_children else ft.Colors.TRANSPARENT,
        )
        leaf_icon: ft.IconData = ft.Icons.FOLDER if self.entry.is_dir else ft.Icons.INSERT_DRIVE_FILE_OUTLINED
        self._children_col: ft.Column = ft.Column(spacing=0, visible=False)

        header = ft.Container(
            padding=ft.Padding(left=SPACING.sm + self.depth * _INDENT_STEP, right=SPACING.sm, top=4, bottom=4),
            border_radius=RADIUS.sm,
            ink=self.entry.is_dir,
            on_click=self._toggle if has_children else None,
            content=ft.Row(
                spacing=SPACING.xs,
                controls=[
                    self._chevron,
                    ft.Icon(leaf_icon, size=18, color=ft.Colors.PRIMARY if self.entry.is_dir else ft.Colors.ON_SURFACE_VARIANT),
                    ft.Text(value=self.entry.name, size=13, expand=True, no_wrap=True),
                    ft.Text(value=self._meta_label(), size=12, color=ft.Colors.ON_SURFACE_VARIANT),
                ],
            ),
        )
        self.controls = [header, self._children_col]

    def _meta_label(self) -> str:
        if self.entry.is_dir:
            count: int = len(self.entry.children)
            return f"{count} item{'s' if count != 1 else ''}"
        if self.entry.logical_size is None:
            return ""
        label: str = human_size(self.entry.logical_size)
        if self.entry.compressed and self.entry.stored_size is not None and self.entry.logical_size > 0:
            ratio: float = self.entry.stored_size / self.entry.logical_size * 100.0
            label = f"{label}  ·  {ratio:.0f}% stored"
        return label

    def _toggle(self, e: ft.ControlEvent) -> None:
        if not self._built:
            self._children_col.controls = [
                _TreeNode(entry=child, depth=self.depth + 1) for child in self.entry.children
            ]
            self._built = True
        self._expanded = not self._expanded
        self._children_col.visible = self._expanded
        self._chevron.icon = ft.Icons.EXPAND_MORE if self._expanded else ft.Icons.CHEVRON_RIGHT
        self.update()


@ft.control(kw_only=True)
class PfsTree(ft.Container):
    """Scrollable browser for an image's filesystem tree.

    Call :meth:`set_root` with the inspected tree (or ``None`` to clear). The
    synthetic ``"/"`` root is implicit; its children render at depth 0.

    Attributes:
        root: The tree to display, or None for the empty state.
    """

    root: TreeEntry | None = py_state(None)

    def build(self) -> None:
        """Build the scroll container and render the current root."""
        self.expand = True
        self.border_radius = RADIUS.md
        self.bgcolor = ft.Colors.SURFACE_CONTAINER_HIGH
        self.padding = SPACING.sm
        self._list: ft.Column = ft.Column(spacing=0, scroll=ft.ScrollMode.AUTO, expand=True)
        self.content = self._list
        self._render()

    def set_root(self, root: TreeEntry | None) -> None:
        """Replace the displayed tree and refresh."""
        self.root = root
        self._render()
        self.update()

    def _render(self) -> None:
        if self.root is None:
            self._list.controls = [self._placeholder("Open an image to browse its contents.")]
        elif not self.root.children:
            self._list.controls = [self._placeholder("This image is empty.")]
        else:
            self._list.controls = [_TreeNode(entry=child, depth=0) for child in self.root.children]

    def _placeholder(self, text: str) -> ft.Control:
        return ft.Container(
            padding=SPACING.lg,
            alignment=ft.Alignment.CENTER,
            content=ft.Text(value=text, size=13, color=ft.Colors.ON_SURFACE_VARIANT),
        )
