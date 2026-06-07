"""Helpers for defining Flet controls.

``py_state`` declares a control field that holds Python-only state — a service,
a callback, a domain object — which must not take part in Flet's UI
serialization/reconciliation. Flet sends every ordinary ``@ft.control`` field to
the Dart side; non-serializable values (or values with no Dart meaning) must be
marked with ``metadata={"skip": True}`` (see ``flet.controls.base_control``).
"""

from __future__ import annotations

from dataclasses import MISSING, field
from typing import Any

_SKIP: dict[str, bool] = {"skip": True}


def py_state(default: Any = MISSING) -> Any:
    """Declare a Python-only control field excluded from Flet serialization.

    Args:
        default: Default value. Omit for a required field (use with
            ``@ft.control(kw_only=True)`` so it can be a required keyword).

    Returns:
        A dataclass ``field`` carrying the skip metadata.
    """
    if default is MISSING:
        return field(metadata=_SKIP)
    return field(default=default, metadata=_SKIP)
