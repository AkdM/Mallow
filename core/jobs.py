"""Background-job plumbing: run a long MkPFS call off the UI thread.

Flet is single-threaded; a blocking ``mkpfs`` call in an event handler freezes
the window. This module runs the work on a background thread and carries a
cancel token, while staying free of any Flet import so core logic tests headless
(plan §9). The view injects the thread spawner (``page.run_thread``) and the
finish callback that touches controls.

The work callable receives the job's cancel token (a ``threading.Event``) and
returns whatever the backend returns; progress is wired separately by the caller
(it passes its own progress callback straight into the backend).
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

# Spawns a callable on a background thread (e.g. ``flet.Page.run_thread``).
ThreadSpawner = Callable[[Callable[[], None]], None]

# Runs the actual operation; gets the cancel token, returns a result object.
Work = Callable[[threading.Event], Any]

# Called on the worker thread when the job ends, with ``(result, error)``.
# Exactly one of the two is non-None.
FinishCallback = Callable[[Any, "BaseException | None"], None]


class Job:
    """A running (or finished) background operation with cooperative cancel."""

    def __init__(self) -> None:
        self._cancel: threading.Event = threading.Event()
        self._done: threading.Event = threading.Event()

    @property
    def cancel_token(self) -> threading.Event:
        """The event a backend checks to abort. Set it via :meth:`request_cancel`."""
        return self._cancel

    @property
    def is_cancel_requested(self) -> bool:
        """Whether cancellation has been asked for."""
        return self._cancel.is_set()

    @property
    def is_done(self) -> bool:
        """Whether the work has finished (successfully, with error, or cancelled)."""
        return self._done.is_set()

    def request_cancel(self) -> None:
        """Ask the running operation to stop at its next cancellation point."""
        self._cancel.set()

    def _mark_done(self) -> None:
        self._done.set()


def run_job(*, spawner: ThreadSpawner, work: Work, on_finish: FinishCallback) -> Job:
    """Start ``work`` on a background thread and report the outcome.

    Args:
        spawner: Schedules a zero-arg callable on a background thread. In the app
            this is ``page.run_thread``; tests pass a synchronous or threaded stub.
        work: The operation. Receives the job's cancel token and returns a result.
        on_finish: Called once when the work ends, with ``(result, error)`` where
            exactly one is non-None. Runs on the worker thread, so a Flet caller
            may update controls and call ``update()`` from inside it.

    Returns:
        The :class:`Job` handle, so the caller can wire a cancel button to it.
    """
    job: Job = Job()

    def runner() -> None:
        result: Any = None
        error: BaseException | None = None
        try:
            result = work(job.cancel_token)
        except BaseException as exc:  # report, never let the thread die silently
            error = exc
        finally:
            job._mark_done()
        on_finish(result, error)

    spawner(runner)
    return job
