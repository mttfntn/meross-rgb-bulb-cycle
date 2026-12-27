#!/usr/bin/env python3
"""
Meross RGB Bulb Cycle: smooth, automatic color cycles for Meross smart lights.

It adapts to the lights on your account, whatever their number and kind.

Install:      pip install -r requirements.txt
Run:          python meross_rgb_cycle.py
Demo:         python meross_rgb_cycle.py --demo 6   (6 simulated lights, no account)
From a phone: python meross_rgb_cycle.py --phone    (panel reachable on the home network)
Away:         python meross_rgb_cycle.py --remote   (lights and shutters, see meross_remote.py)
Log out:      python meross_rgb_cycle.py --logout

The Meross cloud is only used at startup, to log in and find the lights. Cycle commands
travel ONLY over the local network: Meross limits or suspends accounts that send too
many cloud messages, so the cycle deliberately has no cloud fallback.
"""
import argparse
import asyncio
import colorsys
import ctypes
import getpass
import hashlib
import json
import logging
import math
import os
import re
import signal
import socket
import ssl
import subprocess
import sys
import time
import webbrowser
from collections import deque
from pathlib import Path

from aiohttp import ClientError, ClientSession, ClientTimeout, web

NAME, VERSION = "Meross RGB Bulb Cycle", "1.0.0"     # the version is also in pyproject.toml
CREDENTIALS = Path.home() / ".meross_rgb_cycle.json"
SETTINGS = Path.home() / ".meross_rgb_cycle_settings.json"
PORT = 8765             # if busy, the first free one of the next 19 is used
SLOWEST = 0.8           # seconds between commands to a light that doesn't keep up
RESTART = 100           # exit code that asks to be started again (plus the port in use, minus PORT)
TRAY_LOG = Path.home() / ".meross_rgb_cycle_tray.log"
CLOSE_TIME = 4          # Windows ends a program about 5 seconds after its window is closed
CHECK = 10              # seconds between checks that a light is really changing color
REPEAT = 10             # resend an unchanged color after this many seconds
ERROR_PAUSE = 5         # seconds to wait after repeated errors
SCAN_TIMEOUT = 60       # seconds before giving up on a search


# ---------------------------------------------------------------- lights
#
# The program adapts to whatever Meross lights the account has. Each light gets the best
# cycle its hardware can do:
#   color  goes around the color wheel
#   white  drifts between warm and cool white
#   dim    can only follow the brightness

LIGHT = "Appliance.Control.Light"
RGB, TEMPERATURE, BRIGHTNESS = 1, 2, 4      # "capacity" flags used by Meross


def kind_of(capacity):
    if capacity & RGB:
        return "color"
    if capacity & TEMPERATURE:
        return "white"
    return "dim" if capacity & BRIGHTNESS else None


class Light:
    """A real Meross light, controlled over HTTP on the local network."""

    def __init__(self, dev, manager, session):
        self.session = session
        self.id = hashlib.sha1(dev.uuid.encode()).hexdigest()[:12]
        self.error = self.initial = self.shown = None
        self.attach(dev, manager)

    def attach(self, dev, manager):
        """Use fresh details from a new scan (name, address...)."""
        self.dev, self.manager, self.name = dev, manager, dev.name
        self.capacity = dev.abilities[LIGHT].get("capacity", 0)
        self.kind = kind_of(self.capacity)

    async def _send(self, method, namespace, payload):
        """Send one signed (and, for lights that need it, encrypted) message straight to the light."""
        dev = self.dev
        body, _ = self.manager._build_mqtt_message(method, namespace, payload, dev.uuid)
        encrypted = dev.support_encryption()
        if encrypted:
            if not dev.is_encryption_key_set():
                dev.set_encryption_key(uuid=dev.uuid, mrskey=self.manager._cloud_creds.key,
                                       mac=dev.mac_address)
            body = dev.encrypt(body)
        async with self.session.post(f"http://{dev.lan_ip}/config", data=body,
                                     headers={"Content-Type": "application/json"}) as r:
            r.raise_for_status()
            text = await r.text("utf8")
        if encrypted:
            text = dev.decrypt(text.encode()).decode("utf8").rstrip("\0")
        reply = json.loads(text)
        if reply.get("header", {}).get("method") == "ERROR":
            raise RuntimeError(f"command rejected: {reply.get('payload')}")
        return reply.get("payload", {})

    async def _switch(self, on):
        abilities = self.dev.abilities
        if "Appliance.Control.ToggleX" in abilities:
            await self._send("SET", "Appliance.Control.ToggleX",
                             {"togglex": {"onoff": on, "channel": 0}})
        elif "Appliance.Control.Toggle" in abilities:
            await self._send("SET", "Appliance.Control.Toggle",
                             {"toggle": {"onoff": on, "channel": 0}})

    async def prepare(self):
        """Remember the light's current state, then turn it on."""
        everything = (await self._send("GET", "Appliance.System.All", {})).get("all", {})
        digest = everything.get("digest", {})
        toggle = digest.get("togglex") or [everything.get("control", {}).get("toggle", {})]
        if isinstance(toggle, dict):
            toggle = [toggle]
        self.initial = (digest.get("light"), toggle[0].get("onoff", 1))
        await self._switch(1)

    async def show(self, rgb, warmth, brightness):
        """Set the color (or the white, from 0 = warm to 1 = cool) and the brightness."""
        light = {"channel": 0, "capacity": 0, "gradual": 0}
        if self.kind == "color":
            r, g, b = rgb
            light["rgb"] = (r << 16) | (g << 8) | b
            light["capacity"] |= RGB
        elif self.kind == "white":
            light["temperature"] = round(1 + 99 * warmth)
            light["capacity"] |= TEMPERATURE
        if self.capacity & BRIGHTNESS:
            light["luminance"] = brightness
            light["capacity"] |= BRIGHTNESS
        await self._send("SET", LIGHT, {"light": light})

    async def turn_off(self):
        self.initial = None         # stay off: there is nothing to go back to
        await self._switch(0)

    async def check(self, recent):
        """Ask the light what it is really doing. Returns what is wrong, or None.

        Lights can confirm commands and then ignore them, for example when they come too fast.
        recent: the last colors sent.
        """
        digest = (await self._send("GET", "Appliance.System.All", {})).get("all", {}).get("digest", {})
        actual = (digest.get("light") or {}).get("rgb")
        toggle = digest.get("togglex") or []
        if isinstance(toggle, dict):
            toggle = [toggle]
        if toggle and toggle[0].get("onoff") == 0:
            return "The light says it is off"
        if self.kind != "color" or actual is None or not recent:
            return None
        actual = (actual >> 16 & 255, actual >> 8 & 255, actual & 255)
        distance = min(max(abs(a - b) for a, b in zip(actual, sent)) for sent in recent)
        return None if distance <= 16 else f"Not following: sent {recent[-1]}, the light says {actual}"

    async def restore(self):
        """Go back to the state seen by prepare(), if any."""
        if not self.initial:
            return
        light, on = self.initial
        self.initial = None
        if light and "capacity" in light:
            await self._send("SET", LIGHT, {"light": light})
        if not on:
            await self._switch(0)


class DemoLight:
    """A simulated light, for trying the panel without an account."""

    def __init__(self, number, kind):
        self.id, self.name, self.kind = f"demo{number}", f"Light {number}", kind
        self.error = self.shown = None

    async def prepare(self): pass
    async def turn_off(self): pass
    async def check(self, recent): pass
    async def restore(self): pass

    async def show(self, rgb, warmth, brightness):
        await asyncio.sleep(0.03)


def demo_lights(count):
    """Color lights, plus one white-only light when there are at least three."""
    return [DemoLight(n, "white" if n == count >= 3 else "color") for n in range(1, count + 1)]


# ---------------------------------------------------------------- cycle

class Cycle:
    """Runs the cycle on every light found, except those the user left out."""

    LIMITS = {"duration": (10, 1800), "brightness": (1, 100),
              "saturation": (0, 100), "offset": (0, 180), "speed": (1, 8)}
    WARM, COOL = (255, 178, 102), (205, 220, 255)       # how the panel draws whites

    def __init__(self, lights=(), scan=None, settings_file=None):
        self.scan = scan                        # async function: returns (lights, notes)
        self.settings_file = settings_file      # None: settings are not remembered
        self.lights, self.notes = [], []
        self.running = self.scanning = self.restarting = self.closing = False
        self.started_at = time.time()           # tells the panel when a restart is complete
        self.settings = {"duration": 60, "brightness": 70, "saturation": 100,
                         "offset": 0, "speed": 2,
                         "autostart": False}    # start the cycle when the program opens
        self.left_out = set()
        self.phase, self.last = 0.0, time.monotonic()
        self.tasks = {}                         # light id -> task
        self.lock = asyncio.Lock()
        self.last_task = None                   # turning off the lights at the end
        self._load()
        self._set_lights(lights)

    # settings

    def _load(self):
        if not self.settings_file:
            return
        try:
            data = json.loads(self.settings_file.read_text())
            self._apply(data)
            self.left_out = {str(i) for i in data.get("left_out", [])}
        except (OSError, ValueError, TypeError, AttributeError):
            pass            # first run or damaged file: keep the defaults

    def _save(self):
        if self.settings_file:
            try:
                self.settings_file.write_text(
                    json.dumps({**self.settings, "left_out": sorted(self.left_out)}))
            except OSError:
                pass        # not being able to remember settings must not stop the cycle

    def update(self, data):
        self._advance()     # so that changing speed doesn't make the color jump
        self._apply(data)
        self._save()

    def _apply(self, data):
        for key, (low, high) in self.LIMITS.items():
            if key in data:
                self.settings[key] = max(low, min(high, int(data[key])))
        if "autostart" in data:
            self.settings["autostart"] = data["autostart"] is True

    # colors

    def _advance(self):
        now = time.monotonic()
        self.phase = (self.phase + (now - self.last) / self.settings["duration"]) % 1.0
        self.last = now
        return self.phase

    def _position(self, light):
        """Point of the cycle this light is at: each active light is one offset further on."""
        same_kind = [l for l in self.lights if l.kind == light.kind and l.id not in self.left_out]
        index = same_kind.index(light) if light in same_kind else 0
        return (self._advance() + index * self.settings["offset"] / 360) % 1.0

    def rgb(self, light):
        return tuple(round(c * 255) for c in colorsys.hsv_to_rgb(
            self._position(light), self.settings["saturation"] / 100, 1))

    def warmth(self, light):
        return (1 - math.cos(2 * math.pi * self._position(light))) / 2

    async def _drive(self, light):
        """Keep one light cycling until cancelled, at a pace the light can follow."""
        errors, ready = 0, False
        interval, previous, sent_at = 0.5, None, 0.0
        problem = None
        recent, checked_at = deque(maxlen=12), time.monotonic()
        while True:
            started = time.monotonic()
            floor = 1 / self.settings["speed"]
            try:
                if not ready:
                    await light.prepare()
                    ready = True
                rgb, warmth = self.rgb(light), self.warmth(light)
                command = (rgb if light.kind == "color" else round(99 * warmth) if light.kind == "white" else None,
                           self.settings["brightness"])
                if command != previous or started - sent_at > REPEAT:
                    await light.show(rgb, warmth, self.settings["brightness"])
                    previous, sent_at = command, started
                    interval = max(floor, interval * 0.85)
                    recent.append(rgb)
                if light.kind != "color":
                    amount = warmth if light.kind == "white" else 0
                    rgb = tuple(round(w + (c - w) * amount) for w, c in zip(self.WARM, self.COOL))
                light.shown, light.error, errors = rgb, problem, 0
                if started - checked_at > CHECK:
                    checked_at = started
                    before, problem = problem, await light.check(list(recent))
                    if problem and problem != before:
                        print(f"  {light.name}: {problem}")
            except Exception as e:
                errors += 1
                previous, interval = None, max(floor, min(SLOWEST, interval * 1.6))
                if errors >= 3:
                    light.error = f"Not responding ({e or type(e).__name__})"
                    await asyncio.sleep(ERROR_PAUSE)
            await asyncio.sleep(max(0.03, interval - (time.monotonic() - started)))

    # start, stop, choice of lights (call the _ methods only while holding the lock)

    def _launch(self):
        for light in self.lights:
            if light.id not in self.left_out and light.id not in self.tasks:
                self.tasks[light.id] = asyncio.create_task(self._drive(light))

    async def _cancel(self, lights):
        lights = [l for l in lights if l.id in self.tasks]
        tasks = [self.tasks.pop(l.id) for l in lights]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        return lights

    async def _finish(self, lights, action, problem):
        """Do a last action on lights that are no longer cycling, trying twice."""
        async def attempt(light):
            try:
                await action(light)
            except Exception:
                await asyncio.sleep(0.5)
                await action(light)
        results = await asyncio.gather(*(attempt(l) for l in lights), return_exceptions=True)
        for light, result in zip(lights, results):
            light.shown = None
            light.error = problem if isinstance(result, Exception) else None

    async def _halt(self, lights):
        await self._finish(await self._cancel(lights), lambda l: l.restore(),
                           "Couldn't restore its previous state")

    async def start(self):
        async with self.lock:
            if not self.running:
                self.running, self.last = True, time.monotonic()
                self._launch()

    async def stop(self):
        async with self.lock:
            self.running = False
            await self._halt(self.lights)

    async def turn_off(self):
        """Stop the cycle and turn off its lights. The ones left out are not touched."""
        async with self.lock:
            self.running = False
            await self._cancel(self.lights)
            await self._finish([l for l in self.lights if l.id not in self.left_out],
                               lambda l: l.turn_off(), "Couldn't turn it off")

    async def close(self):
        """Turn off the lights because the program is being closed.

        The window's handler and the main loop can both ask for it: the second waits for the first.
        """
        self.closing = True
        if self.last_task is None:
            self.last_task = asyncio.create_task(self._close())
        await asyncio.shield(self.last_task)

    async def _close(self):
        """Quickly, waiting for nothing else: there may be only a few seconds left."""
        self.running = False
        for task in self.tasks.values():
            task.cancel()
        self.tasks.clear()
        lights = [l for l in self.lights if l.id not in self.left_out]
        try:
            async with asyncio.timeout(CLOSE_TIME):
                await self._finish(lights, lambda l: l.turn_off(), "Couldn't turn it off")
        except TimeoutError:
            pass

    async def quit(self):
        self.closing = True         # same: the program closes, turning off the lights

    async def restart(self):
        self.restarting = True      # the main loop notices and closes the program

    async def choose(self, data):
        """Include a light in the cycle or leave it out."""
        async with self.lock:
            light = next((l for l in self.lights if l.id == data.get("id")), None)
            if light is None:
                return
            if data.get("on"):
                self.left_out.discard(light.id)
                if self.running:
                    self._launch()
            else:
                self.left_out.add(light.id)
                await self._halt([light])
            self._save()

    # looking for lights

    def _set_lights(self, found):
        """Take the result of a scan, keeping the lights already known (they may be running)."""
        known = {l.id: l for l in self.lights}
        for light in found:
            old = known.get(light.id)
            if old is None:
                known[light.id] = light
            elif hasattr(old, "attach"):
                old.attach(light.dev, light.manager)
        self.lights = sorted(known.values(), key=self._name_order)

    @staticmethod
    def _name_order(light):
        """Alphabetical, but with "Light 2" before "Light 10"."""
        parts = re.split(r"([0-9]+)", light.name.lower())
        return [(int(p), "") if i % 2 else (0, p) for i, p in enumerate(parts)], light.id

    async def rescan(self):
        """Look for lights again. New ones join the cycle at once; a failed search loses nothing."""
        if self.scanning or not self.scan:
            return
        self.scanning = True
        try:
            found, self.notes = await self.scan()
            async with self.lock:
                self._set_lights(found)
                if self.running:
                    self._launch()
        except Exception as e:
            self.notes = [f"Search failed ({e or type(e).__name__}). If it keeps happening, restart the program."]
        finally:
            self.scanning = False

    def state(self):
        return {"running": self.running, "scanning": self.scanning,
                "started_at": self.started_at, "notes": self.notes,
                **self.settings, "demo": any(isinstance(l, DemoLight) for l in self.lights),
                "lights": [{"id": l.id, "name": l.name, "kind": l.kind, "error": l.error,
                            "on": l.id not in self.left_out, "rgb": l.shown}
                           for l in self.lights]}


# ---------------------------------------------------------------- panel

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Meross RGB Bulb Cycle</title>
<style>
:root{color-scheme:dark}*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0e0e0f;color:#ededed;
font:15px/1.4 system-ui,sans-serif}
main{width:100%;max-width:360px;padding:40px 20px}
main{--s:110px}main.n1{--s:160px}main.n3{--s:84px}main.n5{--s:64px}main.n9{--s:48px}
#lights{display:flex;flex-wrap:wrap;align-items:flex-start;justify-content:center;gap:24px 16px}
.b{width:max(var(--s),72px);min-width:0;margin:0;padding:0;border:0;border-radius:12px;background:none;
color:#a0a0a3;text-align:center;overflow-wrap:anywhere}
.c{display:block;width:var(--s);height:var(--s);margin:0 auto 10px;border-radius:50%;background:#1d1d1f;transition:background .6s linear}
.b[aria-pressed=false] .c{background:none!important;border:1px dashed #48484b}
.b[aria-pressed=false] .n{text-decoration:line-through;color:#8a8a8d}
.b:hover .n{color:#ededed}.b small,.b .e{display:block}
#notes,#none{color:#a0a0a3;text-align:center;margin:0}#notes{margin-top:20px;font-size:13px;white-space:pre-line}
.e{color:#ff9d8a;font-size:13px}
.row{display:flex;justify-content:center;gap:10px;margin:36px 0 28px}
.p{min-width:112px;padding:11px 24px;border:1px solid #48484b;border-radius:99px;
background:none;color:inherit;font:inherit;cursor:pointer}.p:hover:enabled{border-color:#ededed}.p:disabled{opacity:.45;cursor:default}
.b{font:inherit;cursor:pointer}[hidden]{display:none!important}
label{display:block;margin-top:14px}label span{display:flex;justify-content:space-between;color:#a0a0a3}
output{color:#ededed;font-variant-numeric:tabular-nums}
input[type=range]{appearance:none;-webkit-appearance:none;width:100%;height:28px;margin:0;background:none;cursor:pointer}
input::-webkit-slider-runnable-track{height:2px;background:linear-gradient(90deg,#ededed var(--p,0%),#38383b var(--p,0%))}
input::-moz-range-track{height:2px;background:#38383b}input::-moz-range-progress{height:2px;background:#ededed}
input::-webkit-slider-thumb{-webkit-appearance:none;width:14px;height:14px;margin-top:-6px;border-radius:50%;background:#ededed}
input::-moz-range-thumb{width:14px;height:14px;border:0;border-radius:50%;background:#ededed}
label.k{display:flex;align-items:center;gap:10px;margin-top:22px;color:#a0a0a3;cursor:pointer}
.k input{width:16px;height:16px;margin:0;accent-color:#ededed;cursor:pointer}
#demo,#err{text-align:center;margin:0}#demo{color:#a0a0a3;margin-bottom:24px}#err{margin-top:16px}
.page{display:flex;justify-content:center;align-items:center;gap:56px;width:100%}
aside{flex:0 0 270px;padding:24px 0 24px 32px;border-left:1px solid #26262a;color:#a0a0a3;font-size:14px}
aside h2{margin:0 0 10px;color:#ededed;font-size:15px;font-weight:600}aside p{margin:0 0 14px}aside b{color:#ededed;font-weight:600}
aside table{width:100%;margin-bottom:14px;border-collapse:collapse;font-variant-numeric:tabular-nums}
aside th,aside td{padding:6px 0;border-bottom:1px solid #26262a;text-align:left;font-weight:400}
aside th:last-child,aside td:last-child{text-align:right}aside td{color:#ededed}
@media(max-width:760px){.page{flex-direction:column;gap:0}aside{flex:none;width:100%;max-width:360px;padding:24px 20px 40px;border-left:0;border-top:1px solid #26262a}}
:focus-visible{outline:2px solid #8ab4ff;outline-offset:4px;border-radius:4px}.p:focus-visible{border-radius:99px}
</style><div class="page"><main><p id="demo" hidden>Demo</p><div id="lights" role="group" aria-label="Lights in the cycle"></div><p id="none" hidden>No Meross lights found.<br>Check that they are online in the Meross app.</p>
<div class="row"><button class="p" id="go">Start</button><button class="p" id="off">Turn off</button></div><div id="controls">
<label><span>Cycle<output id="v-duration"></output></span><input type="range" id="duration" min="10" max="600" step="5"></label>
<label><span>Brightness<output id="v-brightness"></output></span><input type="range" id="brightness" min="1" max="100"></label>
<label id="l-offset"><span>Color offset<output id="v-offset"></output></span><input type="range" id="offset" min="0" max="180" step="5"></label>
<label id="l-saturation"><span>Saturation<output id="v-saturation"></output></span><input type="range" id="saturation" min="0" max="100"></label>
<label><span>Color updates<output id="v-speed"></output></span><input type="range" id="speed" min="1" max="8"></label>
<label class="k" id="l-autostart"><input type="checkbox" id="autostart">Start the cycle when the program opens</label>
</div>
<div class="row"><button class="p" id="scan" hidden>Scan for lights</button><button class="p" id="restart" title="Restart the program on the computer">Restart</button></div><p id="notes" role="status"></p>
<p class="e" id="err" role="status"></p></main>
<aside id="guide" aria-label="Guide"><h2>Smooth colors</h2>
<p>Each update moves the color by one step. The smaller the step, the smoother it looks.</p>
<p><b id="step"></b><br><span id="tip"></span></p>
<table><thead><tr><th>Cycle</th><th>Updates for 1° steps</th></tr></thead><tbody>
<tr><td>45 s</td><td>8/s</td></tr><tr><td>1 min</td><td>6/s</td></tr><tr><td>1 min 30 s</td><td>4/s</td></tr><tr><td>3 min</td><td>2/s</td></tr></tbody></table>
<p>Under 45 s some steps will show. Lowering the saturation softens them.</p>
<p>If a light freezes or says “Not following”, lower Color updates by one.</p></aside></div><script>
const $=i=>document.getElementById(i),K=["duration","brightness","saturation","offset","speed"];
const pct=v=>v+"%",U={duration:v=>v<60?v+" s":Math.floor(v/60)+" min"+(v%60?" "+v%60+" s":""),brightness:pct,saturation:pct,offset:v=>v+"°",speed:v=>v+"/s"};
let running=false,first=true;
function guide(){const c=+$("duration").value,u=+$("speed").value,step=360/(c*u),need=Math.ceil(360/c);
 $("step").textContent="Now: "+(step<10?step.toFixed(1):Math.round(step))+"° per step";
 $("tip").textContent=step<=1?"Small steps: this is a smooth setting.":need<=8?"For 1° steps, set Color updates to "+need+"/s or Cycle to "+U.duration(Math.ceil(72/u)*5)+"."
  :u<8?"For smaller steps, raise Color updates or use a longer cycle.":"For smaller steps, use a longer cycle."}
function label(k){const e=$(k);guide();$("v-"+k).textContent=U[k](+e.value);e.style.setProperty("--p",100*(e.value-e.min)/(e.max-e.min)+"%")}
const cells=new Map(),KIND={white:"White only",dim:"Brightness only"};
function cell(l){const b=document.createElement("button");b.className="b";b.type="button";
 b.innerHTML='<span class="c"></span><span class="n"></span><small></small><span class="e"></span>';
 b.onclick=()=>api("/light",{id:l.id,on:b.getAttribute("aria-pressed")=="false"});return b}
let boot=0,waiting=0;
function show(s){if(waiting){if(s.started_at!==boot)location.reload();return}
 boot=s.started_at;running=s.running;$("demo").hidden=!s.demo;$("err").textContent="";
 if(first){K.forEach(k=>{$(k).value=s[k];label(k)});first=false}
 const n=s.lights.length,on=s.lights.filter(l=>l.on),color=on.filter(l=>l.kind=="color").length,white=on.filter(l=>l.kind=="white").length;
 document.querySelector("main").className=n>8?"n9":n>4?"n5":n>2?"n3":n==1?"n1":"";
 s.lights.forEach((l,i)=>{let b=cells.get(l.id);if(!b)cells.set(l.id,b=cell(l));
  if($("lights").children[i]!==b)$("lights").insertBefore(b,$("lights").children[i]||null);
  b.setAttribute("aria-pressed",l.on);b.title=l.on?"Click to leave it out of the cycle":"Click to include it in the cycle";
  const [c,name,kind,e]=b.children;c.style.background=l.rgb?`rgb(${l.rgb})`:"";name.textContent=l.name;kind.textContent=KIND[l.kind]||"";e.textContent=l.error||""});
 $("go").textContent=running?"Stop":"Start";$("go").disabled=!running&&!on.length;$("off").disabled=!on.length;$("off").hidden=$("go").hidden=$("controls").hidden=!n;$("none").hidden=!!n||s.scanning;
 $("l-offset").hidden=color<2&&white<2;$("l-saturation").hidden=$("guide").hidden=!color;
 $("l-autostart").hidden=s.demo;$("autostart").checked=s.autostart;
 $("scan").hidden=s.demo;$("scan").disabled=s.scanning;$("scan").textContent=s.scanning?"Scanning…":"Scan for lights";$("notes").textContent=s.notes.join("\\n")}
async function api(p,d){try{const r=await fetch(p,d?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(d)}:{});
 if(!r.ok)throw 0;show(await r.json())}catch{if(waiting){if(Date.now()-waiting>90000)$("err").textContent="The program hasn't come back. Check its window on the computer.";return}
 $("err").textContent="The program on your computer isn't responding. Restart it."}}
$("go").onclick=()=>api(running?"/stop":"/start",{});
let pending={},timer=0;
function send(k){pending[k]=+$(k).value;timer||(timer=setTimeout(()=>{const d=pending;pending={};timer=0;api("/settings",d)},150))}
K.forEach(k=>{$(k).oninput=()=>{label(k);send(k)}});
$("off").onclick=()=>api("/off",{});
$("autostart").onchange=()=>api("/settings",{autostart:$("autostart").checked});
$("restart").onclick=()=>{waiting=Date.now();document.querySelectorAll("button,input").forEach(e=>e.disabled=true);$("restart").textContent="Restarting…";api("/restart",{})};
$("scan").onclick=()=>{$("scan").disabled=true;api("/scan",{})};
// The program keeps this connection open: when it ends, the program has been closed.
// Browsers let a page close its own tab only if the tab was opened for it.
const alive=new EventSource("/alive"),here=["127.0.0.1","localhost"].includes(location.hostname);
let timer2=0;
function gone(){if(waiting)return;alive.close();clearInterval(timer2);waiting=1;
 document.querySelectorAll("button,input").forEach(e=>e.disabled=true);
 $("err").textContent="The program has been closed. You can close this page.";if(here)window.close()}
alive.addEventListener("closing",gone);
alive.onerror=()=>{if(here&&!waiting)fetch("/state").catch(gone)};
api("/state");timer2=setInterval(()=>api("/state"),600);
</script></html>"""


def create_app(cycle):
    """The local web server: the page, its state, and the commands (also used by the tray panel)."""
    async def page(_):
        return web.Response(text=PAGE, content_type="text/html")

    async def state(_):
        return web.json_response(cycle.state())

    async def alive(req):
        """A connection that stays open as long as the program does."""
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream",
                                               "Cache-Control": "no-store"})
        await response.prepare(req)
        try:
            ticks = 0
            while not (cycle.closing or cycle.restarting):
                if ticks % 50 == 0:         # notices the pages that are gone
                    await response.write(b": here\n\n")
                ticks += 1
                await asyncio.sleep(0.2)
            if cycle.closing:
                await response.write(b"event: closing\ndata: 1\n\n")
        except ConnectionError:
            pass
        return response

    def command(action):
        async def handle(req):
            # JSON only: stops other sites open in the browser from sending commands
            if req.content_type != "application/json":
                raise web.HTTPUnsupportedMediaType()
            try:
                data = await req.json()
                if not isinstance(data, dict):
                    raise ValueError
                result = action(data)
            except (ValueError, TypeError):
                raise web.HTTPBadRequest()
            if asyncio.iscoroutine(result):
                await result
            return web.json_response(cycle.state())
        return handle

    app = web.Application()
    app.add_routes([web.get("/", page), web.get("/state", state),
                    web.get("/alive", alive),
                    web.post("/start", command(lambda _: cycle.start())),
                    web.post("/stop", command(lambda _: cycle.stop())),
                    web.post("/settings", command(cycle.update)),
                    web.post("/light", command(cycle.choose)),
                    web.post("/off", command(lambda _: cycle.turn_off())),
                    web.post("/restart", command(lambda _: cycle.restart())),
                    web.post("/quit", command(lambda _: cycle.quit())),
                    web.post("/scan", command(lambda _: cycle.rescan()))])
    return app


# ---------------------------------------------------------------- account

def save_credentials(creds):
    fd = os.open(CREDENTIALS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(creds.to_json())


async def log_in(fresh=False):
    """Use the saved access key, or ask for email and password. Only the key is saved."""
    from meross_iot.http_api import MerossHttpClient
    from meross_iot.model.credentials import MerossCloudCreds
    from meross_iot.model.http.exception import MissingMFA
    if CREDENTIALS.exists() and not fresh:
        return await MerossHttpClient.async_from_cloud_creds(
            MerossCloudCreds.from_json(CREDENTIALS.read_text()))
    print("Log in with your Meross app account (the password is not saved).")
    details = dict(api_base_url="https://iotx-eu.meross.com",
                   email=input("Email: ").strip(),
                   password=getpass.getpass("Password (hidden while you type): "))
    try:
        client = await MerossHttpClient.async_from_user_password(**details)
    except MissingMFA:
        client = await MerossHttpClient.async_from_user_password(
            **details, mfa_code=input("Verification code: ").strip())
    save_credentials(client.cloud_credentials)
    return client


async def find_lights(client, session):
    """Ask the account for its lights. Returns the usable ones and notes about the others."""
    from meross_iot.manager import MerossManager
    from meross_iot.model.enums import OnlineStatus
    # A new manager for each search: it is closed at the end, so the cloud connection
    # stays open only for the few seconds it is needed.
    manager = MerossManager(http_client=client, auto_discovery_on_connection=False)
    await manager.async_init()
    lights, notes = [], []
    try:
        async with asyncio.timeout(SCAN_TIMEOUT):
            for info in await client.async_list_devices():
                looks_like_light = info.device_type.lower().startswith("msl")
                if info.online_status != OnlineStatus.ONLINE:
                    if looks_like_light:
                        notes.append(f"{info.dev_name}: offline")
                    continue
                try:
                    found = await manager.async_device_discovery(
                        cached_http_device_list=[info], update_subdevice_status=False)
                    dev = found[0] if found else None
                    if dev is not None and LIGHT in dev.abilities:
                        await dev.async_update()
                except Exception:
                    dev = None
                if dev is None or LIGHT not in dev.abilities:
                    if looks_like_light:
                        notes.append(f"{info.dev_name}: not reachable")
                elif not kind_of(dev.abilities[LIGHT].get("capacity", 0)):
                    notes.append(f"{info.dev_name}: this model can't be controlled yet")
                elif not dev.lan_ip:
                    notes.append(f"{info.dev_name}: local address unknown")
                else:
                    light = Light(dev, manager, session)
                    print(f"  - {light.name}: model {dev.type}, firmware {dev.firmware_version}, {light.kind}")
                    lights.append(light)
    finally:
        manager.close()
    for note in notes:
        print(f"  - {note}")
    return lights, notes


# ---------------------------------------------------------------- startup

def local_ip():
    """This computer's address on the home network (nothing is really sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 1))
        return s.getsockname()[0]
    except OSError:
        return "your-computer-address"
    finally:
        s.close()


def port_in_use(port):
    # Windows lets you open 0.0.0.0 even when 127.0.0.1 is taken, so check first
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


async def open_panel(runner, host):
    """Start listening on the first free port, and return it."""
    # After a restart the panel must come back at the address already open in the browser
    last = int(os.environ.get("MEROSS_PORT", PORT))
    for port in [last, *range(PORT, PORT + 20)]:
        if port_in_use(port):
            continue
        try:
            await web.TCPSite(runner, host, port).start()
            return port
        except OSError:
            continue
    sys.exit(f"No free port between {PORT} and {PORT + 19}: close the program's other windows.")


async def other_copy(session, port):
    """True if another window of this program is already open on this computer."""
    for other in range(PORT, PORT + 20):
        if other != port and port_in_use(other):
            try:
                async with session.get(f"http://127.0.0.1:{other}/state") as reply:
                    if "started_at" in await reply.json():
                        return True
            except (ClientError, TimeoutError, ValueError, TypeError):
                pass            # something else is using that port
    return False


def run(coro):
    """On Windows the network library needs the SelectorEventLoop."""
    if sys.platform != "win32":
        return asyncio.run(coro)
    if sys.version_info >= (3, 12):
        return asyncio.run(coro, loop_factory=asyncio.SelectorEventLoop)
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    return asyncio.run(coro)


def when_window_closes(cycle):
    """Turn off the lights if the terminal window is closed. Returns a function that undoes this."""
    loop = asyncio.get_running_loop()
    if sys.platform != "win32":
        def hang_up():
            cycle.closing = True        # the main loop notices and closes the program
        loop.add_signal_handler(signal.SIGHUP, hang_up)
        return lambda: loop.remove_signal_handler(signal.SIGHUP)

    # Windows calls this in a separate thread, and ends the program as soon as it returns:
    # so it has to wait here until the lights are off.
    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
    def handler(event):
        if event not in (2, 5, 6):      # window closed, log off, shutdown
            return 0
        try:
            asyncio.run_coroutine_threadsafe(cycle.close(), loop).result(CLOSE_TIME + 0.5)
        except Exception:
            pass
        return 1

    kernel = ctypes.windll.kernel32
    kernel.SetConsoleCtrlHandler(handler, 1)
    return lambda: kernel.SetConsoleCtrlHandler(handler, 0)


def real_python(environment):
    """In a Windows venv, python.exe is only a launcher, and Windows would end the program together
    with it when the window is closed. Start the real one instead, as multiprocessing does."""
    if sys.platform == "win32" and sys._base_executable != sys.executable:
        environment["__PYVENV_LAUNCHER__"] = sys.executable
        return sys._base_executable
    return sys.executable


async def open_controls(url, browser):
    """On Windows, show the icon near the clock. Elsewhere, or if it can't start, open the page."""
    if sys.platform != "win32":
        if browser:
            webbrowser.open(url)
        return
    print("Controls: click the icon near the clock (it may be under the small arrow)")
    problem = None
    environment = dict(os.environ)
    try:
        with open(TRAY_LOG, "w") as log:
            process = subprocess.Popen(
                [real_python(environment), str(Path(__file__).with_name("meross_tray.py")), url],
                env=environment, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                creationflags=subprocess.CREATE_NO_WINDOW)
        await asyncio.sleep(5)
        if process.poll():
            lines = TRAY_LOG.read_text(errors="replace").strip().splitlines()
            problem = lines[-1] if lines else "unknown error"
    except OSError as e:
        problem = e
    if problem:
        print(f"\nThe icon near the clock couldn't start: {problem}")
        if browser:
            webbrowser.open(url)


def trust_websites(environment):
    """On a Mac, Python from python.org can't verify any secure site until the user runs its
    "Install Certificates" command. Use the list that comes with the libraries instead."""
    if sys.platform == "darwin" and ssl.get_default_verify_paths().cafile is None:
        import certifi
        environment["SSL_CERT_FILE"] = certifi.where()


def supervise():
    """Run the program in a second process, and start it again each time it asks to.

    A new process also picks up any change made to the program's files.
    """
    environment, extra = {**os.environ, "MEROSS_SUPERVISED": "1"}, []
    trust_websites(environment)
    python = real_python(environment)
    while True:
        process = subprocess.Popen([python, *sys.argv, *extra], env=environment)
        while True:
            try:
                code = process.wait()
                break
            except KeyboardInterrupt:
                pass            # the program gets Ctrl+C too, and closes by itself
        if not RESTART <= code < RESTART + 20:
            return code
        environment["MEROSS_PORT"] = str(PORT + code - RESTART)
        extra = ["--no-browser"]        # the page already open reloads by itself


async def main(args):
    """Log in, find the lights, serve the panel, and leave the lights as they should be at the end."""
    if args.logout:
        if CREDENTIALS.exists():
            client = await log_in()
            try:
                await client.async_logout()
            finally:
                CREDENTIALS.unlink()
        print("Logged out.")
        return

    if args.remote:
        import meross_remote
        return await meross_remote.main(args)

    runner = None
    async with ClientSession(timeout=ClientTimeout(total=3)) as session:
        if args.demo:
            cycle = Cycle(demo_lights(max(1, min(50, args.demo))))
        else:
            from meross_iot.model.http.exception import (
                BadLoginException, TokenExpiredException, UnauthorizedException)
            try:
                client = await log_in()
                print("Looking for lights...")
                try:
                    lights, notes = await find_lights(client, session)
                except (TokenExpiredException, UnauthorizedException):
                    print("Your saved login has expired.")
                    client = await log_in(fresh=True)
                    lights, notes = await find_lights(client, session)
            except BadLoginException:
                sys.exit("Wrong email, password or code. Try again.")
            except TimeoutError:
                lights, notes = [], ["The search took too long. Check your connection and scan again."]
            cycle = Cycle(lights, lambda: find_lights(client, session), SETTINGS)
            cycle.notes = notes
        forget_window = when_window_closes(cycle)
        opened = False
        try:
            runner = web.AppRunner(create_app(cycle), access_log=None)
            await runner.setup()
            port = await open_panel(runner, "0.0.0.0" if args.phone else "127.0.0.1")
            opened = True
            url = f"http://127.0.0.1:{port}"
            if port != PORT and "MEROSS_PORT" not in os.environ:
                print(f"\nPort {PORT} is busy, maybe another window of this program: using {port}.")
            print(f"\nPanel: {url}")
            if args.phone:
                print(f"From your phone, on the same Wi-Fi: http://{local_ip()}:{port}")
            print("To quit: Ctrl+C")
            if cycle.settings["autostart"] and cycle.lights:
                # Two copies would send different colors to the same lights
                if await other_copy(session, port):
                    print("The cycle wasn't started: another window of this program is already open.")
                else:
                    await cycle.start()
            controls = asyncio.create_task(open_controls(url, not args.no_browser))
            while not (cycle.restarting or cycle.closing):
                await asyncio.sleep(0.3)
            controls.cancel()
            if cycle.closing:
                return 0
            print("\nRestarting...")
            return RESTART + port - PORT
        finally:
            if cycle.restarting or not opened:
                await cycle.stop()
            else:                       # closing the program turns the lights off
                await cycle.close()
            forget_window()
            if runner:
                await runner.cleanup()


def start_program():
    """Read the options, then run the program under supervise()."""
    parser = argparse.ArgumentParser(description=f"{NAME} {VERSION}: color cycles for Meross lights")
    parser.add_argument("--demo", type=int, nargs="?", const=2, metavar="N", help="use N simulated lights (2 if omitted)")
    parser.add_argument("--phone", action="store_true", help="make the panel reachable on the home Wi-Fi")
    parser.add_argument("--remote", action="store_true",
                        help="control lights and shutters through the cloud, from anywhere")
    parser.add_argument("--no-browser", action="store_true", help="don't open the browser")
    parser.add_argument("--version", action="version", version=f"{NAME} {VERSION}")
    parser.add_argument("--logout", action="store_true", help="forget the saved login")
    logging.getLogger("meross_iot").setLevel(logging.CRITICAL)
    options = parser.parse_args()
    if options.remote and options.phone:
        parser.error("--remote can move shutters, so it only opens on this computer: remove --phone")
    if "MEROSS_SUPERVISED" not in os.environ:
        print(f"{NAME} {VERSION}")
        sys.exit(supervise())
    try:
        sys.exit(run(main(options)))
    except KeyboardInterrupt:
        print("\nClosed.")


if __name__ == "__main__":
    start_program()
