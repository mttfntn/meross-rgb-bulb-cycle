# Meross RGB Bulb Cycle

[![Python](https://img.shields.io/badge/dynamic/toml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fmttfntn%2Fmeross-rgb-bulb-cycle%2Fmain%2Fpyproject.toml&query=%24.project%5B%27requires-python%27%5D&label=Python&color=3776AB&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Platforms](https://img.shields.io/badge/platform-Windows%20%7C%20macOS-555)](#installation)
[![Release](https://img.shields.io/github/v/release/mttfntn/meross-rgb-bulb-cycle)](https://github.com/mttfntn/meross-rgb-bulb-cycle/releases/latest)
[![Download size](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fmttfntn%2Fmeross-rgb-bulb-cycle%2Fmain%2F.github%2Fbadges%2Fsize.json)](https://github.com/mttfntn/meross-rgb-bulb-cycle/releases/latest)
[![Tests](https://github.com/mttfntn/meross-rgb-bulb-cycle/actions/workflows/tests.yml/badge.svg)](https://github.com/mttfntn/meross-rgb-bulb-cycle/actions/workflows/tests.yml)
[![License](https://img.shields.io/github/license/mttfntn/meross-rgb-bulb-cycle)](LICENSE)
[![Language](https://img.shields.io/github/languages/top/mttfntn/meross-rgb-bulb-cycle)](https://github.com/mttfntn/meross-rgb-bulb-cycle)

The Meross app has no automatic color cycle. This adds one: your Meross smart lights drift
smoothly through the colors, together or each at its own point of the rainbow. No hub and no
extra hardware, for **Windows** and **macOS**.

![The panel in the browser, with two lights and the controls](https://raw.githubusercontent.com/mttfntn/meross-rgb-bulb-cycle/main/docs/panel.png)

- **Finds your lights by itself,** whatever their number, and gives each the best cycle it can do.
- **Color offset** keeps the lights apart on the color wheel.
- **Stays at home:** the colors go straight to the lights over your network, not through the cloud.
- **On Windows,** an icon near the clock opens the controls.
- **Remote control** of lights and roller shutters from anywhere.

This is an independent project, not made or endorsed by Meross.

## Installation

1. Install [Python](https://www.python.org/downloads/) 3.11 or later.
2. Download `meross-rgb-bulb-cycle-<version>.zip` from the
   [latest release](https://github.com/mttfntn/meross-rgb-bulb-cycle/releases/latest) and unzip it.
3. Open one of these files. The first time it installs what it needs in a `.venv` folder beside it.

| Windows | macOS | What it does |
|---|---|---|
| `demo.bat` | `demo.command` | Opens the controls with simulated lights, no account needed |
| `start.bat` | `start.command` | Controls your real lights |
| `start-phone.bat` | `start-phone.command` | Same, but the page also opens from a phone on the same Wi-Fi |
| `remote.bat` | `remote.command` | [Lights and roller shutters from anywhere](#remote-control), without the cycle |

The program isn't signed, so the first time the system may refuse to open a file:

- **Windows:** choose **More info > Run anyway**.
- **macOS:** close the message, open **System Settings > Privacy & Security**, scroll down and choose
  **Open Anyway**. If macOS then asks whether Terminal can find devices on your local network, allow
  it: that is how the program reaches the lights.

The first time, it asks for the email and password of your Meross account. See
[Saved login](#saved-login) for what is kept.

To update, unzip the new version over the old one. Your settings are kept.

## Controls

On Windows, click the icon near the clock. Windows may hide it under the small arrow: drag it out
to keep it in sight. Right-click it for a quick menu. On a Mac, the page opens in the browser.

<img src="https://raw.githubusercontent.com/mttfntn/meross-rgb-bulb-cycle/main/docs/windows-panel.png" width="340" alt="The small Windows panel, with two lights and the controls">

- **The lights:** click one to leave it out of the cycle, click again to bring it back.
- **Start / Stop:** Stop puts the lights back as they were before the cycle.
- **Turn off:** stops the cycle and turns the lights off, except the ones you left out.
- **Cycle:** time for one full trip around the color wheel.
- **Brightness** and **Saturation.**
- **Color offset:** how far each light is from the next on the color wheel. 0° gives them all the
  same color; 180° suits two lights, 120° three, 90° four.
- **Color updates:** how many colors a second to send. More look smoother, until the light can't
  keep up. The guide in the page shows how big each step is and how to make it smaller.
- **Start the cycle when the program opens:** handy with a shortcut or a Stream Deck button that opens
  `start.bat` or `start.command`. Off at first. On Windows it is also in the icon's right-click menu.
- **Scan for lights:** finds lights you have just added or turned on.
- **Restart:** restarts the program, also loading any change to its files.

Settings apply while you drag, and are remembered.

**Closing the program's window turns the lights off** (on a Mac, Terminal first asks you to confirm)
and closes its page in the browser (Firefox doesn't allow that: there the page says that the program
is closed). The lights can't be turned off if the computer crashes, loses power or drops off the
network.

## Which lights

Only Meross lights on Wi-Fi.

| Light | What it does in the cycle |
|---|---|
| Color | Goes around the color wheel |
| White only, adjustable | Drifts between warm and cool white |
| White only, dimmable | Follows the brightness |

Lights that are offline or can't be used are listed with the reason.

## Remote control

`remote` works from any internet connection, through the Meross cloud. It shows the state of lights
and roller shutters, turns lights on and off, sets their color and brightness, and opens, stops and
closes shutters.

- It sends at most 30 commands every 5 minutes, to stay within what Meross accepts. Stop always
  goes through.
- You can't see the shutter from afar: make sure nothing is in the way before you move it.
- The page only opens on the computer it runs on, never on the Wi-Fi.

## Saved login

Your password is not saved. The access key is stored in `.meross_rgb_cycle.json` in your user
folder. Don't share that file: it gives access to your Meross account. To delete it, open a terminal
in the program's folder and run `.\start.bat --logout` (Windows) or `./start.command --logout`
(macOS).

## Troubleshooting

- **No lights found:** check that they are on and online in the Meross app, then scan again.
- **"Not responding":** the computer and the lights must be on the same network, not a guest one. On
  a Mac, also allow Terminal in **System Settings > Privacy & Security > Local Network**.
- **The controls change color but the lights don't, or "Not following" appears:** lower **Color
  updates**. Lights can confirm commands that come too fast and then ignore them; the program checks
  every 10 seconds.
- **Choppy colors:** use a longer cycle, or raise **Color updates** one step at a time.
- **The phone can't open the page:** allow Python in the firewall; on Windows, for private networks
  only.

## Known limits

- Tried on real hardware only with two MSL120DA color bulbs (firmware 7.2.8). White-only lights,
  larger setups and roller shutters have only been tested in simulation, so please
  [report](https://github.com/mttfntn/meross-rgb-bulb-cycle/issues/new/choose) how yours behave.
- The Meross cloud is needed to log in and find the lights at startup. The cycle itself never uses
  it, because Meross limits accounts that send too many messages.
- Anyone on the same Wi-Fi can open the page started with `start-phone`: it has no password.
- It relies on [MerossIot](https://github.com/albertogeniola/MerossIot), an unofficial library.
  Changes on Meross's side can break it.

## Contributing

Bug reports, ideas and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Security
problems go through [SECURITY.md](SECURITY.md).

## For developers

- [HANDOVER.md](HANDOVER.md): how the project works and how to change, test and release it.
- [AGENTS.md](AGENTS.md): the same, compact, for AI coding assistants.

## License

[GPL-3.0-or-later](LICENSE). © Matteo Fontana. It uses
[MerossIot](https://github.com/albertogeniola/MerossIot) (MIT) by Alberto Geniola,
[pystray](https://github.com/moses-palmer/pystray) (LGPL-3.0) and
[Pillow](https://python-pillow.github.io) (MIT-CMU), installed separately.
