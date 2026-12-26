"""
Runs the real program on a Mac, with simulated lights, in a terminal of its own:
Restart works, and closing the terminal's window turns the lights off.

Uses a scratch user folder and a free port, so it doesn't touch a copy already running.
It also works on Linux, which handles terminals in the same way.
"""
import os
import pty
import signal
import sys
import tempfile
import threading
from pathlib import Path

from test_windows import PROGRAM, ROOT, ask, wait


def check(restart):
    ports = range(8765, 8785)
    with tempfile.TemporaryDirectory() as folder:
        log, program = Path(folder) / "off.txt", Path(folder) / "program.py"
        program.write_text(PROGRAM.format(root=str(ROOT), log=str(log)))
        before = {p for p in ports if ask(p)}
        shell, terminal = pty.fork()
        if not shell:                       # started by a shell, as the launcher does
            os.environ["HOME"] = folder
            os.execv("/bin/bash", ["bash", "-c", '"$0" "$@" || exit 1', sys.executable, str(program),
                                   "--demo", "2", "--no-browser"])

        def read():                         # a terminal always reads what programs write
            try:
                while os.read(terminal, 4096):
                    pass
            except OSError:
                pass
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        port = None
        try:
            port = wait("the panel", lambda: next((p for p in ports if p not in before and ask(p)), None))
            if restart:
                first = ask(port)["started_at"]
                ask(port, "/restart", b"{}")
                wait("the restart", lambda: (ask(port) or {}).get("started_at", first) != first)
                assert not log.exists(), "restarting turned the lights off"
            ask(port, "/start", b"{}")
            # Closing a window hangs up the terminal: the shell and the program in front get SIGHUP
            os.killpg(shell, signal.SIGHUP)
            wait("the lights to go off", lambda: log.exists() and len(log.read_text().split()) == 2, 8)
            assert sorted(log.read_text().split()) == ["demo1", "demo2"]
            wait("the program to end", lambda: ask(port) is None, 10)
            print("OK closing the window" + (" after a restart" if restart else ""))
        finally:
            if port and ask(port):
                ask(port, "/quit", b"{}")
            os.close(terminal)
            os.waitpid(shell, 0)


if __name__ == "__main__":
    check(False)
    check(True)
