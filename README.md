# Mallow

A cross-platform desktop GUI for **MkPFS**, the tool that builds, inspects, verifies, and extracts PlayStation File System (PFS) disk images (`.ffpfs` / `.ffpfsc`).

Mallow wraps the `mkpfs` command line in a single window. It is built with [Flet](https://flet.dev), so one Python codebase targets Windows, macOS, and Linux.

---

## What it does

Each MkPFS operation is a tab:

- **Pack** — turn a folder or a single file into a `.ffpfs` / `.ffpfsc` image. Pick a **recipe** (exFAT → image, `.ffpkg` → image, game folder one-pass or two-pass wrap) or drop into a **Custom** mode with every compression and layout option. A pinned console shows the exact `mkpfs` command, updated as you change anything, with copy.
- **Inspect** — open an image and browse its filesystem as a lazily-expanding tree, with sizes and compression ratios.
- **Verify** — check structure and payload hashes, optionally against the original source folder or expected CRC32 / SHA256, and get a pass/fail report.
- **Unpack** — extract an image back to a folder, with live per-file progress and a working cancel.
- **Settings** — choose the engine (see below) and a PFS profile version (PS4 / PS5) toggle in the header.

## Two engines

Everything goes through one interface (`core/mkpfs_service.py`) with two interchangeable backends:

- **Bundled** (default) — imports the pinned `mkpfs` library and calls it in-process. Fast, zero setup, and the tested baseline.
- **Custom CLI** (desktop only) — point Mallow at your own `mkpfs` executable (a newer, older, or forked build). Mallow validates the binary, then drives it via subprocess, parsing its progress and results. Hidden on mobile, which has no external executable to run.

The active engine and version are always shown in the header.

---

## Requirements (development)

- Python **3.11+**
- [`uv`](https://github.com/astral-sh/uv) for environment management

## Run it (development)

```bash
uv sync                  # create .venv and install pinned deps (flet + mkpfs)
uv run flet run -d -r    # launch the desktop window, hot-reloading on save
```

Use the desktop window (not `--web`): the native file/folder pickers only work in desktop mode.

## Tests

Core logic is testable without Flet, and the backend tests round-trip real `mkpfs` calls on small fixtures (pack → inspect → unpack, verify on good and corrupted images):

```bash
uv run pytest -q
```

## Updating the bundled mkpfs

1. Change the pin in `pyproject.toml` (e.g. `"mkpfs==0.0.8"`).
2. `uv sync`
3. `uv run pytest -q` — the backends call the real `mkpfs` API, so the suite flags any breakage from the new version.

## Packaging

`pyproject.toml` is configured for `flet build` (product **Mallow**, bundle id `fr.akdm.mallow`). Build each desktop target on its own OS:

```bash
uv run flet build macos      # or: windows / linux
```

`flet build` is the slow native-bundle step — use `flet run` while developing.

---

## Project layout

```
mallow/
├── main.py                  # entry: ft.run(main)
├── app.py                   # app shell: header, navigation, theming, view switching
├── theme.py                 # design tokens + light/dark themes (dark-first, compact)
├── core/
│   ├── mkpfs_service.py     # the single seam the whole app calls
│   ├── backends/
│   │   ├── base.py          # neutral result types + the MkpfsBackend protocol
│   │   ├── bundled.py       # in-process mkpfs library (default)
│   │   └── cli.py           # subprocess driver for a custom mkpfs executable
│   ├── jobs.py              # run work off the UI thread, with cancel
│   └── settings.py          # persisted engine choice + CLI path
├── views/                   # one screen per operation, plus settings
├── components/              # FilePickerCard, OptionsPanel, JobProgress, PfsTree, ResultBanner
└── tests/                   # headless tests (no display required)
```

Views and components never import `mkpfs` directly — only `core/` does, so a change to the MkPFS API or CLI is contained to one package.

## Status

Desktop functionality is complete and runs via `flet run`: all five operations work through both backends, with progress, cancel, and verification. Native packaging (`flet build`) is configured but not yet exercised, and mobile builds are a later step.

## License

Mallow is licensed under the **GNU General Public License v3.0 or later** (GPLv3+).
