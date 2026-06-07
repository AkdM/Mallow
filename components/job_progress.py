"""JobProgress — progress bar, live status log, elapsed time, and cancel."""

from __future__ import annotations

import time
from collections.abc import Callable

import flet as ft

from core.backends.base import ProgressEvent
from flet_helpers import py_state
from theme import RADIUS, SPACING

# Only redraw the bar when the fraction moves at least this much, so a build that
# emits thousands of per-file steps does not flood the UI thread with updates.
_BAR_EPSILON: float = 0.01


@ft.control
class JobProgress(ft.Container):
    """Live progress for a running operation.

    The owning view calls :meth:`start` before launching the job, feeds it
    :class:`ProgressEvent` values via :meth:`on_event` (from the worker thread —
    Flet allows control updates there), and calls :meth:`finish` when done. The
    cancel button invokes :attr:`on_cancel`.

    Attributes:
        on_cancel: Invoked when the user clicks cancel.
    """

    on_cancel: Callable[[], None] | None = py_state(None)

    def build(self) -> None:
        """Lay out the bar, phase/elapsed line, log, and cancel button."""
        self.visible = False
        self.padding = SPACING.md
        self.border_radius = RADIUS.md
        self.bgcolor = ft.Colors.SURFACE_CONTAINER_HIGH

        self._bar: ft.ProgressBar = ft.ProgressBar(value=0.0, border_radius=RADIUS.sm)
        self._phase: ft.Text = ft.Text(value="", size=13, weight=ft.FontWeight.W_500)
        self._elapsed: ft.Text = ft.Text(value="0.0s", size=12, color=ft.Colors.ON_SURFACE_VARIANT)
        self._log: ft.ListView = ft.ListView(spacing=2, height=120, auto_scroll=True)
        self._cancel_button: ft.OutlinedButton = ft.OutlinedButton(
            content="Cancel",
            icon=ft.Icons.STOP_CIRCLE_OUTLINED,
            on_click=self._handle_cancel,
        )

        self._start_time: float = 0.0
        self._last_fraction: float = -1.0

        self.content = ft.Column(
            spacing=SPACING.sm,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[self._phase, self._elapsed],
                ),
                self._bar,
                ft.Container(
                    border_radius=RADIUS.sm,
                    bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST,
                    padding=SPACING.sm,
                    content=self._log,
                ),
                ft.Row(alignment=ft.MainAxisAlignment.END, controls=[self._cancel_button]),
            ],
        )

    def start(self) -> None:
        """Reset and reveal the progress panel for a new job."""
        self._start_time = time.time()
        self._last_fraction = -1.0
        self._bar.value = None  # indeterminate until the first real fraction
        self._phase.value = "Starting…"
        self._elapsed.value = "0.0s"
        self._log.controls = []
        self._cancel_button.disabled = False
        self.visible = True
        self.update()

    def on_event(self, event: ProgressEvent) -> None:
        """Apply one progress event (throttled for the bar)."""
        dirty: bool = False

        if event.message:
            self._log.controls.append(
                ft.Text(value=event.message, size=12, color=ft.Colors.ON_SURFACE_VARIANT)
            )
            dirty = True

        if event.phase and event.phase != "status":
            label: str = event.phase.capitalize()
            if event.total:
                label = f"{label} — {event.done}/{event.total}"
            if self._phase.value != label:
                self._phase.value = label
                dirty = True

        if event.fraction is not None and abs(event.fraction - self._last_fraction) >= _BAR_EPSILON:
            self._bar.value = event.fraction
            self._last_fraction = event.fraction
            dirty = True

        elapsed_label: str = f"{time.time() - self._start_time:.1f}s"
        if self._elapsed.value != elapsed_label:
            self._elapsed.value = elapsed_label
            dirty = True

        if dirty:
            self.update()

    def finish(self) -> None:
        """Disable cancel and hide the panel once the job is done."""
        self._cancel_button.disabled = True
        self.visible = False
        self.update()

    def _handle_cancel(self, e: ft.ControlEvent) -> None:
        self._cancel_button.disabled = True
        self._phase.value = "Cancelling…"
        self.update()
        if self.on_cancel is not None:
            self.on_cancel()
