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
# A process has only one console: a helper joins the program's one to find its window
CLOSE_WINDOW = """
import ctypes, sys
from ctypes import wintypes
kernel, user = ctypes.windll.kernel32, ctypes.windll.user32
kernel.GetConsoleWindow.restype = wintypes.HWND
user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
kernel.FreeConsole()
if not kernel.AttachConsole(int(sys.argv[1])): sys.exit("no console")
window = kernel.GetConsoleWindow()
kernel.FreeConsole()
sys.exit(0 if window and user.PostMessageW(window, 0x10, 0, 0) else "no window")
"""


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


def main():
    if sys.platform != "win32":
        print("Skipped: only for Windows")
        return
    ports = range(8765, 8785)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        log, program = Path(folder) / "off.txt", Path(folder) / "program.py"
        program.write_text(PROGRAM.format(root=str(ROOT), log=str(log)))
        before = {p for p in ports if ask(p)}
        process = subprocess.Popen(
            [sys.executable, str(program), "--demo", "2", "--no-browser"],
            env={**os.environ, "USERPROFILE": folder}, creationflags=subprocess.CREATE_NEW_CONSOLE)
        try:
            port = wait("the panel", lambda: next((p for p in ports if p not in before and ask(p)), None))
            time.sleep(6)
            tray_log = Path(folder) / ".meross_rgb_cycle_tray.log"
            assert trays(port), f"the icon isn't running: {tray_log.read_text(errors='replace')}"
            print("OK icon near the clock")

            first = ask(port)["started_at"]
            ask(port, "/start", b"{}")
            ask(port, "/restart", b"{}")
            wait("the restart", lambda: (ask(port) or {}).get("started_at", first) != first)
            assert not log.exists(), "restarting turned the lights off"
            time.sleep(6)
            assert len(trays(port)) == 1, "after a restart there must be exactly one icon"
            print("OK restart")

            ask(port, "/start", b"{}")
            helper = subprocess.run([sys.executable, "-c", CLOSE_WINDOW, str(process.pid)],
                                    capture_output=True, text=True)
            assert helper.returncode == 0, helper.stderr
            wait("the lights to go off", lambda: log.exists() and len(log.read_text().split()) == 2, 8)
            assert sorted(log.read_text().split()) == ["demo1", "demo2"]
            wait("the program to end", lambda: ask(port) is None, 10)
            wait("the icon to go away", lambda: not trays(port), 15)
            print("OK closing the window")
        finally:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)


if __name__ == "__main__":
    main()
