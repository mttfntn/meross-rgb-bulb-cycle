"""
Icon near the Windows clock, with a small Windows-style panel to control the cycle.

meross_rgb_cycle.py starts this by itself on Windows. It runs as a separate process and uses
the same local address as the page in the browser, so a problem here can't stop the lights.
It closes by itself when the program ends.

  Link    talks with the program in a background thread
  draw    paints the panel as a picture, and says where the controls are
  Panel   the window: shows the picture and turns clicks, wheel and keys into commands
"""
import json
import queue
import sys
import threading
import time
import tkinter as tk
import urllib.request
import webbrowser
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageFont, ImageTk

WIDTH, PAD = 340, 20                # sizes are in pixels at 100% scaling
SMOOTH = 3                          # shapes are drawn this much bigger, then reduced


def duration(v):
    return f"{v} s" if v < 60 else f"{v // 60} min" + (f" {v % 60} s" if v % 60 else "")


SLIDERS = {                         # key: (label, lowest, highest, step, text)
    "duration": ("Cycle", 10, 600, 5, duration),
    "brightness": ("Brightness", 1, 100, 1, lambda v: f"{v}%"),
    "offset": ("Color offset", 0, 180, 5, lambda v: f"{v}°"),
    "saturation": ("Saturation", 0, 100, 1, lambda v: f"{v}%"),
    "speed": ("Color updates", 1, 8, 1, lambda v: f"{v}/s"),
}

DARK = SimpleNamespace(back="#2c2c2c", text="#ffffff", soft="#c8c8c8", fill="#3a3a3a", hover="#444444",
                       border="#4a4a4a", rail="#9a9a9a", thumb="#454545", accent="#60cdff",
                       on_accent="#000000", bad="#ff99a4", empty="#3f3f3f")
LIGHT = SimpleNamespace(back="#f9f9f9", text="#1b1b1b", soft="#5d5d5d", fill="#ffffff", hover="#f3f3f3",
                        border="#d6d6d6", rail="#8a8a8a", thumb="#ffffff", accent="#005fb8",
                        on_accent="#ffffff", bad="#c42b1c", empty="#e4e4e4")


def windows_theme():
    """Follow the colors chosen in the Windows settings."""
    theme = SimpleNamespace(**vars(DARK))
    try:
        import winreg

        def read(path, name):
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                return winreg.QueryValueEx(key, name)[0]
        base = r"Software\Microsoft\Windows\CurrentVersion"
        light = bool(read(base + r"\Themes\Personalize", "AppsUseLightTheme"))
        theme = SimpleNamespace(**vars(LIGHT if light else DARK))
        shade = 4 if light else 1           # Windows uses a darker or lighter shade of the accent
        palette = read(base + r"\Explorer\Accent", "AccentPalette")
        if len(palette) >= 4 * shade + 3:
            theme.accent = "#" + bytes(palette[4 * shade:4 * shade + 3]).hex()
    except (ImportError, OSError):
        pass
    return theme


_fonts = {}


def font(size, bold=False):
    if (size, bold) not in _fonts:
        names = (["seguisb.ttf", "Inter-SemiBold.otf"] if bold else ["segoeui.ttf", "Inter-Regular.otf"])
        for name in names:
            try:
                _fonts[size, bold] = ImageFont.truetype(name, size)
                break
            except OSError:
                continue
        else:
            _fonts[size, bold] = ImageFont.load_default(size)
    return _fonts[size, bold]


def rainbow(size, active):
    """The icon: a color wheel, grey when the cycle is stopped."""
    big = size * 4
    image = Image.new("RGBA", (big, big))
    paint = ImageDraw.Draw(image)
    for angle in range(0, 360, 6):
        color = f"hsv({angle}, {85 if active else 0}%, {100 if active else 65}%)"
        paint.pieslice((0, 0, big - 1, big - 1), angle - 90, angle - 83, fill=color)
    hole = big * 0.3
    paint.ellipse((hole, hole, big - hole, big - hole), fill=(0, 0, 0, 0))
    return image.resize((size, size), Image.Resampling.LANCZOS)


# ---------------------------------------------------------------- drawing

def draw(state, values, scale, theme, hover=None, focus=None):
    """Returns the picture and the controls in it: a list of (name, box), in real pixels."""
    lights = state["lights"]
    active = [l for l in lights if l["on"]]
    colors = sum(l["kind"] == "color" for l in active)
    whites = sum(l["kind"] == "white" for l in active)
    sliders = [k for k in SLIDERS if not (k == "offset" and colors < 2 and whites < 2)
               and not (k == "saturation" and not colors)] if lights else []

    # Everything is first placed in pixels at 100%, then painted at the right scale
    shapes, texts, controls = [], [], []

    def box(x0, y0, x1, y1, radius, fill, outline=None):
        shapes.append(("box", (x0, y0, x1, y1), radius, fill, outline))

    def text(x, y, content, size=14, color=theme.text, anchor="lm", bold=False, room=None):
        texts.append((x, y, content, size, color, anchor, bold, room))

    def button(name, x0, y, x1, label, main=False, enabled=True):
        fill = theme.accent if main and enabled else theme.hover if hover == name and enabled else theme.fill
        box(x0, y, x1, y + 32, 4, fill, None if main and enabled else theme.border)
        color = theme.soft if not enabled else theme.on_accent if main else theme.text
        text((x0 + x1) / 2, y + 16, label, color=color, anchor="mm", room=x1 - x0 - 8)
        if enabled:
            controls.append((name, (x0, y, x1, y + 32)))

    y = PAD
    if lights:
        columns = min(4, len(lights))
        cell = (WIDTH - 2 * PAD) / columns if columns > 2 else 110
        size = 52 if len(lights) <= 4 else 40
        for start in range(0, len(lights), columns):
            row = lights[start:start + columns]
            left = (WIDTH - cell * len(row)) / 2
            for i, light in enumerate(row):
                x, name = left + cell * (i + 0.5), "light:" + light["id"]
                circle = (x - size / 2, y, x + size / 2, y + size)
                if not light["on"]:
                    box(*circle, size / 2, theme.back, theme.border)
                else:
                    color = "#%02x%02x%02x" % tuple(light["rgb"]) if light["rgb"] else theme.empty
                    box(*circle, size / 2, color, theme.text if hover == name else None)
                label = theme.bad if light["error"] else theme.text if light["on"] else theme.soft
                text(x, y + size + 13, light["name"], 12, label, "mm", room=cell - 8)
                controls.append((name, (x - cell / 2 + 4, y - 4, x + cell / 2 - 4, y + size + 24)))
            y += size + 34
        y += 4
    else:
        message = "Looking for lights…" if state["scanning"] else "No Meross lights found"
        text(WIDTH / 2, y + 14, message, color=theme.soft, anchor="mm")
        y += 44

    half = WIDTH / 2
    button("cycle", PAD, y, half - 4, "Stop" if state["running"] else "Start", True,
           bool(active) or state["running"])
    button("off", half + 4, y, WIDTH - PAD, "Turn off", enabled=bool(active))
    y += 50

    for key in sliders:
        label, low, high, _, show = SLIDERS[key]
        value = values[key]
        at = PAD + 10 + (WIDTH - 2 * PAD - 20) * (max(low, min(high, value)) - low) / (high - low)
        text(PAD, y + 8, label)
        text(WIDTH - PAD, y + 8, show(value), color=theme.soft, anchor="rm")
        middle = y + 32
        box(PAD, middle - 2, WIDTH - PAD, middle + 2, 2, theme.rail)
        box(PAD, middle - 2, at, middle + 2, 2, theme.accent)
        box(at - 10, middle - 10, at + 10, middle + 10, 10, theme.thumb, theme.border)
        dot = 7 if hover == "slide:" + key else 6
        box(at - dot, middle - dot, at + dot, middle + dot, dot, theme.accent)
        controls.append(("slide:" + key, (PAD, middle - 13, WIDTH - PAD, middle + 13)))
        y += 52

    problems = [f"{l['name']}: {l['error']}" for l in lights if l["error"]] or state["notes"]
    for line in problems[:3]:
        text(PAD, y + 8, line, 12, theme.bad if lights and any(l["error"] for l in lights) else theme.soft,
             room=WIDTH - 2 * PAD)
        y += 20
    y += 6
    third = (WIDTH - 2 * PAD - 16) / 3
    button("browser", PAD, y, PAD + third, "Browser")
    button("scan", PAD + third + 8, y, PAD + 2 * third + 8, "Scanning…" if state["scanning"] else "Scan",
           enabled=not state["scanning"] and not state["demo"])
    button("restart", WIDTH - PAD - third, y, WIDTH - PAD, "Restart")
    y += 32 + PAD

    width, height = round(WIDTH * scale), round(y * scale)
    image = Image.new("RGB", (width * SMOOTH, height * SMOOTH), theme.back)
    paint, s = ImageDraw.Draw(image), scale * SMOOTH
    for _, place, radius, fill, outline in shapes:
        place = [v * s for v in place]
        if place[2] - place[0] >= 1:
            paint.rounded_rectangle(place, radius * s, fill, outline, max(1, round(s)) if outline else 0)
    if focus:
        for name, place in controls:
            if name == focus:
                paint.rounded_rectangle([v * s + (-2 if i < 2 else 2) * s for i, v in enumerate(place)],
                                        6 * s, None, theme.text, round(2 * s))
    image = image.reduce(SMOOTH)
    paint = ImageDraw.Draw(image)
    for x, at, content, size, color, anchor, bold, room in texts:
        face = font(round(size * scale), bold)
        if room and paint.textlength(content, face) > room * scale:
            while content and paint.textlength(content + "…", face) > room * scale:
                content = content[:-1]
            content += "…"
        paint.text((x * scale, at * scale), content, color, face, anchor)
    return image, [(name, tuple(v * scale for v in place)) for name, place in controls]


# ---------------------------------------------------------------- link with the program

class Link:
    """Keeps the latest state and sends commands, without ever blocking the window."""

    def __init__(self, url):
        self.url, self.state, self.lost = url, None, False
        self.commands = queue.Queue()
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        threading.Thread(target=self._work, daemon=True).start()

    def send(self, path, **data):
        self.commands.put((path, data))

    def _ask(self, path, data=None):
        request = urllib.request.Request(self.url + path, headers={"Content-Type": "application/json"},
                                         data=None if data is None else json.dumps(data).encode())
        with self._open(request, timeout=70 if path == "/scan" else 15) as reply:
            return json.load(reply)

    def _work(self):
        failures, first = 0, None
        while failures < 3:
            try:
                path, data = self.commands.get(timeout=0.6)
                while path == "/settings" and not self.commands.empty() and self.commands.queue[0][0] == path:
                    data.update(self.commands.get()[1])     # only the last position of a slider matters
            except queue.Empty:
                path, data = "/state", None
            if path == "/scan":             # long: keep showing the lights meanwhile
                threading.Thread(target=self._quietly, args=(path, data), daemon=True).start()
                continue
            try:
                state = self._ask(path, data)
                failures = 0
            except (OSError, ValueError):
                failures += 1
                continue
            first = first or state["started_at"]
            if state["started_at"] != first:
                break                       # restarted: the new program opens its own icon
            self.state = state
        self.lost = True

    def _quietly(self, path, data):
        try:
            self._ask(path, data)
        except (OSError, ValueError):
            pass


# ---------------------------------------------------------------- window

class Panel:
    def __init__(self, link, scale=1.0, theme=windows_theme, area=None):
        self.link, self.scale, self.theme, self.area = link, scale, theme, area
        self.root = tk.Tk()
        self.root.withdraw()
        self.window = tk.Toplevel(self.root)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.label = tk.Label(self.window, borderwidth=0, highlightthickness=0)
        self.label.pack()
        self.controls, self.changed = [], {}
        self.hover = self.focus = self.pressed = self.painted = None
        self.visible, self.hidden_at = False, 0.0
        self.requests = queue.Queue()       # functions asked for by the icon's thread
        self.on_change = lambda state: None
        for event, action in (("<Motion>", self._move), ("<Leave>", self._leave), ("<ButtonPress-1>", self._press),
                              ("<B1-Motion>", self._drag), ("<ButtonRelease-1>", self._release),
                              ("<MouseWheel>", self._wheel)):
            self.label.bind(event, action)
        self.window.bind("<Key>", self._key)
        self.window.bind("<FocusOut>", lambda _: self.hide())
        self.root.after(50, self._tick)

    # showing and hiding

    def toggle(self):
        # A click on the icon first takes the focus away, which already hides the panel
        if self.visible or time.monotonic() - self.hidden_at < 0.3:
            self.hide()
        else:
            self.show()

    def show(self):
        if not self.link.state:
            return
        self.colors, self.focus, self.painted = self.theme(), None, None
        self.visible = True
        self._paint()
        self.window.deiconify()
        self.window.lift()
        self.window.focus_force()
        round_corners(self.window)

    def hide(self):
        if self.visible:
            self.visible, self.hidden_at, self.pressed = False, time.monotonic(), None
            self.window.withdraw()

    def _paint(self):
        state, now = self.link.state, time.monotonic()
        self.changed = {k: (v, at) for k, (v, at) in self.changed.items() if now - at < 1.5}
        values = {k: self.changed[k][0] if k in self.changed else state[k] for k in SLIDERS}
        look = json.dumps([state, values, self.hover, self.focus])
        if look == self.painted:
            return
        self.painted = look
        left, top, right, bottom = self.area or work_area(self.root)
        scale = self.scale
        image, self.controls = draw(state, values, scale, self.colors, self.hover, self.focus)
        if image.height > bottom - top - 16:            # many lights on a small screen
            scale *= (bottom - top - 16) / image.height
            image, self.controls = draw(state, values, scale, self.colors, self.hover, self.focus)
        self.picture = ImageTk.PhotoImage(image)
        self.label.configure(image=self.picture)
        gap = round(12 * self.scale)
        self.window.geometry(f"{image.width}x{image.height}+{right - image.width - gap}+{max(top, bottom - image.height - gap)}")

    def _tick(self):
        while not self.requests.empty():
            self.requests.get()()
        if self.link.lost:
            self.root.destroy()
            return
        if self.link.state:
            self.on_change(self.link.state)
            if self.visible:
                self._paint()
        self.root.after(50, self._tick)

    # mouse and keyboard

    def _at(self, event):
        return next((name for name, (x0, y0, x1, y1) in self.controls
                     if x0 <= event.x <= x1 and y0 <= event.y <= y1), None)

    def _move(self, event):
        self.hover = self._at(event)

    def _leave(self, _):
        if not self.pressed:
            self.hover = None

    def _press(self, event):
        self.focus, self.pressed = None, self._at(event)
        self._drag(event)

    def _drag(self, event):
        if self.pressed and self.pressed.startswith("slide:"):
            key = self.pressed[6:]
            x0, _, x1, _ = dict(self.controls)[self.pressed]
            edge = 10 * (x1 - x0) / (WIDTH - 2 * PAD)
            low, high = SLIDERS[key][1:3]
            self._set(key, low + (high - low) * (event.x - x0 - edge) / (x1 - x0 - 2 * edge))

    def _release(self, event):
        name, self.pressed = self.pressed, None
        if name and name == self._at(event):
            self.do(name)

    def _wheel(self, event):
        name = self._at(event)
        if name and name.startswith("slide:"):
            self._nudge(name[6:], 1 if event.delta > 0 else -1)

    def _key(self, event):
        names = [name for name, _ in self.controls]
        if event.keysym == "Escape":
            self.hide()
        elif event.keysym in ("Tab", "ISO_Left_Tab") and names:
            back = event.state & 1 or event.keysym == "ISO_Left_Tab"
            at = names.index(self.focus) if self.focus in names else (0 if back else -1)
            self.focus = names[(at + (-1 if back else 1)) % len(names)]
        elif self.focus in names and event.keysym in ("space", "Return"):
            self.do(self.focus)
        elif (self.focus or "").startswith("slide:") and event.keysym in ("Left", "Down", "Right", "Up"):
            self._nudge(self.focus[6:], 1 if event.keysym in ("Right", "Up") else -1)
        return "break"

    # commands

    def _nudge(self, key, direction):
        value = self.changed[key][0] if key in self.changed else self.link.state[key]
        self._set(key, value + direction * SLIDERS[key][3])

    def _set(self, key, value):
        _, low, high, step, _ = SLIDERS[key]
        value = max(low, min(high, round(value / step) * step))
        if value != (self.changed[key][0] if key in self.changed else self.link.state[key]):
            self.link.send("/settings", **{key: value})
        self.changed[key] = (value, time.monotonic())

    def do(self, name):
        state = self.link.state
        if name == "cycle":
            self.link.send("/stop" if state["running"] else "/start")
        elif name == "autostart":
            self.link.send("/settings", autostart=not state["autostart"])
        elif name in ("off", "scan", "restart", "quit"):
            self.link.send("/" + name)
        elif name == "browser":
            webbrowser.open(self.link.url)
            self.hide()
        elif name.startswith("light:"):
            light = next((l for l in state["lights"] if l["id"] == name[6:]), None)
            if light:
                self.link.send("/light", id=light["id"], on=not light["on"])


# ---------------------------------------------------------------- Windows details

def work_area(root):
    """The screen without the taskbar: left, top, right, bottom."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        area = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0):
            return area.left, area.top, area.right, area.bottom
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def round_corners(window):
    """Rounded corners and shadow, on Windows 11."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        try:
            ancestor = ctypes.windll.user32.GetAncestor
            ancestor.restype, ancestor.argtypes = wintypes.HWND, [wintypes.HWND, wintypes.UINT]
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(ancestor(window.winfo_id(), 2)), 33, ctypes.byref(ctypes.c_int(2)), 4)
        except OSError:
            pass


def screen_scale():
    """Draw at the screen's real resolution, so that the panel isn't blurry."""
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        return ctypes.windll.user32.GetDpiForSystem() / 96
    except (OSError, AttributeError):
        return 1.0


def main(url):
    import pystray
    panel = Panel(Link(url), screen_scale())

    def ask(action):                # the icon lives in another thread
        return lambda *_: panel.requests.put(action)

    def running(_=None):
        return bool(panel.link.state and panel.link.state["running"])

    item = pystray.MenuItem
    icon = pystray.Icon("meross_rgb_cycle", rainbow(64, False), "Meross RGB Bulb Cycle", pystray.Menu(
        item("Controls", ask(panel.toggle), default=True),
        item(lambda _: "Stop" if running() else "Start", ask(lambda: panel.do("cycle"))),
        item("Turn off lights", ask(lambda: panel.do("off"))),
        item("Start the cycle when the program opens", ask(lambda: panel.do("autostart")),
             checked=lambda _: bool(panel.link.state and panel.link.state["autostart"])),
        pystray.Menu.SEPARATOR,
        item("Open in browser", ask(lambda: panel.do("browser"))),
        item("Restart", ask(lambda: panel.do("restart"))),
        item("Quit and turn off lights", ask(lambda: panel.do("quit")))))
    shown = [False, False]

    def refresh(state):
        if state["running"] != shown[0]:
            shown[0] = state["running"]
            icon.icon = rainbow(64, shown[0])
            icon.update_menu()
        if state["autostart"] != shown[1]:
            shown[1] = state["autostart"]
            icon.update_menu()
    panel.on_change = refresh
    icon.run_detached()
    try:
        panel.root.mainloop()
    finally:
        icon.stop()


if __name__ == "__main__":
    main(sys.argv[1])
