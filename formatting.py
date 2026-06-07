"""Tiny display-formatting helpers for views (no mkpfs import)."""

from __future__ import annotations


def human_size(num_bytes: int) -> str:
    """Format a byte count with binary prefixes, e.g. ``"40.12 MB"``."""
    size: float = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0:
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} PB"
