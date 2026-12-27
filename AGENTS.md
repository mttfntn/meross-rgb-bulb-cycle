# AGENTS.md: Meross RGB Bulb Cycle

Python 3.11+ program for Windows and macOS: cycles the colors of Meross lights over the home network.
Local web page (aiohttp), Windows tray panel (tkinter + Pillow + pystray), and a cloud remote mode.
People-oriented detail: [HANDOVER.md](HANDOVER.md).

## Commands (repo root, with the Python in `.venv`)

```bash
python -m pip install -r requirements.txt
python meross_rgb_cycle.py --demo 5 --no-browser   # 5 simulated lights, no account
python meross_rgb_cycle.py --remote --demo         # simulated remote mode
python tests/test_cycle.py                         # and test_remote, test_tray, test_package
python tests/test_windows.py                       # real console window; Windows only
python tests/test_mac.py                           # real terminal; macOS and Linux
python build.py                                    # dist/meross-rgb-bulb-cycle-<version>.zip
```

No test framework: each test file is a script that prints `OK ...` and raises on failure.

## Architecture

- `start_program` → `supervise` (parent process) → child runs `main`. Exit code `RESTART + n` means
  "start me again", with the panel on port `PORT + n`.
- `main` → `log_in` → `find_lights` (cloud; one `MerossManager` per search, closed at the end) →
  `Cycle` → `create_app` → `open_controls` (tray on Windows, browser elsewhere or as a fallback).
- `Cycle`: one `_drive` task per light; `lock` guards start/stop/choice of lights; `close` skips the
  lock, because the process has about 5 seconds to live.
- `autostart` (setting, off by default): `main` starts the cycle at opening, unless `other_copy` finds the
  program already open on another port. The demo hides it, because it doesn't remember settings.
- `Light` / `DemoLight` share an interface: `prepare`, `show`, `check`, `restore`, `turn_off`.
- `Light._send`: signed message, encrypted if the device supports it, POST to `http://<lan ip>/config`.
- HTTP: `GET / /state /alive`; `POST /start /stop /off /settings /light /scan /restart /quit`. POST
  needs a JSON content type (blocks other sites). `/alive` is an event stream that ends with the program.
- `meross_tray.py`: own process, talks to the HTTP API only. `draw` is pure (state → picture and
  control boxes). It exits when the server is gone or `started_at` changes.
- `meross_remote.py`: commands through the cloud with a `Budget`; panel on 127.0.0.1 only.

## Rules and pitfalls

- Never send cycle commands through the cloud: accounts get limited.
- A light's confirmation isn't proof. Too many updates freeze MSL120DA bulbs while they keep confirming
  (seen at about 8/s with their own fade on). Default is 2/s; `check` compares the reported color.
- Don't use the lights' own fade (`gradual: 1`) in the cycle: each command interrupts it.
- `meross_iot` 0.4.10.4: `_async_execute_cmd_http` sends only the message id to devices without
  encryption. Use `Light._send`.
- Windows: `.venv\Scripts\python.exe` is a launcher whose child is killed with it when the console
  closes. Start processes with `real_python`.
- Windows: the console-close handler must block until the lights are off; the process ends when it
  returns. Total time under 5 seconds (`CLOSE_TIME`).
- To close a console in a test, post `WM_CLOSE` to the real window (class `ConsoleWindowClass`, or
  `CASCADIA_HOSTING_WINDOW_CLASS` for Windows Terminal). `GetConsoleWindow` returns a fake one there.
- macOS: Python from python.org has no certificates (`CERTIFICATE_VERIFY_FAILED` at login) until the user
  installs them. `trust_websites` gives the program certifi's list through `SSL_CERT_FILE`, which must be
  set before aiohttp is imported: so `supervise` sets it for the child process.
- Windows needs `SelectorEventLoop` (aiodns); use `run()`, not `asyncio.run`.
- Pages may close only tabs opened for them, so use `webbrowser.open`, never a redirect.
- JavaScript lives inside Python strings: write `\\n` for a JavaScript `\n`.
- The remote panel moves shutters: keep it on 127.0.0.1, keep the confirmations, and never let the
  command limit block Stop.
- `.bat` needs CRLF, `.command` needs LF and the executable bit (`.gitattributes`, `build.py`).
- Version in `pyproject.toml` and `VERSION` (`meross_rgb_cycle.py`). Limits of the sliders are in
  three places: `Cycle.LIMITS`, the page, `SLIDERS` in `meross_tray.py`.
- Never commit or print credentials (`~/.meross_rgb_cycle.json`). Tests must not touch the user's home.
- UI text is English and plain.

## How changes were verified

- Tests on every push: Windows, Python 3.11 to 3.14 (`tests.yml`); macOS, 3.11 and 3.14
  (`tests-macos.yml`, which doesn't hold back a release).
- For refactoring: record every message, state and page produced by the old and new version from the
  same inputs, and compare. Version 1.0.0's cleanup gave 500 identical records.
- Pages: driven in Chromium. Tray panel: driven under Xvfb, plus `test_windows.py` on Windows.

## Release checklist

1. Version in both places; README, HANDOVER and this file up to date.
2. Push `main`; both CI workflows green for that commit.
3. `git tag -a vX.Y.Z -m "<notes for users>"` and push the tag: `release.yml` publishes.
4. Check the release, its zip and the README badges; `git pull` (the size badge is committed by CI).

## Git

`origin` is <https://github.com/mttfntn/meross-rgb-bulb-cycle>, default branch `main`. Not a fork.
Issue forms, the pull-request template and the workflows are in `.github`; also `CONTRIBUTING.md` and
`SECURITY.md`.
