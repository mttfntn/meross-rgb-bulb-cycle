"""Runs the cycle against a simulated Meross bulb, plain and encrypted."""
import asyncio
import base64
import json
import os
import signal
import subprocess
import sys
import tempfile
from datetime import datetime
from hashlib import md5
from pathlib import Path
from types import SimpleNamespace

from aiohttp import ClientSession, ClientTimeout, web
from Cryptodome.Cipher import AES

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import meross_rgb_cycle as mrc
from meross_iot.controller.device import BaseDevice
from meross_iot.device_factory import _build_cached_type
from meross_iot.manager import MerossManager
from meross_iot.model.credentials import MerossCloudCreds

KEY, MAC = "k" * 32, "48:e1:e9:00:00:01"
UUID = "2001015803200329186048e1e9000001"
AES_KEY = md5((UUID[3:22] + KEY[1:9] + MAC + KEY[10:28]).encode()).hexdigest().encode()
LIGHT = {"capacity": 6, "channel": 0, "rgb": 255, "temperature": 30, "luminance": 50}


def aes():
    return AES.new(AES_KEY, AES.MODE_CBC, b"0" * 16)


async def check(encrypted):
    received = []

    async def config(req):
        body = await req.read()
        if encrypted:
            body = aes().decrypt(base64.b64decode(body)).rstrip(b"\0")
        msg = json.loads(body)
        h = msg["header"]
        assert h["sign"] == md5(f"{h['messageId']}{KEY}{h['timestamp']}".encode()).hexdigest()
        received.append((h["namespace"], msg["payload"]))
        data = {}
        if h["method"] == "GET":
            data = {"all": {"digest": {"togglex": [{"channel": 0, "onoff": 0}], "light": LIGHT}}}
        out = json.dumps({"header": {"method": "ACK"}, "payload": data}).encode()
        if encrypted:
            out = base64.b64encode(aes().encrypt(out + b"\0" * (-len(out) % 16)))
        return web.Response(body=out)

    app = web.Application()
    app.router.add_post("/config", config)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]

    abilities = {"Appliance.Control.Light": {"capacity": 7}, "Appliance.Control.ToggleX": {},
               "Appliance.System.All": {}}
    if encrypted:
        abilities.update({"Appliance.Encrypt.Suite": {}, "Appliance.Encrypt.ECDHE": {}})
    creds = MerossCloudCreds("t", KEY, "1", "a@b", datetime.now(), "d", "m")
    manager = MerossManager(http_client=SimpleNamespace(cloud_credentials=creds))
    dev = _build_cached_type(f"fake{encrypted}", abilities, BaseDevice)(device_uuid=UUID, manager=manager)
    dev._inner_ip, dev._mac_address = f"127.0.0.1:{port}", MAC

    async with ClientSession(timeout=ClientTimeout(total=3)) as s:
        cycle = mrc.Cycle([mrc.Light(dev, manager, s)])
        cycle.update({"duration": 10})
        await cycle.start()
        await asyncio.sleep(2)
        assert cycle.state()["lights"][0]["error"] is None
        await cycle.stop()
        colors = {p["light"]["rgb"] for n, p in received[2:-2]}
        assert received[1][1]["togglex"]["onoff"] == 1, "not turned on"
        assert len(colors) >= 3, "color does not change"
        assert received[-2][1]["light"] == LIGHT, "initial color not restored"
        assert received[-1][1]["togglex"]["onoff"] == 0, "not turned off again"

        await runner.cleanup()
        await cycle.start()
        await asyncio.sleep(2 if sys.platform != "win32" else 10)
        assert "Not responding" in (cycle.state()["lights"][0]["error"] or ""), "error not reported"
        await cycle.stop()
    print(f"OK {'encrypted' if encrypted else 'plain'} bulb")


def check_settings():
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "settings.json"
        mrc.Cycle(settings_file=file).update({"offset": 90, "duration": 5})
        saved = mrc.Cycle(settings_file=file).settings
        assert saved["offset"] == 90, "offset not remembered"
        assert saved["duration"] == 10, "limits not applied"
        for damaged in ("{", "[1]", '{"offset": null}'):
            file.write_text(damaged)
            assert mrc.Cycle(settings_file=file).settings["offset"] == 0, "damaged file not ignored"

    cycle = mrc.Cycle(mrc.demo_lights(2))
    cycle.update({"offset": 180})
    cycle._advance = lambda: 0.0    # freeze the phase
    assert [cycle.rgb(l) for l in cycle.lights] == [(255, 0, 0), (0, 255, 255)], "wrong offset"
    print("OK settings and color offset")


async def check_adapting():
    """Different lights, lights left out, and lights that appear while running."""
    assert [mrc.kind_of(c) for c in (7, 5, 6, 4, 0)] == ["color", "color", "white", "dim", None]

    sent = []
    for capacity in (6, 4):
        dev = SimpleNamespace(uuid="x", name="x", abilities={mrc.LIGHT: {"capacity": capacity}})
        light = mrc.Light(dev, None, None)

        async def fake_send(method, namespace, payload):
            sent.append(payload["light"])
        light._send = fake_send
        await light.show((255, 0, 0), 1.0, 40)
    assert sent[0] == {"channel": 0, "capacity": 6, "gradual": 0, "temperature": 100, "luminance": 40}
    assert sent[1] == {"channel": 0, "capacity": 4, "gradual": 0, "luminance": 40}

    async def scan():
        return mrc.demo_lights(12), ["Desk: offline"]

    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "settings.json"
        cycle = mrc.Cycle(mrc.demo_lights(2), scan, file)
        first = cycle.lights[0]
        await cycle.start()
        await cycle.choose({"id": "demo2", "on": False})
        await cycle.rescan()
        await asyncio.sleep(0.6)
        state = {l["id"]: l for l in cycle.state()["lights"]}
        assert len(state) == 12 and first in cycle.lights, "new lights not added"
        assert state["demo2"]["rgb"] is None and not state["demo2"]["on"], "light not left out"
        assert all(l["rgb"] for i, l in state.items() if i != "demo2"), "a light is not cycling"
        assert [l.name for l in cycle.lights][1:10:8] == ["Light 2", "Light 10"], "wrong order"
        assert cycle.state()["notes"] == ["Desk: offline"]
        await cycle.stop()
        assert not cycle.tasks and not any(l["rgb"] for l in cycle.state()["lights"])
        assert mrc.Cycle(settings_file=file).left_out == {"demo2"}, "choice not remembered"

        async def broken():
            raise OSError("no network")
        cycle.scan = broken
        await cycle.rescan()
        assert len(cycle.lights) == 12 and not cycle.scanning, "a failed search lost the lights"
    print("OK adapting to the lights found")


async def check_pace():
    """A quick light gets many small steps, a struggling one is slowed down."""
    async def count(failing):
        light, sent = mrc.demo_lights(1)[0], []

        async def show(*command):
            sent.append(command)
            await asyncio.sleep(0.03)
            if failing and len(sent) % 2:
                raise OSError("busy")
        light.show = show
        cycle = mrc.Cycle([light])
        cycle.update({"speed": 8})
        await cycle.start()
        await asyncio.sleep(4)
        await cycle.stop()
        return len(sent)

    quick, slow = await asyncio.gather(count(False), count(True))
    assert quick >= 16, "too slow"
    assert slow < quick / 1.8, "a struggling light is not slowed down"

    light, sent = mrc.demo_lights(1)[0], []
    light.kind = "dim"              # its command never changes

    async def show(*command): sent.append(command)
    light.show = show
    cycle = mrc.Cycle([light])
    await cycle.start()
    await asyncio.sleep(1)
    await cycle.stop()
    assert len(sent) == 1, "unchanged commands are repeated"
    print(f"OK pace ({quick / 4:.1f} per second, {slow / 4:.1f} when struggling)")


async def check_turn_off():
    """Turn off reaches the lights in the cycle, with a second try, and not the others."""
    lights, off = mrc.demo_lights(3), []
    for light in lights:
        async def turn_off(light=light):
            off.append(light.id)
            if light.id == "demo1" and off.count("demo1") == 1:
                raise OSError("busy")
            if light.id == "demo3":
                raise OSError("gone")
        light.turn_off = turn_off
    cycle = mrc.Cycle(lights)
    await cycle.choose({"id": "demo2", "on": False})
    await cycle.start()
    await asyncio.sleep(0.3)
    await cycle.turn_off()
    errors = {l["id"]: l["error"] for l in cycle.state()["lights"]}
    assert sorted(off) == ["demo1", "demo1", "demo3", "demo3"] and not cycle.running and not cycle.tasks
    assert errors["demo1"] is None and "turn it off" in errors["demo3"]
    print("OK turn off")


async def check_window_closed():
    """Closing the window turns off the lights, on the real program and with Windows' own signal."""
    program = (
        "import sys; sys.path.insert(0, sys.argv.pop(1)); import meross_rgb_cycle as m\n"
        "async def off(self): print('OFF', self.id, flush=True)\n"
        "m.DemoLight.turn_off = off; m.start_program()\n")
    if sys.platform != "win32":
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "program.py"
            file.write_text(program)
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-u", str(file), str(Path(mrc.__file__).parent), "--demo", "2", "--no-browser",
                stdout=asyncio.subprocess.PIPE, env={**os.environ, "MEROSS_SUPERVISED": "1"})
            while b"To quit" not in await asyncio.wait_for(process.stdout.readline(), 10):
                pass
            process.send_signal(signal.SIGHUP)
            output, _ = await asyncio.wait_for(process.communicate(), 10)
            assert output.decode().split() == ["OFF", "demo1", "OFF", "demo2"], output
            assert process.returncode == 0

    # The Windows handler, with a stand-in for Windows itself
    handlers, off = [], []
    kernel = SimpleNamespace(SetConsoleCtrlHandler=lambda h, add: handlers.append(h) if add else handlers.remove(h))
    fake = SimpleNamespace(WINFUNCTYPE=lambda *_: (lambda f: f), c_int=None, c_uint=None,
                           windll=SimpleNamespace(kernel32=kernel))
    lights = mrc.demo_lights(3)
    for light in lights:
        async def turn_off(light=light):
            if light.id == "demo2":
                await asyncio.sleep(60)         # one that never answers must not block the others
            off.append(light.id)
        light.turn_off = turn_off
    cycle = mrc.Cycle(lights)
    await cycle.start()
    real, mrc.ctypes, mrc.sys, mrc.CLOSE_TIME = mrc.ctypes, fake, SimpleNamespace(platform="win32"), 1
    try:
        forget = mrc.when_window_closes(cycle)
        assert await asyncio.to_thread(handlers[0], 0) == 0, "Ctrl+C must follow its own path"
        assert await asyncio.wait_for(asyncio.to_thread(handlers[0], 2), 3) == 1
    finally:
        mrc.ctypes, mrc.sys, mrc.CLOSE_TIME = real, sys, 4
    assert sorted(off) == ["demo1", "demo3"] and not cycle.tasks
    await cycle.close()
    assert len(off) == 2, "closing twice turned the lights off twice"
    forget()
    assert not handlers
    print("OK window closed")


def check_certificates():
    """On a Mac whose Python has no certificates, the program must still verify secure sites."""
    missing = {**os.environ, "SSL_CERT_FILE": "/missing", "SSL_CERT_DIR": "/missing"}
    program = (
        "import sys; sys.path.insert(0, sys.argv[1]); import meross_rgb_cycle as m, os, subprocess\n"
        "count = 'import ssl; from aiohttp import connector as c; from meross_iot.manager import MerossManager as M;'\n"
        "count += 'print(len(c._SSL_CONTEXT_VERIFIED.get_ca_certs()), len(ssl.create_default_context().get_ca_certs()))'\n"
        "for system in 'linux', 'darwin':\n"
        "    sys.platform, environment = system, dict(os.environ)\n"
        "    m.trust_websites(environment)\n"
        "    print(subprocess.check_output([sys.executable, '-c', count], env=environment, text=True))\n")
    if sys.platform != "win32":         # Windows keeps its own list
        output = subprocess.check_output(
            [sys.executable, "-c", program, str(Path(mrc.__file__).parent)], env=missing, text=True)
        before, after = output.split()[:2], output.split()[2:]
        assert before == ["0", "0"], "the test doesn't reproduce the problem"
        assert all(int(n) > 50 for n in after), output
    print("OK certificates")


async def check_autostart():
    """The option starts the cycle at opening, is remembered, and never makes two copies compete."""
    program = (
        "import sys; sys.path.insert(0, sys.argv.pop(1)); import meross_rgb_cycle as m\n"
        "class Cycle(m.Cycle):\n"
        "    def __init__(self, lights): super().__init__(lights, None, m.SETTINGS)\n"
        "m.Cycle = Cycle; m.start_program()\n")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        file = Path(folder) / "program.py"
        file.write_text(program)
        running = []

        async def launch():
            process = subprocess.Popen(     # not asyncio's: the program's event loop on Windows can't
                [sys.executable, "-u", str(file), str(Path(mrc.__file__).parent), "--demo", "2", "--no-browser"],
                stdout=subprocess.PIPE,
                env={**os.environ, "MEROSS_SUPERVISED": "1", "HOME": folder, "USERPROFILE": folder})
            running.append(process)
            while not (line := await asyncio.wait_for(asyncio.to_thread(process.stdout.readline), 15)).startswith(b"Panel:"):
                assert line, "the program ended"
            await asyncio.sleep(1)
            return line.split()[1].decode()

        async with ClientSession() as s:
            async def state(url, path="/state", data=None):
                async with s.request("POST" if data is not None else "GET", url + path, json=data) as reply:
                    return await reply.json()

            async def quit_all():
                for process in running:
                    process.terminate()
                    await asyncio.to_thread(process.wait)
                    process.stdout.close()
                running.clear()
            try:
                url = await launch()
                assert not (await state(url))["running"], "off by default"
                now = await state(url, "/settings", {"autostart": True})
                assert now["autostart"] and not now["running"], "turning it on must not start the cycle now"
                await quit_all()
                url = await launch()
                assert (await state(url))["running"], "didn't start by itself"
                second = await launch()
                assert second != url and not (await state(second))["running"], "two copies are competing"
                await state(url, "/settings", {"autostart": False})
                await quit_all()
                assert not (await state(await launch()))["running"]
            finally:
                await quit_all()
    print("OK starting the cycle at opening")


async def check_controls():
    """On Windows only the icon opens, and the page is the fallback; elsewhere the page opens."""
    opened, codes = [], {"works": None, "fails": 1}
    real = mrc.webbrowser, mrc.sys, mrc.subprocess, mrc.asyncio, mrc.TRAY_LOG

    async def no_wait(_): pass
    with tempfile.TemporaryDirectory() as folder:
        mrc.webbrowser = SimpleNamespace(open=opened.append)
        mrc.asyncio = SimpleNamespace(sleep=no_wait)
        mrc.TRAY_LOG = Path(folder) / "log"
        try:
            for platform, tray, browser, expected in (
                    ("win32", "works", True, 0), ("win32", "fails", True, 1), ("win32", "fails", False, 0),
                    ("darwin", "works", True, 1), ("darwin", "works", False, 0)):
                opened.clear()
                mrc.sys = SimpleNamespace(platform=platform, executable="p", _base_executable="p")
                mrc.subprocess = SimpleNamespace(
                    DEVNULL=0, CREATE_NO_WINDOW=0,
                    Popen=lambda *_, **__: SimpleNamespace(poll=lambda: codes[tray]))
                await mrc.open_controls("url", browser)
                assert len(opened) == expected, (platform, tray, browser)
        finally:
            mrc.webbrowser, mrc.sys, mrc.subprocess, mrc.asyncio, mrc.TRAY_LOG = real
    print("OK opening the controls")


async def check_following():
    """A light that confirms commands but stays on its color is noticed."""
    dev = SimpleNamespace(uuid="x", name="x", abilities={mrc.LIGHT: {"capacity": 7}})
    light = mrc.Light(dev, None, None)

    def says(rgb, on=1):
        async def send(*_):
            return {"all": {"digest": {"togglex": [{"onoff": on}], "light": {"rgb": rgb}}}}
        light._send = send
    sent = [(255, 0, 0), (255, 10, 0)]
    says(0xFF0800)
    assert await light.check(sent) is None
    says(0x0000FF)
    assert "Not following" in await light.check(sent)
    says(0xFF0800, on=0)
    assert "off" in await light.check(sent)

    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "settings.json"
        file.write_text('{"fade": true, "offset": 60}')       # from an older version
        settings = mrc.Cycle(settings_file=file).settings
        assert settings["offset"] == 60 and "fade" not in settings, "old settings not handled"
    print("OK lights that don't follow")


async def check_search():
    """The search sorts out lights, offline lights, unreachable lights and other devices."""
    import meross_iot.manager as mm
    from meross_iot.model.enums import OnlineStatus

    def info(name, kind, capacity=None, online=OnlineStatus.ONLINE):
        return SimpleNamespace(dev_name=name, device_type=kind, online_status=online, capacity=capacity)

    class FakeManager:
        closed = 0

        def __init__(self, **_): pass
        async def async_init(self): pass
        def close(self): FakeManager.closed += 1

        async def async_device_discovery(self, cached_http_device_list, update_subdevice_status):
            i = cached_http_device_list[0]
            if i.dev_name == "Broken":
                raise RuntimeError("no answer")

            async def update(): pass
            return [SimpleNamespace(
                uuid=i.dev_name, name=i.dev_name, type=i.device_type, firmware_version="1",
                lan_ip="10.0.0.2", async_update=update,
                abilities={} if i.capacity is None else {mrc.LIGHT: {"capacity": i.capacity}})]

    async def devices():
        return [info("Strip", "msl320", 5), info("White", "msl100", 6), info("Plug", "mss310"),
                info("Desk", "msl120", online=OnlineStatus.OFFLINE), info("Broken", "msl120")]

    real, mm.MerossManager = mm.MerossManager, FakeManager
    try:
        lights, notes = await mrc.find_lights(SimpleNamespace(async_list_devices=devices), None)
    finally:
        mm.MerossManager = real
    assert [(l.name, l.kind) for l in lights] == [("Strip", "color"), ("White", "white")]
    assert notes == ["Desk: offline", "Broken: not reachable"] and FakeManager.closed == 1
    print("OK search")


async def main():
    check_settings()
    check_certificates()
    await check_adapting()
    await check_pace()
    await check_turn_off()
    await check_window_closed()
    await check_autostart()
    await check_controls()
    await check_following()
    await check_search()
    await check(False)
    await check(True)

if __name__ == "__main__":
    mrc.run(main())
