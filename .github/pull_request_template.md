## What this changes

<!-- What does the pull request do, and why? Link the issue it fixes, e.g. "Fixes #12". -->

## How it was tested

- [ ] `tests/test_cycle.py`, `test_remote.py`, `test_tray.py` and `test_package.py` pass
- [ ] `tests/test_windows.py` passes (on Windows) or `tests/test_mac.py` (on a Mac)
- [ ] For a bug fix: a new test that fails without the fix
- [ ] Tried by hand with the demo (if it changes a panel), on: <!-- Windows / macOS -->
- [ ] Tried with real lights (if it changes what is sent to them), model: <!-- e.g. MSL120DA -->

## Checklist

- [ ] The cycle still sends nothing through the Meross cloud
- [ ] No email address, password or access key in the code, tests or pictures
- [ ] Comments match the code
- [ ] README updated if users will notice the change
- [ ] Version bumped in `pyproject.toml` and `meross_rgb_cycle.py` (releases only)
