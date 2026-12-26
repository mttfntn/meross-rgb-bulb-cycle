"""Checks the remote control with fake devices: no account, no cloud."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import meross_remote as mr
from aiohttp import ClientSession, web
from meross_iot.controller.device import BaseDevice
from meross_iot.device_factory import _build_cached_type
from meross_iot.model.enums import OnlineStatus


def real_device(name, abilities, replies, sent):
    """A device of the real library, with only the network replaced."""
    dev = _build_cached_type(name, abilities, BaseDevice)(device_uuid=name, manager=None)
    dev._name, dev._online = name, OnlineStatus.ONLINE

    async def execute(method, namespace, payload, timeout=None, **_):
        sent.append((method, namespace.value, payload))
        return replies.get(namespace.value, {})
    dev._execute_command = execute
    return dev


async def check_library():
    sent = []
    every = {"all": {"digest": {"togglex": [{"channel": 0, "onoff": 1}], "light":
             {"channel": 0, "capacity": 5, "rgb": 0xFF0000, "luminance": 50, "temperature": 1}}}}
    light = real_device("Lamp", {mr.base.LIGHT: {"capacity": 7}, "Appliance.Control.ToggleX": {},
                                 "Appliance.System.All": {}}, {"Appliance.System.All": every}, sent)
    shutter = real_device("Shutter", {"Appliance.RollerShutter.State": {}, mr.SHUTTER: {},
                                      "Appliance.System.All": {}}, {
        "Appliance.System.All": {"all": {"digest": {}}},
        "Appliance.RollerShutter.Config": {"config": [{"channel": 0}]},
        mr.SHUTTER: {"position": [{"channel": 0, "position": 100}]}}, sent)
    remote = mr.Remote([mr.wrap(light), mr.wrap(shutter)])
    await remote.refresh()
    assert remote.message == "", remote.message
    first, second = remote.state()["devices"]
    assert (first["type"], first["position"]) == ("shutter", 100)
    assert (second["on"], tuple(second["rgb"]), second["brightness"]) == (True, (255, 0, 0), 50)

    sent.clear()
    for item, action, value in ((second, "color", "#00ff80"), (second, "off", None),
                                (first, "close", None), (first, "stop", None)):
        await remote.command({"id": item["id"], "action": action, "value": value})
        assert remote.message == "", remote.message
    assert sent[0][2]["light"]["rgb"] == 0x00FF80 and sent[0][2]["light"]["luminance"] == 50
    assert sent[1][2] == {"togglex": {"onoff": 0, "channel": 0}}
    assert [s[2]["position"]["position"] for s in sent[2:]] == [0, -1]
    print("OK lights and shutter commands")


async def check_limits():
    remote = mr.demo_remote()
    ids = {d["name"]: d["id"] for d in remote.state()["devices"]}
    for _ in range(mr.MAX_COMMANDS):
        await remote.command({"id": ids["Light 1"], "action": "on"})
    await remote.command({"id": ids["Light 1"], "action": "off"})
    assert "Too many" in remote.message and remote.devices[ids["Light 1"]].dev.on
    remote.devices[ids["Shutter"]].dev.moving = "CLOSING"
    await remote.command({"id": ids["Shutter"], "action": "stop"})
    assert remote.message == "" and remote.devices[ids["Shutter"]].dev.moving == "IDLE", "stop was blocked"
    print("OK limits, and stop always works")


async def check_panel():
    runner = web.AppRunner(mr.create_app(mr.demo_remote()), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    url = f"http://127.0.0.1:{runner.addresses[0][1]}"
    async with ClientSession() as s:
        async def status(path, **options):
            async with s.post(url + path, **options) as r:
                return r.status
        assert await status("/refresh", json={}) == 200
        assert await status("/command", json={"id": "?", "action": "open"}) == 400
        assert await status("/command", data="{}") == 415
        assert await status("/refresh", json={}, headers={"Host": "evil.example"}) == 403
    await runner.cleanup()
    print("OK panel protections")


async def main():
    await check_library()
    await check_limits()
    await check_panel()

if __name__ == "__main__":
    mr.base.run(main())
