#!/usr/bin/env python3
"""Starts the machine's programs and keeps them running. After an update it watches the new version, and goes back to the old one if it does not work.
python3 launch.py install     once, on the Pi: start by itself when the Pi is switched on
python3 launch.py             start now
python3 launch.py virtual     a pretend machine, on any PC
python3 launch.py take        installs a package from the standard input. Used by tools/push.py over SSH; who can log in there may do this
This file is the one part that updates do not replace. It uses nothing but Python itself."""
import hashlib, io, json, os, re, shutil, subprocess, sys, time, urllib.request, zipfile
ROOT = os.path.dirname(os.path.abspath(__file__)); VIRTUAL = 'virtual' in sys.argv; PORT = int(os.environ.get('RAUS_PORTS', '8642,8643,8644').split(',')[0])
DATA = os.environ.get('RAUS_DATA') or os.path.join(os.path.expanduser('~'), '.raus_pretend' if VIRTUAL else '.raus'); APP = os.path.join(DATA, 'app'); STATE = os.path.join(APP, 'state.json')
WAIT, CALM = float(os.environ.get('RAUS_WAIT', 90)), float(os.environ.get('RAUS_CALM', 20))         # seconds a new version gets to start, and must then run without falling over
OK = re.compile(r'\d{1,4}\.\d{1,4}\.\d{1,4}(-dev\d{1,14})?')
def order(v): a = v.split('-'); return tuple(int(x) for x in a[0].split('.')) + (0 if len(a) > 1 else 1, a[1] if len(a) > 1 else '')      # 1.2.0-dev comes before 1.2.0
def version(folder):
    try:
        with open(os.path.join(folder, 'VERSION'), encoding='utf-8') as f: v = f.read().strip()
        return v if OK.fullmatch(v) else '0.0.0'
    except OSError: return '0.0.0'
def load():
    try:
        with open(STATE, encoding='utf-8') as f: return json.load(f)
    except (OSError, ValueError): return {}
def save(d):
    os.makedirs(APP, exist_ok=True)
    with open(STATE + '.new', 'w', encoding='utf-8') as f: json.dump(d, f); f.flush(); os.fsync(f.fileno())
    os.replace(STATE + '.new', STATE)
def where(v): return ROOT if not v else os.path.join(APP, v)
def whole(folder): return os.path.exists(os.path.join(folder, 'complete')) and os.path.exists(os.path.join(folder, 'pi', 'web.py'))
def choose(d):
    """which version to run. A newer copy that somebody put into the main folder by hand wins"""
    v = d.get('current')
    if v and not whole(where(v)): d.update(current=None, trial=False, note=f'Version {v} was damaged.'); v = None
    if v and not d.get('trial') and not d.get('pushed') and order(version(ROOT)) > order(v): d.update(current=None, note=None); v = None
    return v
def back(d, why):
    bad = d.get('current'); old = d.get('previous'); d.update(current=old if old and whole(where(old)) else None, previous=None, trial=False, pushed=False, failed=(d.get('failed') or [])[-9:] + [bad], note=f'Version {bad} did not work ({why}). The machine went back to version {version(where(old if old and whole(where(old)) else None))}.')
    save(d); say(d['note'])
def say(t): print('launch:', t, flush=True)
def unpack(data, v):
    """puts a package into its own folder. Refuses anything that would land outside of it"""
    if not OK.fullmatch(v): raise ValueError('bad version')
    z = zipfile.ZipFile(io.BytesIO(data)); L = z.infolist(); to = where(v); tmp = to + '.part'
    if len(L) > 2000 or sum(i.file_size for i in L) > 100e6: raise ValueError('too big')
    for i in L:
        n = i.filename
        if n.startswith(('/', '\\')) or '\\' in n or ':' in n or '..' in n.split('/') or (i.external_attr >> 16) & 0o170000 == 0o120000: raise ValueError('bad file name')
    os.makedirs(APP, exist_ok=True)
    for x in (tmp, to):
        if os.path.isdir(x): shutil.rmtree(x)
    z.extractall(tmp)
    if version(tmp) != v or not os.path.exists(os.path.join(tmp, 'pi', 'web.py')): shutil.rmtree(tmp); raise ValueError('wrong package')
    with open(os.path.join(tmp, 'complete'), 'w') as f: f.write(hashlib.sha256(data).hexdigest()); f.flush(); os.fsync(f.fileno())
    if hasattr(os, 'sync'): os.sync()
    os.replace(tmp, to); return to
def switch(v, pushed=False):
    """from now on use this version, on trial"""
    d = load(); c = d.get('current'); d.update(previous=c, current=v, trial=True, starts=0, pushed=pushed, note=None); save(d)
def get(path):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{PORT}{path}', timeout=3) as r: return json.load(r)
    except (OSError, ValueError): return None
def take():
    data = sys.stdin.buffer.read(60_000_001)
    if len(data) > 60e6: sys.exit('This package is too big.')
    s = get('/state')
    if s and s.get('state') in ('countdown', 'starting', 'running', 'stopping'): sys.exit('The machine is busy. Try again when it is finished.')
    with zipfile.ZipFile(io.BytesIO(data)) as z: v = z.read('VERSION').decode().strip()
    unpack(data, v); switch(v, True); print('Installed', v, 'on trial.' if s else 'It starts with the machine.')
    if not s: return
    end = time.time() + WAIT + CALM + 20
    while time.time() < end:
        time.sleep(1); d = load()
        if d.get('current') != v: sys.exit(d.get('note') or 'It did not work.')
        if not d.get('trial'): print('Version', v, 'runs well.'); return
    sys.exit('No answer from the launcher.')
def child(nice):
    """in the new program, before it begins: it ends together with the launcher, so nothing stays behind if that one falls over"""
    os.nice(nice)
    try:
        import ctypes, signal
        ctypes.CDLL(None).prctl(1, signal.SIGTERM)
    except Exception: pass
class Runner:
    def __init__(s): s.p = {}; s.t = {}; s.fell = 0
    def start(s, folder):
        s.folder = os.path.join(folder, 'pi'); s.fell = 0; s.t = {}
        for n in ('web.py', 'api.py'): s.go(n)
    def go(s, n):
        a = [sys.executable, '-u', n] + (['virtual'] if VIRTUAL else []) + (['--alone'] if n == 'web.py' else []); kw = {}
        if os.name != 'nt': kw['preexec_fn'] = lambda: child(10 if n == 'api.py' else 0)          # the sorting goes first
        s.p[n] = subprocess.Popen(a, cwd=s.folder, env=dict(os.environ, RAUS_DATA=DATA, RAUS_LAUNCH=ROOT), **kw)
    def tend(s):
        for n, p in s.p.items():
            if p.poll() is not None and n not in s.t: s.fell += 1; s.t[n] = time.time() + 2
            if n in s.t and time.time() > s.t[n]: del s.t[n]; s.go(n)
    def stop(s):
        if get('/state') is not None:
            try: urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{PORT}/stop', data=b'{}', headers={'Content-Type': 'application/json'}), timeout=3).read(); time.sleep(.3)
            except OSError: pass
        for p in s.p.values():
            if p.poll() is None: p.terminate()
        for p in s.p.values():
            try: p.wait(8)
            except subprocess.TimeoutExpired: p.kill(); p.wait()
def well(v):
    """both programs answer, and they are the new version"""
    a = get('/state'); b = get('/link/state'); return bool(a and a.get('version') == v and b and 'gate' in b)
def main():
    d = load(); v = choose(d)
    if d.get('trial'):
        d['starts'] = d.get('starts', 0) + 1
        if d['starts'] > 2: back(d, 'it was interrupted several times'); v = d.get('current')
    save(d); r = Runner(); r.start(where(v)); t0 = time.time(); good = None; say(f'version {version(where(v))}')
    try:
        while True:
            time.sleep(.5); r.tend(); d = load(); now = choose(d)
            if now != v: say('changing version'); r.stop(); d = load(); v = choose(d); d['starts'] = 1; save(d); r.start(where(v)); t0 = time.time(); good = None; say(f'version {version(where(v))}'); continue
            if d.get('trial'):
                if r.fell: good = None
                elif good is None and well(v): good = time.time()
                if good and time.time() - good > CALM and well(v):
                    d.update(trial=False, note=f'Version {v} is installed.'); save(d); say(d['note'])
                    for x in os.listdir(APP):
                        if os.path.isdir(os.path.join(APP, x)) and x not in (v, d.get('previous')): shutil.rmtree(os.path.join(APP, x), ignore_errors=True)
                elif r.fell > 2 or time.time() - t0 > WAIT + CALM: back(d, 'it did not start properly')
    except KeyboardInterrupt: pass
    finally: r.stop()
def install():
    a = os.path.expanduser('~/.config/autostart'); os.makedirs(a, exist_ok=True); sh = os.path.join(ROOT, 'start.sh')
    with open(sh, 'w', newline='\n') as f: f.write(f'#!/bin/bash\n# starts the machine and shows its page full screen\ncd "{ROOT}"\n(while true; do python3 launch.py; sleep 3; done) &\nsleep 8\nB=$(command -v chromium || command -v chromium-browser)\n[ -n "$B" ] && exec "$B" --kiosk --noerrdialogs --disable-infobars --password-store=basic http://localhost:{PORT}\nwait\n')
    os.chmod(sh, 0o755)
    with open(os.path.join(a, 'quaker-sorter.desktop'), 'w', newline='\n') as f: f.write(f'[Desktop Entry]\nType=Application\nName=RAUS\nExec="{sh}"\n')
    print('Done. The machine now starts by itself when the Pi is switched on.')
if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'): sys.stdout.reconfigure(errors='replace')
    if 'install' in sys.argv: install()
    elif 'take' in sys.argv: take()
    else:
        import signal
        def bye(*a): raise KeyboardInterrupt
        signal.signal(signal.SIGTERM, bye); main()
