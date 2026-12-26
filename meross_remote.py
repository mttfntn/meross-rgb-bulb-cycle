"""
Remote control for Meross lights and roller shutters, from any internet connection.

Started with: python meross_rgb_cycle.py --remote   (add --demo to try it with fake devices)

Unlike the color cycle, which only uses the home network, this goes through the Meross
cloud. Meross limits accounts that send too many messages, so:
  - device states are read once, then the cloud itself reports every change (no polling)
  - commands are sent only when you press something, within MAX_COMMANDS per WINDOW

The panel is reachable only from the computer it runs on: it can move a shutter, so it
must not be open to everyone on the Wi-Fi.
"""
import asyncio
import hashlib
import sys
import time
import webbrowser
from collections import deque
from types import SimpleNamespace

from aiohttp import web

import meross_rgb_cycle as base

MAX_COMMANDS, WINDOW = 30, 300      # on average one every 10 seconds, with room for bursts
TIMEOUT = 12                        # seconds to wait for a device to answer
SHUTTER = "Appliance.RollerShutter.Position"


class TooManyCommands(Exception):
    pass


class Budget:
    """Keeps the number of cloud messages low."""

    def __init__(self):
        self.sent = deque()

    def spend(self, count=1, always=False):
        now = time.monotonic()
        while self.sent and now - self.sent[0] > WINDOW:
            self.sent.popleft()
        if not always and len(self.sent) + count > MAX_COMMANDS:
            wait = round(WINDOW - (now - self.sent[0]))
            raise TooManyCommands(f"Too many commands in a row. Try again in {max(1, wait)} s.")
        self.sent.extend([now] * count)


# ---------------------------------------------------------------- devices

class RemoteLight:
    refresh_cost = 1

    def __init__(self, dev):
        self.dev = dev
        self.kind = base.kind_of(dev.abilities[base.LIGHT].get("capacity", 0))

    def state(self):
        rgb = self.dev.get_rgb_color() if self.kind == "color" else None
        return {"type": "light", "on": bool(self.dev.get_light_is_on()), "kind": self.kind,
                "rgb": rgb, "brightness": self.dev.get_luminance()}

    def command(self, action, value):
        dev = self.dev
        if action == "on":
            return dev.async_turn_on()
        if action == "off":
            return dev.async_turn_off()
        if action == "brightness":
            return dev.async_set_light_color(luminance=max(1, min(100, int(value))))
        if action == "color" and self.kind == "color":
            number = int(str(value).lstrip("#"), 16)
            rgb = (number >> 16 & 255, number >> 8 & 255, number & 255)
            return dev.async_set_light_color(rgb=rgb, luminance=dev.get_luminance() or 100)
        raise ValueError(action)


class RemoteShutter:
    refresh_cost = 3

    def __init__(self, dev):
        self.dev = dev

    def state(self):
        position = self.dev.get_position()
        return {"type": "shutter", "moving": self.dev.get_status().name.lower(),
                "position": position if position is not None and 0 <= position <= 100 else None}

    def command(self, action, value):
        commands = {"open": self.dev.async_open, "close": self.dev.async_close,
                    "stop": self.dev.async_stop}
        if action not in commands:
            raise ValueError(action)
        return commands[action]()


def wrap(dev):
    if SHUTTER in dev.abilities:
        return RemoteShutter(dev)
    if base.LIGHT in dev.abilities:
        return RemoteLight(dev)
    return None


class Remote:
    def __init__(self, devices, notes=(), demo=False):
        self.devices = {hashlib.sha1(d.dev.uuid.encode()).hexdigest()[:12]: d for d in devices}
        self.notes, self.demo = list(notes), demo
        self.budget = Budget()
        self.message = ""

    def state(self):
        items = []
        for key, device in self.devices.items():
            online = device.dev.online_status.name == "ONLINE"
            items.append({"id": key, "name": device.dev.name, "online": online, **device.state()})
        items.sort(key=lambda i: (i["type"] != "shutter", i["name"].lower()))
        return {"devices": items, "notes": self.notes, "message": self.message, "demo": self.demo}

    async def _try(self, name, coroutine):
        try:
            await asyncio.wait_for(coroutine, TIMEOUT)
        except Exception as e:
            print(f"{name}: {type(e).__name__} {e}")
            self.message = f"{name} didn't confirm. Check its state before trying again."

    async def command(self, data):
        self.message = ""
        device = self.devices.get(data.get("id"))
        if device is None:
            raise ValueError("unknown device")
        action = data.get("action")
        coroutine = device.command(action, data.get("value"))
        try:
            self.budget.spend(always=action == "stop")      # stopping a shutter always goes through
        except TooManyCommands as e:
            coroutine.close()
            self.message = str(e)
            return
        await self._try(device.dev.name, coroutine)

    async def refresh(self):
        self.message = ""
        devices = list(self.devices.values())
        try:
            self.budget.spend(sum(d.refresh_cost for d in devices))
        except TooManyCommands as e:
            self.message = str(e)
            return
        await asyncio.gather(*(self._try(d.dev.name, d.dev.async_update()) for d in devices))


# ---------------------------------------------------------------- demo devices

class DemoDevice:
    def __init__(self, name, abilities):
        self.uuid = self.name = name
        self.abilities = abilities
        self.online_status = SimpleNamespace(name="ONLINE")
        self.on, self.rgb, self.luminance = True, (255, 140, 40), 60
        self.position, self.moving = 100, "IDLE"
        self.task = None

    async def async_update(self): await asyncio.sleep(0.3)

    # light
    def get_light_is_on(self): return self.on
    def get_rgb_color(self): return self.rgb
    def get_luminance(self): return self.luminance
    async def async_turn_on(self): self.on = True
    async def async_turn_off(self): self.on = False

    async def async_set_light_color(self, rgb=None, luminance=None):
        self.rgb, self.luminance = rgb or self.rgb, luminance or self.luminance

    # shutter
    def get_position(self): return self.position
    def get_status(self): return SimpleNamespace(name=self.moving)
    async def async_open(self): self._move("OPENING", 100)
    async def async_close(self): self._move("CLOSING", 0)

    async def async_stop(self):
        if self.task:
            self.task.cancel()
        self.moving = "IDLE"

    def _move(self, moving, target):
        async def travel():
            while self.position != target:
                self.position += 5 if target > self.position else -5
                await asyncio.sleep(0.2)
            self.moving = "IDLE"
        if self.task:
            self.task.cancel()
        self.moving = moving
        self.task = asyncio.create_task(travel())


def demo_remote():
    light = {base.LIGHT: {"capacity": 7}}
    devices = [DemoDevice("Shutter", {SHUTTER: {}}), DemoDevice("Light 1", light), DemoDevice("Light 2", light)]
    return Remote([wrap(d) for d in devices], demo=True)


# ---------------------------------------------------------------- panel

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Meross RGB Bulb Cycle: remote</title>
<style>
:root{color-scheme:dark}*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0e0e0f;color:#ededed;font:15px/1.4 system-ui,sans-serif}
main{width:100%;max-width:360px;padding:40px 20px}
.d{padding:20px 0;border-bottom:1px solid #26262a}.d.off{opacity:.5}
.h{display:flex;align-items:center;gap:12px}.h div{flex:1;min-width:0;overflow-wrap:anywhere}
.s,#demo,#notes{color:#a0a0a3;font-size:13px}
button{padding:10px 18px;border:1px solid #48484b;border-radius:99px;background:none;color:inherit;font:inherit;cursor:pointer}
button:hover:enabled{border-color:#ededed}button:disabled{opacity:.45;cursor:default}
button[aria-pressed=true]{background:#ededed;border-color:#ededed;color:#0e0e0f}
.m{display:flex;gap:8px;margin-top:14px}.m button{flex:1}
.l{display:flex;align-items:center;gap:14px;margin-top:14px}
input[type=color]{width:44px;height:44px;padding:0;border:0;background:none;cursor:pointer}
input[type=color]::-webkit-color-swatch-wrapper{padding:0}input[type=color]::-webkit-color-swatch{border:0;border-radius:50%}
input[type=color]::-moz-color-swatch{border:0;border-radius:50%}
input[type=range]{flex:1;height:28px;accent-color:#ededed}
#refresh{display:block;margin:24px auto 0}#demo,#notes,#msg{text-align:center;margin:16px 0 0;white-space:pre-line}#demo{margin:0}
#msg{color:#ff9d8a;min-height:1.4em}[hidden]{display:none!important}
:focus-visible{outline:2px solid #8ab4ff;outline-offset:3px}
</style><main><p id="demo" hidden>Demo</p><div id="list"></div><button id="refresh">Refresh</button>
<p id="msg" role="status"></p><p id="notes"></p></main><script>
const $=i=>document.getElementById(i),rows=new Map();let busy=0,lost=0;
const hex=c=>"#"+c.map(v=>v.toString(16).padStart(2,"0")).join("");
async function api(p,d){if(d)busy++;try{const r=await fetch(p,d?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(d)}:{});
 if(!r.ok)throw 0;const s=await r.json();if(d)busy--;if(d||!busy)show(s);lost=0}catch{if(d)busy--;if(++lost==3)window.close();$("msg").textContent="The program on your computer is closed or isn't responding. You can close this page."}}
function el(tag,text,props){return Object.assign(document.createElement(tag),{textContent:text||""},props)}
function make(x){const send=(action,value)=>api("/command",{id:x.id,action,value}),r={box:el("div","",{className:"d"}),name:el("div"),state:el("span","",{className:"s"})};
 const head=el("div","",{className:"h"}),info=el("div");r.name.textContent=x.name;info.append(r.name,r.state);head.append(info);r.box.append(head);
 if(x.type=="shutter"){const m=el("div","",{className:"m"});
  const ask=(a,t)=>()=>confirm(t+" "+x.name+"? Make sure nothing is in the way.")&&send(a);
  r.buttons=[el("button","Open",{onclick:ask("open","Open")}),el("button","Stop",{onclick:()=>send("stop")}),el("button","Close",{onclick:ask("close","Close")})];
  m.append(...r.buttons);r.box.append(m)}
 else{r.power=el("button","",{onclick:()=>send(r.on?"off":"on")});head.append(r.power);r.row=el("div","",{className:"l"});
  if(x.kind=="color"){r.color=el("input","",{type:"color",onchange:()=>send("color",r.color.value)});r.color.setAttribute("aria-label",x.name+" color");r.row.append(r.color)}
  r.level=el("input","",{type:"range",min:1,max:100,onchange:()=>send("brightness",+r.level.value)});r.level.setAttribute("aria-label",x.name+" brightness");
  r.row.append(r.level);r.box.append(r.row)}
 $("list").append(r.box);return r}
function show(s){$("demo").hidden=!s.demo;$("msg").textContent=s.message;
 $("notes").textContent=s.devices.length?s.notes.join("\\n"):["No lights or shutters found. Check the Meross app, then restart this program.",...s.notes].join("\\n");
 $("refresh").hidden=!s.devices.length;
 for(const x of s.devices){let r=rows.get(x.id);if(!r)rows.set(x.id,r=make(x));r.box.classList.toggle("off",!x.online);
  r.box.querySelectorAll("button,input").forEach(e=>e.disabled=!x.online);
  if(x.type=="shutter")r.state.textContent=!x.online?"Offline":x.moving=="opening"?"Opening…":x.moving=="closing"?"Closing…":x.position==null?"Position unknown":x.position==0?"Closed":x.position==100?"Open":x.position+"% open";
  else{r.on=x.on;r.state.textContent=!x.online?"Offline":x.on?"On, "+(x.brightness??"?")+"%":"Off";r.power.textContent=x.on?"On":"Off";r.power.setAttribute("aria-pressed",x.on);
   r.power.setAttribute("aria-label",x.name+" power");r.row.hidden=!x.on;const a=document.activeElement;
   if(r.color&&x.rgb&&a!==r.color)r.color.value=hex(x.rgb);if(x.brightness!=null&&!r.level.matches(":active"))r.level.value=x.brightness}}}
$("refresh").onclick=async()=>{$("refresh").disabled=true;await api("/refresh",{});$("refresh").disabled=false};
api("/state");setInterval(()=>api("/state"),1000);
</script></html>"""


@web.middleware
async def local_only(req, handler):
    """Refuse requests that reach this computer under another site's name."""
    if req.host.rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
        raise web.HTTPForbidden()
    return await handler(req)


def create_app(remote):
    async def page(_):
        return web.Response(text=PAGE, content_type="text/html")

    async def state(_):
        return web.json_response(remote.state())

    def post(action):
        async def handle(req):
            # JSON only: stops other sites open in the browser from sending commands
            if req.content_type != "application/json":
                raise web.HTTPUnsupportedMediaType()
            try:
                data = await req.json()
                if not isinstance(data, dict):
                    raise ValueError
                await action(data)
            except (ValueError, TypeError):
                raise web.HTTPBadRequest()
            return web.json_response(remote.state())
        return handle

    app = web.Application(middlewares=[local_only])
    app.add_routes([web.get("/", page), web.get("/state", state),
                    web.post("/command", post(remote.command)),
                    web.post("/refresh", post(lambda _: remote.refresh()))])
    return app


# ---------------------------------------------------------------- startup

async def connect(client):
    """Open the cloud connection and read the devices. Returns (manager, remote)."""
    from meross_iot.manager import MerossManager
    manager = MerossManager(http_client=client, auto_discovery_on_connection=False)
    try:
        await manager.async_init()
        devices, notes = [], []
        async with asyncio.timeout(base.SCAN_TIMEOUT):
            for info in await client.async_list_devices():
                if not info.device_type.lower().startswith(("msl", "mrs")):
                    continue
                try:
                    found = await manager.async_device_discovery(
                        cached_http_device_list=[info], update_subdevice_status=False)
                    device = wrap(found[0]) if found and found[0] else None
                    if device:
                        await device.dev.async_update()
                except Exception:
                    device = None
                if device:
                    print(f"  - {device.dev.name}: model {device.dev.type}")
                    devices.append(device)
                else:
                    notes.append(f"{info.dev_name}: offline or not reachable")
        return manager, Remote(devices, notes)
    except BaseException:
        manager.close()
        raise


async def main(args):
    manager = runner = None
    if args.demo:
        remote = demo_remote()
    else:
        from meross_iot.model.http.exception import (
            BadLoginException, TokenExpiredException, UnauthorizedException)
        try:
            client = await base.log_in()
            print("Connecting to your devices...")
            try:
                manager, remote = await connect(client)
            except (TokenExpiredException, UnauthorizedException):
                print("Your saved login has expired.")
                manager, remote = await connect(await base.log_in(fresh=True))
        except BadLoginException:
            sys.exit("Wrong email, password or code. Try again.")
        except TimeoutError:
            sys.exit("The Meross cloud took too long to answer. Try again in a few minutes.")
    try:
        runner = web.AppRunner(create_app(remote), access_log=None)
        await runner.setup()
        url = f"http://127.0.0.1:{await base.open_panel(runner, '127.0.0.1')}"
        print(f"\nRemote panel: {url}\nTo quit: Ctrl+C")
        if not args.no_browser:
            webbrowser.open(url)
        while True:
            await asyncio.sleep(1)
    finally:
        if runner:
            await runner.cleanup()
        if manager:
            manager.close()
