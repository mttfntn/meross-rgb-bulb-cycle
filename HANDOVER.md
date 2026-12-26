# Handover: Meross RGB Bulb Cycle

## What it is

A small Python program that makes Meross smart lights cycle through the colors, which the Meross app
can't do. It runs on a computer at home and is controlled from a page in the browser or, on Windows,
from an icon near the clock. A second mode controls lights and roller shutters from anywhere,
through the Meross cloud.

The repository is **public**: <https://github.com/mttfntn/meross-rgb-bulb-cycle>. It isn't a fork.

## What you need

- **Python 3.11 or later**, with tkinter (included in the python.org installers).
- The libraries in `requirements.txt`. The launchers install them in `.venv`; by hand:
  `python -m venv .venv`, then install with that Python.
- No lights and no account for most work: `--demo` simulates them, and so do the tests.

## How the code is organized

| Path | What it does |
|---|---|
| `meross_rgb_cycle.py` | The program: lights, cycle, web page, login, startup and restart. |
| `meross_remote.py` | The remote mode (`--remote`): lights and shutters through the cloud, with its own page. |
| `meross_tray.py` | Windows only, a separate process: the icon near the clock and its small panel. |
| `start.*`, `start-phone.*`, `remote.*`, `demo.*` | Launchers: `.bat` for Windows, `.command` for macOS (not released yet, see "Known limits"). `start` prepares `.venv`; the others call it with an option. |
| `requirements.txt` | The libraries. `meross_iot` is pinned on purpose (see "Things to know"). |
| `pyproject.toml` | Name, version and required Python. Read by the badges, `build.py` and the release. |
| `build.py` | Builds the release zip in `dist`. |
| `tests/` | One file per part; see "How to run the tests". |
| `docs/` | The pictures in the README. |
| `.github/workflows/tests.yml`, `release.yml` | CI on every push, and the release on a version tag. |
| `.github/scripts/update-size-badge.sh`, `.github/badges/size.json` | The download-size badge. |

## How the main feature works

1. **Finding the lights.** `find_lights` asks the Meross cloud for the account's devices, reads what
   each can do and its address at home, and closes the cloud connection.
2. **The cycle.** `Cycle` runs one task per light (`_drive`). At each step it computes the color for
   this moment, the light's own offset included, and `Light.show` sends it straight to the light over
   HTTP on the home network. The first step remembers the light's state, so Stop can restore it.
3. **Pace.** `Color updates` sets the fastest pace. A light that fails to answer is slowed down.
   Every 10 seconds `Light.check` compares the color the light reports with those sent, because lights
   can confirm commands and ignore them.
4. **Controls.** `create_app` serves the page and a few local addresses (`/state`, `/start`, `/off`,
   `/settings`...). The Windows panel uses the same ones.
5. **Processes.** `supervise` runs the program in a second process and starts it again when it exits
   with a restart code; that is how Restart loads changed files. `when_window_closes` turns the
   lights off when the terminal window is closed, in the few seconds Windows allows.

## How to make a change

1. Change the code and try it with `demo.bat`. With the program already open,
   **Restart** loads the change. Changes to `supervise` need the window closed and opened again.
2. Run the tests, and add one for what you changed.
3. Update the README if users will notice.
4. Commit and push to `main`. CI runs the tests on Windows.

## How to run the tests

From the project folder, with the Python in `.venv` (`.venv\Scripts\python` on Windows,
`.venv/bin/python` on a Mac):

```
python tests/test_cycle.py
python tests/test_remote.py
python tests/test_tray.py
python tests/test_package.py
python tests/test_windows.py
```

Each prints `OK` lines and stops with an error at the first failure. None uses real lights, the
Meross account or your settings.

- `test_tray.py` needs Pillow and tkinter, and skips itself without them.
- `test_windows.py` does something only on Windows: it opens a real console window with simulated
  lights, checks the icon and Restart, closes the window and checks that the lights go off.

## How to make a release

1. Set the new version in **both** `pyproject.toml` and `VERSION` in `meross_rgb_cycle.py`
   (`test_package.py` checks that they match). Commit and push, and wait for CI to pass.
2. Tag that commit with the notes as the message, and push the tag:

   ```
   git tag -a v1.1.0 -m "What changed, for users"
   git push origin v1.1.0
   ```

3. `release.yml` runs the tests, checks the tag against the version, builds the zip, publishes the
   release and commits the new size to `.github/badges/size.json` on `main`. Run `git pull` after it.

## Things to know

- **Only the home network for the cycle.** Meross limits or suspends accounts that send many cloud
  messages, so the cycle has no cloud fallback. Keep it that way.
- **`meross_iot` is pinned** because the program uses some of its internal functions, and because its
  own sending over the home network doesn't work with lights that don't use encryption: `Light._send`
  does it instead. Before upgrading, run the tests and try a real light.
- **Files outside the project,** in the user's folder: `.meross_rgb_cycle.json` (access key),
  `.meross_rgb_cycle_settings.json`, `.meross_rgb_cycle_tray.log`. Their names predate the project's
  name; renaming them would log everyone out.
- **Never commit credentials.** `.gitignore` covers those files if copied here.
- **The README badges are live.** Nothing to update by hand; don't delete `.github/badges/size.json`.

## Known limits

See the [README](README.md#known-limits). In short: tried on two MSL120DA bulbs only; shutters and
white-only lights only in simulation.

**macOS:** the code and the `.command` launchers work there (all tests passed on macOS with Python 3.11
to 3.14 on 26 December 2026), but it isn't tried with real lights, isn't in CI and isn't in the release.
To release it: add the launchers to `build.py`, a macOS job to `tests.yml` that doesn't hold back the
release (GitHub's Macs can be busy for long), and the instructions to the README.

Ideas not done yet: palettes (moving between a few chosen colors, smoother on short cycles), a sleep
timer, starting with Windows without a terminal window, an iPhone app for the remote mode.
