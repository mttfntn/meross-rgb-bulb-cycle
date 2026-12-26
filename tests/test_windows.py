"""
Runs the real program on Windows, with simulated lights, in a console window of its own:
the icon near the clock starts, Restart works, and closing the window turns the lights off.

Uses a scratch user folder and a free port, so it doesn't touch a copy already running.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROGRAM = """
import sys
sys.path.insert(0, {root!r})
import meross_rgb_cycle as m
async def turn_off(self):
    with open({log!r}, "a") as f:
        f.write(self.id + "\\n")
m.DemoLight.turn_off = turn_off
if __name__ == "__main__":
    m.start_program()
"""
CONSOLES = ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS")     # classic, and Windows Terminal


def consoles():
    """The console windows now open."""
    import ctypes
    from ctypes import wintypes
    user, found = ctypes.WinDLL("user32"), set()
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumWindows.argtypes = [callback, wintypes.LPARAM]
    user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]

    def look(window, _):
        name = ctypes.create_unicode_buffer(100)
        user.GetClassNameW(window, name, 100)
        if name.value in CONSOLES:
            found.add(window)
        return True
    user.EnumWindows(callback(look), 0)
    return found


def close(window):
    """The same as clicking the X."""
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL("user32")
    user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    assert user.PostMessageW(window, 0x10, 0, 0)


def ask(port, path="/state", data=None):
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=3) as reply:
            return json.load(reply)
    except (OSError, ValueError):
        return None


def wait(what, condition, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        result = condition()
        if result:
            return result
        time.sleep(0.2)
    raise AssertionError(f"timed out: {what}")


def trays(port):
    """Process ids of the icon started for this port."""
    command = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*meross_tray.py*:%d*' "
               "-and $_.Name -like 'python*' } | ForEach-Object { $_.ProcessId }" % port)
    return subprocess.run(["powershell", "-NoProfile", "-Command", command],
                          capture_output=True, text=True).stdout.split()


def check_panel(port):
    """Open the small panel as a click on the icon would, and press Start and Stop in it."""
    sys.path.insert(0, str(ROOT))
    import meross_tray as mt
    panel = mt.Panel(mt.Link(f"http://127.0.0.1:{port}"), mt.screen_scale())

    def until(what, condition):
        def step():
            panel.root.update()
            return condition()
        wait(what, step, 10)
    until("the panel's data", lambda: panel.link.state)
    panel.toggle()
    until("the panel to open", panel.window.winfo_ismapped)
    left, top, right, bottom = mt.work_area(panel.root)
    x, y = panel.window.winfo_x(), panel.window.winfo_y()
    assert left <= x and x + panel.window.winfo_width() <= right, "outside the screen"
    assert top <= y and y + panel.window.winfo_height() <= bottom, "over the taskbar"
    for expected in (True, False):
        panel.do("cycle")
        until("the button to work", lambda: panel.link.state["running"] is expected)
    panel.root.destroy()
    print("OK small panel")


def check(kind, launcher, full):
    ports = range(8765, 8785)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        log, program = Path(folder) / "off.txt", Path(folder) / "program.py"
        program.write_text(PROGRAM.format(root=str(ROOT), log=str(log)))
        before, windows = {p for p in ports if ask(p)}, consoles()
        process = subprocess.Popen(
            [*launcher, sys.executable, str(program), "--demo", "2", "--no-browser"],
            env={**os.environ, "USERPROFILE": folder},
            creationflags=0 if launcher else subprocess.CREATE_NEW_CONSOLE)
        try:
            port = wait("the panel", lambda: next((p for p in ports if p not in before and ask(p)), None))
            tray_log = Path(folder) / ".meross_rgb_cycle_tray.log"
            time.sleep(6)
            assert trays(port), f"the icon isn't running: {tray_log.read_text(errors='replace')}"
            if full:
                print("OK icon near the clock")
                check_panel(port)
                first = ask(port)["started_at"]
                ask(port, "/start", b"{}")
                ask(port, "/restart", b"{}")
                wait("the restart", lambda: (ask(port) or {}).get("started_at", first) != first)
                assert not log.exists(), "restarting turned the lights off"
                time.sleep(6)
                assert len(trays(port)) == 1, "after a restart there must be exactly one icon"
                print("OK restart")

            ask(port, "/start", b"{}")
            window, = consoles() - windows
            close(window)
            wait("the lights to go off", lambda: log.exists() and len(log.read_text().split()) == 2, 8)
            assert sorted(log.read_text().split()) == ["demo1", "demo2"]
            wait("the program to end", lambda: ask(port) is None, 10)
            wait("the icon to go away", lambda: not trays(port), 15)
            print(f"OK closing the window ({kind})")
        finally:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)


def main():
    if sys.platform != "win32":
        print("Skipped: only for Windows")
        return
    check("the system's default console", [], True)
    check("classic console", ["conhost.exe"], False)


if __name__ == "__main__":
    main()
