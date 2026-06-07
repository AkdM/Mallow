"""Mallow operation views: one screen per MkPFS operation, plus settings."""

from __future__ import annotations

from views.inspect_view import InspectView
from views.pack_view import PackView
from views.settings_view import SettingsView
from views.unpack_view import UnpackView
from views.verify_view import VerifyView

__all__ = [
    "InspectView",
    "PackView",
    "SettingsView",
    "UnpackView",
    "VerifyView",
]
