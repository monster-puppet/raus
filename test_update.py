"""Tests updating from beginning to end on this PC, with a pretend GitHub and a pretend machine. python test_update.py"""
import base64, functools, hashlib, http.server, io, json, os, re, shutil, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request, zipfile
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric import ed25519
TOP = os.path.dirname(os.path.abspath(__file__)); D = tempfile.mkdtemp(prefix='raus_up_'); T = os.path.join(D, 'raus'); WEB = os.path.join(D, 'web'); os.makedirs(WEB); PORTS = (17642, 17643, 17644); GH = 17700
shutil.copytree(TOP, T, ignore=shutil.ignore_patterns('__pycache__', '.git', 'batches*', '*.db')); bad = []; n = 0
k = ed25519.Ed25519PrivateKey.generate(); raw = lambda k: base64.b64encode(k.private_bytes(ser.Encoding.Raw, ser.PrivateFormat.Raw, ser.NoEncryption())).decode(); pub = lambda k: base64.b64encode(k.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)).decode()
ENV = dict(os.environ, RAUS_DATA=os.path.join(D, 'data'), RAUS_PORTS=','.join(map(str, PORTS)), RAUS_UPDATE_URL=f'http://127.0.0.1:{GH}/', RAUS_UPDATE_KEY=pub(k), RAUS_WAIT='25', RAUS_CALM='4')
def ok(what, x, more=''):
    global n; n += 1; print('ok ' if x else 'BAD', what, more if not x else '', flush=True)
    if not x: bad.append(what)
def J(path, b=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{PORTS[0]}{path}', data=None if b is None else json.dumps(b).encode(), headers={'Content-Type': 'application/json'}), timeout=20) as r: return json.load(r)
    except urllib.error.HTTPError as e: return json.load(e)
    except (OSError, ValueError): return {}
def until(f, sec=40):
    e = time.time() + sec
    while time.time() < e:
        x = f()
        if x: return x
        time.sleep(.3)
ver = lambda: J('/state').get('version'); up = lambda: J('/link/state').get('update') or {}
def release(v, key=k, change=None, spoil=None):
    """makes a release the way GitHub does it"""
    s = os.path.join(D, 'src'); shutil.rmtree(s, ignore_errors=True); shutil.copytree(T, s, ignore=shutil.ignore_patterns('__pycache__')); open(os.path.join(s, 'VERSION'), 'w').write(v); open(os.path.join(s, 'CHANGES.md'), 'w').write(f'# Changes\n\n## {v}\n- Test of {v}\n\n## 0.0.1\n- old\n')
    if change: change(s)
    r = subprocess.run([sys.executable, 'tools/package.py', WEB], cwd=s, env=dict(ENV, RAUS_SIGNING_KEY=raw(key), RAUS_UPDATE_KEY=pub(key), GITHUB_REF_NAME='v' + v), capture_output=True, text=True); assert r.returncode == 0, r.stderr
    if spoil: spoil()
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(s, *a): pass
srv = http.server.ThreadingHTTPServer(('127.0.0.1', GH), functools.partial(Quiet, directory=WEB)); threading.Thread(target=srv.serve_forever, daemon=True).start(); L = None
def launch(): global L; L = subprocess.Popen([sys.executable, 'launch.py', 'virtual'], cwd=T, env=ENV)
def sub(p, a, b):
    def f(s): x = os.path.join(s, p); t = open(x, encoding='utf-8').read(); assert a in t; open(x, 'w', encoding='utf-8').write(t.replace(a, b, 1))
    return f
def pids():
    """the programs that listen now, to pull their plug"""
    if os.name != 'nt': o = subprocess.run(['ss', '-ltnp'], capture_output=True, text=True).stdout; return {int(x) for l in o.splitlines() if any(f'127.0.0.1:{p} ' in l for p in PORTS) for x in re.findall(r'pid=(\d+)', l)}
    o = subprocess.run(['netstat', '-ano'], capture_output=True, text=True).stdout; return {int(l.split()[-1]) for l in o.splitlines() if 'LISTEN' in l and any(f'127.0.0.1:{p} ' in l for p in PORTS)}
try:
    launch(); V0 = open(os.path.join(T, 'VERSION')).read().strip(); ok('launcher starts both programs', until(lambda: ver() == V0 and up().get('able'))); J('/link/check', {}); ok('no release yet: no error', up()['found'] is None and up()['error'] is None, up())
    J('/profile', dict(id='standard', settings=dict(strict=2)))
    release('9.0.0', key=ed25519.Ed25519PrivateKey.generate()); J('/link/check', {}); ok('wrong signature: refused', up()['found'] is None and 'not signed' in (up()['error'] or ''), up())
    release('0.0.5'); J('/link/check', {}); ok('older version: not offered', up()['found'] is None and up()['error'] is None, up())
    release('9.0.0', spoil=lambda: open(os.path.join(WEB, 'raus-9.0.0.zip'), 'ab').write(b'x')); J('/link/check', {}); u = up(); ok('new version is offered with its notes', u['found'] and u['found']['version'] == '9.0.0' and 'Test of 9.0.0' in u['found']['notes'], u)
    J('/link/install', dict(version='9.0.0')); ok('changed file: refused', until(lambda: 'damaged' in (up().get('error') or '')) and ver() == V0, up()); ok('another version than the shown one: refused', 'error' in J('/link/install', dict(version='9.0.1')))
    release('9.0.0'); J('/link/check', {}); J('/start', dict(job='sort')); time.sleep(1); ok('not while it sorts', 'finished' in str(J('/link/install', dict(version='9.0.0')).get('error'))); J('/stop', {}); until(lambda: J('/state')['state'] == 'idle')
    J('/link/install', dict(version='9.0.0')); ok('installs', until(lambda: ver() == '9.0.0')); ok('and is confirmed after a trial', until(lambda: 'is installed' in (up().get('note') or '') and not up()['trial']), up()); p = next(x for x in J('/state')['profiles'] if x['id'] == 'standard'); ok('beans and settings are still there', p['settings']['strict'] == 2, p); ok('nothing left to install', up()['found'] is None)
    release('9.1.0', change=sub('pi/web.py', 'def folder(virtual):', 'raise SystemExit("broken")\ndef folder(virtual):')); J('/link/check', {}); J('/link/install', dict(version='9.1.0')); ok('version that does not start: goes back', until(lambda: 'did not work' in (up().get('note') or ''), 80) and ver() == '9.0.0', up()); ok('and warns next time', up()['found']['failed'])
    release('9.2.0', change=sub('pi/api.py', '    async def run(s, ready=None):\n', '    async def run(s, ready=None):\n        await asyncio.sleep(1e6)\n')); J('/link/check', {}); J('/link/install', dict(version='9.2.0')); until(lambda: ver() == '9.2.0'); ok('version whose connections hang: goes back', until(lambda: ver() == '9.0.0' and 'did not work' in (up().get('note') or ''), 80), up())
    release('9.3.0'); J('/link/check', {}); J('/link/install', dict(version='9.3.0')); until(lambda: ver() == '9.3.0' and up().get('version') == '9.3.0' and len(pids()) == 2); P = pids(); L.kill(); [os.kill(x, 9) for x in P]; time.sleep(1); launch(); ok('power cut in the middle of the trial: carries on', until(lambda: ver() == '9.3.0' and 'is installed' in (up().get('note') or '')), up())
    V = lambda: sorted(x for x in os.listdir(os.path.join(ENV['RAUS_DATA'], 'app')) if x[0] == '9'); ok('keeps only this version and the one before', until(lambda: V() == ['9.0.0', '9.3.0'], 10), V())
    open(os.path.join(T, 'VERSION'), 'w').write('9.3.0'); r = subprocess.run([sys.executable, 'tools/push.py', 'here'], cwd=T, env=ENV, capture_output=True, text=True); ok('direct update without GitHub', r.returncode == 0 and 'runs well' in r.stdout and ver().startswith('9.3.1-dev'), r.stdout + r.stderr)
    release('9.3.1'); J('/link/check', {}); ok('the real release then replaces the trial version', (up()['found'] or {}).get('version') == '9.3.1', up())
    sys.path.insert(0, T); sys.argv = ['x']; os.environ['RAUS_DATA'] = os.path.join(D, 'x'); import launch as LA
    for name in ('../evil.txt', '/evil.txt', 'a/../../evil', 'C:/evil', 'a\\b'):
        b = io.BytesIO(); z = zipfile.ZipFile(b, 'w'); i = zipfile.ZipInfo('x'); i.filename = name; z.writestr(i, 'x'); z.writestr('VERSION', '1.2.3'); z.close()
        try: LA.unpack(b.getvalue(), '1.2.3'); ok('bad file name refused: ' + name, False)
        except ValueError: ok('bad file name refused: ' + name, True)
    ok('versions in the right order', LA.order('1.2.0') < LA.order('1.10.0') and LA.order('1.2.0-dev5') < LA.order('1.2.0') and LA.order('1.2.0-dev5') > LA.order('1.1.9'))
finally:
    P = pids()
    if L: L.kill()
    for x in P:
        try: os.kill(x, 9)
        except OSError: pass
    srv.shutdown(); time.sleep(1); shutil.rmtree(D, ignore_errors=True)
print(f'\n{n - len(bad)} of {n} right'); [print('BAD:', b) for b in bad]; sys.exit(bool(bad))
