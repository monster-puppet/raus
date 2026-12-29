#!/usr/bin/env python3
"""Starts the machine's programs and keeps them running.

python3 launch.py install     once, on the Pi: start by itself when the Pi is switched on
python3 launch.py             start now
python3 launch.py virtual     a pretend machine, on any PC
python3 launch.py take        installs a package from the standard input. tools/push.py uses this
                              over SSH; who can log in there may do this

After an update it watches the new version, and goes back to the old one if that does not work.
This file is the one part that updates do not replace. It uses nothing but Python itself.

How versions are kept: the software that was installed first is in the folder of this file.
Every update is unpacked into its own folder, <data>/app/<version>. The file
<data>/app/state.json says which one runs:

    current     the version that runs; nothing means the one in the folder of this file
    previous    the version before, to go back to
    trial       the current version is new and still has to show that it works
    starts      how often it was started during its trial
    pushed      it came from tools/push.py, not from a release
    failed      the last versions that did not work
    note        the last thing to tell the owner
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
VIRTUAL = 'virtual' in sys.argv
PORT = int(os.environ.get('RAUS_PORTS', '8642,8643,8644').split(',')[0])
DATA = os.environ.get('RAUS_DATA') or os.path.join(os.path.expanduser('~'), '.raus_pretend' if VIRTUAL else '.raus')
APP = os.path.join(DATA, 'app')
STATE = os.path.join(APP, 'state.json')
WAIT = float(os.environ.get('RAUS_WAIT', 90))              # seconds that a new version gets to start
CALM = float(os.environ.get('RAUS_CALM', 20))              # and that it must then run without falling over
OK = re.compile(r'\d{1,4}\.\d{1,4}\.\d{1,4}(-dev\d{1,14})?')
PROGRAMS = ('web.py', 'api.py')
BUSY = ('countdown', 'starting', 'running', 'stopping')
LARGEST_PACKAGE = 60e6                                     # bytes


def say(text):
    print('launch:', text, flush=True)


# ---- versions
def order(version):
    """For comparing versions. 1.2.0-dev5 comes before 1.2.0."""
    parts = version.split('-')
    return tuple(int(number) for number in parts[0].split('.')) + ((0, parts[1]) if len(parts) > 1 else (1, ''))


def version(folder):
    """The version of the software in this folder; 0.0.0 if there is none."""
    try:
        with open(os.path.join(folder, 'VERSION'), encoding='utf-8') as f:
            found = f.read().strip()
        return found if OK.fullmatch(found) else '0.0.0'
    except OSError:
        return '0.0.0'


def where(version):
    """The folder of a version. Nothing means the software that was installed first."""
    return os.path.join(APP, version) if version else ROOT


def whole(folder):
    """Was this version unpacked to the end?"""
    return os.path.exists(os.path.join(folder, 'complete')) and os.path.exists(os.path.join(folder, 'pi', 'web.py'))


# ---- what is installed
def load():
    try:
        with open(STATE, encoding='utf-8') as f:
            state = json.load(f)
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def save(state):
    os.makedirs(APP, exist_ok=True)
    with open(STATE + '.new', 'w', encoding='utf-8') as f:
        json.dump(state, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(STATE + '.new', STATE)


def choose(state):
    """Which version to run. A newer copy that somebody put into the main folder by hand wins."""
    current = state.get('current')
    if current and not whole(where(current)):
        state.update(current=None, trial=False, note=f'Version {current} was damaged.')
        current = None
    by_hand = not state.get('trial') and not state.get('pushed')
    if current and by_hand and order(version(ROOT)) > order(current):
        state.update(current=None, note=None)
        current = None
    return current


def back(state, why):
    """The current version does not work: use the one before again."""
    bad, old = state.get('current'), state.get('previous')
    old = old if old and whole(where(old)) else None
    state.update(current=old, previous=None, trial=False, pushed=False, failed=(state.get('failed') or [])[-9:] + [bad],
                 note=f'Version {bad} did not work ({why}). The machine went back to version {version(where(old))}.')
    save(state)
    say(state['note'])


def unpack(data, version_wanted):
    """Puts a package into its own folder. Refuses anything that would land outside of it."""
    if not OK.fullmatch(version_wanted):
        raise ValueError('bad version')
    package = zipfile.ZipFile(io.BytesIO(data))
    files = package.infolist()
    if len(files) > 2000 or sum(file.file_size for file in files) > 100e6:
        raise ValueError('too big')
    for file in files:
        name = file.filename
        is_link = (file.external_attr >> 16) & 0o170000 == 0o120000
        if name.startswith(('/', '\\')) or '\\' in name or ':' in name or '..' in name.split('/') or is_link:
            raise ValueError('bad file name')
    folder = where(version_wanted)
    unfinished = folder + '.part'
    os.makedirs(APP, exist_ok=True)
    for old in (unfinished, folder):
        if os.path.isdir(old):
            shutil.rmtree(old)
    package.extractall(unfinished)
    if version(unfinished) != version_wanted or not os.path.exists(os.path.join(unfinished, 'pi', 'web.py')):
        shutil.rmtree(unfinished)
        raise ValueError('wrong package')
    with open(os.path.join(unfinished, 'complete'), 'w') as f:
        f.write(hashlib.sha256(data).hexdigest())
        f.flush()
        os.fsync(f.fileno())
    if hasattr(os, 'sync'):
        os.sync()
    os.replace(unfinished, folder)                         # only now it counts: a power cut before leaves nothing half-done
    return folder


def switch(version, pushed=False):
    """From now on use this version, on trial. The running launcher notices and changes over."""
    state = load()
    state.update(previous=state.get('current'), current=version, trial=True, starts=0, pushed=pushed, note=None)
    save(state)


# ---- talking to the running programs
def get(path):
    """What the control program answers, or None."""
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{PORT}{path}', timeout=3) as answer:
            return json.load(answer)
    except (OSError, ValueError):
        return None


def well(version):
    """Both programs answer, and they are this version."""
    control, connections = get('/state'), get('/link/state')
    return bool(control and control.get('version') == version and connections and 'gate' in connections)


def take():
    """Installs the package that comes in on the standard input, and waits to see if it works."""
    data = sys.stdin.buffer.read(int(LARGEST_PACKAGE) + 1)
    if len(data) > LARGEST_PACKAGE:
        sys.exit('This package is too big.')
    running = get('/state')
    if running and running.get('state') in BUSY:
        sys.exit('The machine is busy. Try again when it is finished.')
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        new = package.read('VERSION').decode().strip()
    unpack(data, new)
    switch(new, pushed=True)
    print('Installed', new, 'on trial.' if running else 'It starts with the machine.')
    if not running:
        return
    end = time.time() + WAIT + CALM + 20
    while time.time() < end:
        time.sleep(1)
        state = load()
        if state.get('current') != new:
            sys.exit(state.get('note') or 'It did not work.')
        if not state.get('trial'):
            print('Version', new, 'runs well.')
            return
    sys.exit('No answer from the launcher.')


# ---- running the programs
def child(nice):
    """Runs in a new program before it begins: it ends together with the launcher,
    so that nothing stays behind if the launcher falls over."""
    os.nice(nice)
    try:
        import ctypes
        import signal
        ctypes.CDLL(None).prctl(1, signal.SIGTERM)         # PR_SET_PDEATHSIG
    except Exception:
        pass


class Runner:
    """The two programs of one version. A program that falls over is started again."""

    def __init__(self):
        self.running = {}              # name -> process
        self.again_at = {}             # name -> when to start it again
        self.fell = 0                  # how often one of them fell over since the start

    def start(self, folder):
        self.folder = os.path.join(folder, 'pi')
        self.fell = 0
        self.again_at = {}
        for name in PROGRAMS:
            self.go(name)

    def go(self, name):
        command = [sys.executable, '-u', name] + (['virtual'] if VIRTUAL else []) + (['--alone'] if name == 'web.py' else [])
        more = {}
        if os.name != 'nt':
            more['preexec_fn'] = lambda: child(10 if name == 'api.py' else 0)      # the sorting goes first
        self.running[name] = subprocess.Popen(command, cwd=self.folder, env=dict(os.environ, RAUS_DATA=DATA, RAUS_LAUNCH=ROOT), **more)

    def tend(self):
        for name, process in self.running.items():
            if process.poll() is not None and name not in self.again_at:
                self.fell += 1
                self.again_at[name] = time.time() + 2
            if name in self.again_at and time.time() > self.again_at[name]:
                del self.again_at[name]
                self.go(name)

    def stop(self):
        """First the machine stops what it does, then the programs end."""
        if get('/state') is not None:
            stop = urllib.request.Request(f'http://127.0.0.1:{PORT}/stop', data=b'{}', headers={'Content-Type': 'application/json'})
            try:
                urllib.request.urlopen(stop, timeout=3).read()
                time.sleep(0.3)
            except OSError:
                pass
        for process in self.running.values():
            if process.poll() is None:
                process.terminate()
        for process in self.running.values():
            try:
                process.wait(8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def tidy(state):
    """Only the current version and the one before are kept."""
    for name in os.listdir(APP):
        if os.path.isdir(os.path.join(APP, name)) and name not in (state.get('current'), state.get('previous')):
            shutil.rmtree(os.path.join(APP, name), ignore_errors=True)


def main():
    state = load()
    current = choose(state)
    if state.get('trial'):
        state['starts'] = state.get('starts', 0) + 1
        if state['starts'] > 2:
            back(state, 'it was interrupted several times')
            current = state.get('current')
    save(state)
    runner = Runner()
    runner.start(where(current))
    started = time.time()
    good_since = None
    say(f'version {version(where(current))}')
    try:
        while True:
            time.sleep(0.5)
            runner.tend()
            state = load()
            if choose(state) != current:                   # an update was installed, or it was taken back
                say('changing version')
                runner.stop()
                state = load()
                current = choose(state)
                state['starts'] = 1
                save(state)
                runner.start(where(current))
                started = time.time()
                good_since = None
                say(f'version {version(where(current))}')
                continue
            if not state.get('trial'):
                continue
            if runner.fell:
                good_since = None
            elif good_since is None and well(current):
                good_since = time.time()
            if good_since and time.time() - good_since > CALM and well(current):
                state.update(trial=False, note=f'Version {current} is installed.')
                save(state)
                say(state['note'])
                tidy(state)
            elif runner.fell > 2 or time.time() - started > WAIT + CALM:
                back(state, 'it did not start properly')
    except KeyboardInterrupt:
        pass
    finally:
        runner.stop()


# ---- starting with the Pi
START = '''#!/bin/bash
# starts the machine and shows its page full screen
cd "{root}"
(while true; do python3 launch.py; sleep 3; done) &
# the browser opens as soon as the page answers, and after a minute in any case
for _ in $(seq 60); do (exec 3<> /dev/tcp/127.0.0.1/{port}) 2> /dev/null && break; sleep 1; done
B=$(command -v chromium || command -v chromium-browser)
[ -n "$B" ] && exec "$B" --kiosk --noerrdialogs --disable-infobars --password-store=basic http://localhost:{port}
wait
'''


def install():
    autostart = os.path.expanduser('~/.config/autostart')
    os.makedirs(autostart, exist_ok=True)
    script = os.path.join(ROOT, 'start.sh')
    with open(script, 'w', newline='\n') as f:
        f.write(START.format(root=ROOT, port=PORT))
    os.chmod(script, 0o755)
    with open(os.path.join(autostart, 'quaker-sorter.desktop'), 'w', newline='\n') as f:
        f.write(f'[Desktop Entry]\nType=Application\nName=RAUS\nExec="{script}"\n')
    print('Done. The machine now starts by itself when the Pi is switched on.')


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(errors='replace')
    if 'install' in sys.argv:
        install()
    elif 'take' in sys.argv:
        take()
    else:
        import signal

        def bye(*_):
            raise KeyboardInterrupt

        signal.signal(signal.SIGTERM, bye)
        main()
