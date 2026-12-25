# RAUS

Software for a small, home-built coffee bean sorter. Two cameras watch every roasted bean as it falls, and a puff of air blows the pale, under-ripe ones (quakers) out.

Films, drawings, print files and the building manual: **https://raus-coffee.exe.xyz**

**Status:** the first machine is being built. Everything here has only run on a pretend machine so far.

## Try it

```
pip install numpy opencv-python aiohttp cryptography
python launch.py virtual
```

Then open http://localhost:8642.

On a new Raspberry Pi 5 with Raspberry Pi OS (64-bit, desktop), one line sets up everything, including the Pico:

```
curl -fsSL https://github.com/monster-puppet/raus/releases/latest/download/install.sh | bash
```

`START_HERE.txt` explains the rest, and `API.md` how to connect your own program.

## What is where

| | |
|---|---|
| `launch.py` | starts everything, installs updates, goes back if a new version does not work |
| `pi/` | Raspberry Pi 5: cameras, sorting, calibration, control page, connections |
| `pico/` | Raspberry Pi Pico: valves, trays, air pressure, safety limits |
| `example_service/` | a small service that a machine can connect to |

## Releases

One version covers both boards. To release: write what is new in `CHANGES.md`, raise `VERSION`, and push a tag such as `v1.0.1`. GitHub runs all tests, signs the package and publishes it. Machines look for it every hour and ask their owner before installing.

To try the code of this folder on a machine directly: `python tools/push.py pi@raspberrypi.local`

## Rights

No licence has been chosen yet, so all rights are reserved. The font Inter in `pi/` is under the SIL Open Font License, see `pi/inter-LICENSE.txt`.
