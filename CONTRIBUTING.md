# Contributing

Thanks for helping! The most useful thing right now is **testing on real systems** (Fedora, Arch, Flatpak, Snap): follow `TESTING.md` and open a test report.

## Code
```
python3 -m pytest
python3 -m mypy src/appwright --ignore-missing-imports
```
- All decisions live in `viewmodel.py` and the GTK-free modules; `gui.py` stays a thin layer. Please add tests for new logic.
- GTK 4.6 API only, no libadwaita, no new dependencies.
- External commands are argument lists only (no `shell=True`); names are validated before they reach a command. A test enforces this.
- User-facing text goes through `_()` and stays in plain English. `python3 tools/gen_pot.py` refreshes the translation template.

## Pull requests
Keep them small and focused, and describe what you tested and on which system.
