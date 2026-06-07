"""Mallow entry point.

Run the desktop app with ``flet run`` (or ``python main.py``).
"""

from __future__ import annotations

import flet as ft

from app import main

if __name__ == "__main__":
    ft.run(main)
