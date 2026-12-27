"""Checks the picture and the controls of the Windows panel, without opening any window."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    import meross_tray as mt
except ImportError as e:
    print(f"Skipped: this test needs Pillow and tkinter ({e})")
    sys.exit()

SETTINGS = {"duration": 60, "brightness": 70, "saturation": 100, "offset": 60, "speed": 2, "autostart": False}


def state(kinds, **changes):
    lights = [{"id": str(i), "name": f"A rather long light name {i}", "kind": kind, "error": None,
               "on": True, "rgb": [255, 0, 0]} for i, kind in enumerate(kinds)]
    return {"lights": lights, "notes": [], "running": True, "scanning": False, "demo": False,
            "started_at": 1, **SETTINGS, **changes}


def controls(kinds, scale=1.0, **changes):
    image, found = mt.draw(state(kinds, **changes), SETTINGS, scale, mt.DARK)
    for name, (x0, y0, x1, y1) in found:
        assert 0 <= x0 < x1 <= image.width and 0 <= y0 < y1 <= image.height, f"{name} is outside"
    return image, dict(found)


def check_drawing():
    for scale in (1.0, 1.25, 1.5, 2.0):
        image, found = controls(["color"] * 2, scale)
        assert image.width == round(mt.WIDTH * scale)
        assert {"cycle", "off", "browser", "scan", "restart", "light:0", "slide:offset"} <= found.keys()
        x0, y0, x1, _ = found["light:0"]
        assert image.getpixel((round((x0 + x1) / 2), round(y0 + 30 * scale))) == (255, 0, 0), "wrong color"
    assert "slide:offset" not in controls(["color"])[1]
    assert "slide:saturation" not in controls(["white", "white"])[1]
    assert len([n for n in controls(["color"] * 12)[1] if n.startswith("light:")]) == 12
    assert not any(n.startswith("slide:") for n in controls([], running=False)[1])
    print("OK drawing")


def check_menu():
    """Build the real icon and menu, stopping just before they are shown."""
    try:
        import os
        os.environ.setdefault("PYSTRAY_BACKEND", "dummy" if sys.platform != "win32" else "win32")
        import pystray
    except ImportError:
        print("Skipped menu: pystray not installed")
        return
    from types import SimpleNamespace
    asked, icons = [], []

    class FakePanel:
        def __init__(self, link, scale):
            self.link, self.requests, self.do = link, SimpleNamespace(put=lambda f: f()), asked.append
            self.toggle = lambda: asked.append("toggle")
            self.root = SimpleNamespace(mainloop=lambda: [i(icons[0]) for i in icons[0].menu.items if i.text != "- - - -"])

    class FakeIcon(pystray.Icon):
        def __init__(self, *options):
            super().__init__(*options)
            icons.append(self)

        def run_detached(self): pass
        def stop(self): pass
    real = mt.Panel, mt.Link, mt.screen_scale, pystray.Icon
    mt.Panel, mt.Link, mt.screen_scale, pystray.Icon = (
        FakePanel, lambda url: SimpleNamespace(state=state(["color"])), lambda: 1, FakeIcon)
    try:
        mt.main("http://127.0.0.1:1")
    finally:
        mt.Panel, mt.Link, mt.screen_scale, pystray.Icon = real
    assert asked == ["toggle", "cycle", "off", "autostart", "browser", "restart", "quit"], asked
    assert [i.text for i in icons[0].menu.items][1] == "Stop"
    print("OK icon menu")


if __name__ == "__main__":
    check_drawing()
    check_menu()
