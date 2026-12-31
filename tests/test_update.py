"""Updating from beginning to end on this PC, with a pretend GitHub and a pretend machine. python tests/test_update.py"""
import base64
import functools
import http.client
import http.server
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from helper import TOP, Checks, until

ok = Checks()
WORK = tempfile.mkdtemp(prefix='raus_up_')
MACHINE = os.path.join(WORK, 'raus')           # the software as it is installed on the pretend machine
GITHUB = os.path.join(WORK, 'web')             # what the pretend GitHub offers
PORTS = (17642, 17643, 17644)
GITHUB_PORT = 17700
os.makedirs(GITHUB)
shutil.copytree(TOP, MACHINE, ignore=shutil.ignore_patterns('__pycache__', '.git', 'batches*', '*.db'))


def secret_of(key):
    return base64.b64encode(key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())).decode()


def public_of(key):
    return base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()


OUR_KEY = ed25519.Ed25519PrivateKey.generate()
ENV = dict(os.environ, RAUS_DATA=os.path.join(WORK, 'data'), RAUS_PORTS=','.join(map(str, PORTS)),
           RAUS_UPDATE_URL=f'http://127.0.0.1:{GITHUB_PORT}/', RAUS_UPDATE_KEY=public_of(OUR_KEY), RAUS_WAIT='25', RAUS_CALM='4', RAUS_QUIET='4', RAUS_EVERY='15')


def ask(path, wish=None):
    """What the control program answers; {} if it does not."""
    data = None if wish is None else json.dumps(wish).encode()
    request = urllib.request.Request(f'http://127.0.0.1:{PORTS[0]}{path}', data=data, headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            return json.load(answer)
    except urllib.error.HTTPError as error:
        return json.load(error)
    except (OSError, ValueError, http.client.HTTPException):       # also: stopped in the middle of its answer
        return {}


def running_version():
    return ask('/state').get('version')


def update():
    """What the machine knows about updates."""
    return ask('/link/state').get('update') or {}


def release(version, key=OUR_KEY, change=None, spoil=None):
    """Makes a release the way GitHub does it."""
    source = os.path.join(WORK, 'src')
    shutil.rmtree(source, ignore_errors=True)
    shutil.copytree(MACHINE, source, ignore=shutil.ignore_patterns('__pycache__'))
    with open(os.path.join(source, 'VERSION'), 'w') as f:
        f.write(version)
    with open(os.path.join(source, 'CHANGES.md'), 'w') as f:
        f.write(f'# Changes\n\n## {version}\n- Test of {version}\n\n## 0.0.1\n- old\n')
    if change:
        change(source)
    made = subprocess.run([sys.executable, 'tools/package.py', GITHUB], cwd=source, capture_output=True, text=True,
                          env=dict(ENV, RAUS_SIGNING_KEY=secret_of(key), RAUS_UPDATE_KEY=public_of(key), GITHUB_REF_NAME='v' + version))
    assert made.returncode == 0, made.stderr
    if spoil:
        spoil()


def changed(file, old, new):
    """For release(): the same software with one place changed."""
    def change(source):
        path = os.path.join(source, file)
        with open(path, encoding='utf-8') as f:
            text = f.read()
        assert old in text, f'{file} has no {old!r}'
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text.replace(old, new, 1))
    return change


# Two kinds of broken versions: one whose control program ends at once, and one whose connection program never answers.
DOES_NOT_START = changed('pi/web.py', 'def main():\n', 'def main():\n    raise SystemExit("broken")\n')
CONNECTIONS_HANG = changed('pi/raus/program.py', '    async def run(self):\n', '    async def run(self):\n        await asyncio.sleep(1e6)\n')


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


github = http.server.ThreadingHTTPServer(('127.0.0.1', GITHUB_PORT), functools.partial(Quiet, directory=GITHUB))
threading.Thread(target=github.serve_forever, daemon=True).start()
launcher = None


def launch():
    global launcher
    launcher = subprocess.Popen([sys.executable, 'launch.py', 'virtual'], cwd=MACHINE, env=ENV)


def listening():
    """The programs that listen now, to pull their plug: their process numbers."""
    if os.name != 'nt':
        listed = subprocess.run(['ss', '-ltnp'], capture_output=True, text=True).stdout
        return {int(number) for line in listed.splitlines() if any(f'127.0.0.1:{port} ' in line for port in PORTS)
                for number in re.findall(r'pid=(\d+)', line)}
    listed = subprocess.run(['netstat', '-ano'], capture_output=True, text=True).stdout
    return {int(line.split()[-1]) for line in listed.splitlines() if 'LISTEN' in line and any(f'127.0.0.1:{port} ' in line for port in PORTS)}


def installed():
    """The versions that the machine keeps, without the one it began with."""
    return sorted(name for name in os.listdir(os.path.join(ENV['RAUS_DATA'], 'app')) if name[0] == '9')


try:
    launch()
    with open(os.path.join(MACHINE, 'VERSION')) as f:
        first = f.read().strip()
    ok('launcher starts both programs', until(lambda: running_version() == first and update().get('able'), 40, 0.3))
    ask('/link/check', {})
    ok('no release yet: no error', update()['found'] is None and update()['error'] is None, update())
    ask('/profile', dict(id='standard', settings=dict(strict=2)))

    release('9.0.0', key=ed25519.Ed25519PrivateKey.generate())
    ask('/link/check', {})
    ok('wrong signature: refused', update()['found'] is None and 'not signed' in (update()['error'] or ''), update())

    release('0.0.5')
    ask('/link/check', {})
    ok('older version: not offered', update()['found'] is None and update()['error'] is None, update())

    def one_more_byte():
        with open(os.path.join(GITHUB, 'raus-9.0.0.zip'), 'ab') as f:
            f.write(b'x')

    release('9.0.0', spoil=one_more_byte)
    ask('/link/check', {})
    found = update()
    ok('new version is offered with its notes', found['found'] and found['found']['version'] == '9.0.0' and 'Test of 9.0.0' in found['found']['notes'],
       found)
    ask('/link/install', dict(version='9.0.0'))
    ok('changed file: refused', until(lambda: 'damaged' in (update().get('error') or ''), 40, 0.3) and running_version() == first, update())
    ok('another version than the shown one: refused', 'error' in ask('/link/install', dict(version='9.0.1')))

    release('9.0.0')
    ask('/link/check', {})
    ask('/start', dict(job='sort'))
    time.sleep(1)
    ok('not while it sorts', 'finished' in str(ask('/link/install', dict(version='9.0.0')).get('error')))
    ask('/stop', {})
    until(lambda: ask('/state')['state'] == 'idle', 40, 0.3)
    ask('/link/install', dict(version='9.0.0'))
    ok('installs', until(lambda: running_version() == '9.0.0', 40, 0.3))
    ok('and is confirmed after a trial', until(lambda: 'is installed' in (update().get('note') or '') and not update()['trial'], 40, 0.3), update())
    profile = next(profile for profile in ask('/state')['profiles'] if profile['id'] == 'standard')
    ok('beans and settings are still there', profile['settings']['strict'] == 2, profile)
    ok('nothing left to install', update()['found'] is None)
    ok('and it says what it has brought', update()['notes'] == '- Test of ' + running_version(), update())

    release('9.1.0', change=DOES_NOT_START)
    ask('/link/check', {})
    ask('/link/install', dict(version='9.1.0'))
    ok('version that does not start: goes back',
       until(lambda: 'did not work' in (update().get('note') or ''), 80, 0.3) and running_version() == '9.0.0', update())
    ok('and warns next time', update()['found']['failed'])

    release('9.2.0', change=CONNECTIONS_HANG)
    ask('/link/check', {})
    ask('/link/install', dict(version='9.2.0'))
    until(lambda: running_version() == '9.2.0', 40, 0.3)
    ok('version whose connections hang: goes back',
       until(lambda: running_version() == '9.0.0' and 'did not work' in (update().get('note') or ''), 80, 0.3), update())

    release('9.3.0')
    ask('/link/check', {})
    ask('/link/install', dict(version='9.3.0'))
    until(lambda: running_version() == '9.3.0' and update().get('version') == '9.3.0' and len(listening()) == 2, 40, 0.3)
    programs = listening()
    launcher.kill()
    for number in programs:
        os.kill(number, 9)
    time.sleep(1)
    launch()
    ok('power cut in the middle of the trial: carries on',
       until(lambda: running_version() == '9.3.0' and 'is installed' in (update().get('note') or ''), 40, 0.3), update())
    ok('keeps only this version and the one before', until(lambda: installed() == ['9.0.0', '9.3.0'], 10, 0.3), installed())

    with open(os.path.join(MACHINE, 'VERSION'), 'w') as f:
        f.write('9.3.0')
    pushed = subprocess.run([sys.executable, 'tools/push.py', 'here'], cwd=MACHINE, env=ENV, capture_output=True, text=True)
    ok('direct update without GitHub', pushed.returncode == 0 and 'runs well' in pushed.stdout and running_version().startswith('9.3.1-dev'),
       pushed.stdout + pushed.stderr)
    release('9.3.1')
    ask('/link/check', {})
    ok('the real release then replaces the trial version', (update()['found'] or {}).get('version') == '9.3.1', update())

    # ---- without asking
    time.sleep(6)
    ok('switched off: a new version waits for the owner', running_version().startswith('9.3.1-dev') and update()['auto'] is False, update())
    ask('/start', dict(job='sort'))
    until(lambda: ask('/state').get('state') == 'running', 20, 0.2)
    ask('/link/auto', dict(on=True))
    time.sleep(7)
    ok('switched on: not while it sorts', update()['auto'] and update()['work'] is None and running_version().startswith('9.3.1-dev'), update())
    ask('/stop', {})
    until(lambda: ask('/state').get('state') == 'idle', 40, 0.3)
    for _ in range(7):
        ask('/used', {})
        time.sleep(1)
    ok('and not while somebody uses the page', update()['work'] is None and running_version().startswith('9.3.1-dev'), update())
    ask('/screen', dict(on=False))
    ok('then it installs by itself what was found before', until(lambda: running_version() == '9.3.1', 40, 0.3))
    ok('says so, and the screen is still dark', until(lambda: update().get('itself') and not update()['trial'], 40, 0.3)
       and ask('/state')['dark'], (update(), ask('/state').get('dark')))
    ok('the choice is kept', update()['auto'] is True)

    release('9.4.0', key=ed25519.Ed25519PrivateKey.generate())
    ask('/link/check', {})
    time.sleep(7)
    ok('a wrong signature is refused here too', update()['found'] is None and running_version() == '9.3.1', update())

    release('9.4.0', change=DOES_NOT_START)
    ask('/link/check', {})
    until(lambda: 'did not work' in (update().get('note') or ''), 80, 0.3)
    ok('a version that does not start: goes back', running_version() == '9.3.1', update())
    ask('/link/check', {})
    time.sleep(8)
    ok('and is not tried a second time', update()['found']['failed'] and update()['work'] is None and running_version() == '9.3.1', update())
    release('9.5.0')
    ask('/link/check', {})
    ok('but the next one is', until(lambda: running_version() == '9.5.0', 40, 0.3))
    until(lambda: update() and not update()['trial'], 40, 0.3)
    release('9.6.0')
    ok('a new version is found and installed without anybody asking', until(lambda: running_version() == '9.6.0', 90, 0.3), update())

    # ---- the launcher itself
    sys.path.insert(0, MACHINE)
    sys.argv = ['x']
    os.environ['RAUS_DATA'] = os.path.join(WORK, 'x')
    import launch as launcher_code
    for name in ('../evil.txt', '/evil.txt', 'a/../../evil', 'C:/evil', 'a\\b'):
        package = io.BytesIO()
        with zipfile.ZipFile(package, 'w') as archive:
            entry = zipfile.ZipInfo('x')
            entry.filename = name
            archive.writestr(entry, 'x')
            archive.writestr('VERSION', '1.2.3')
        try:
            launcher_code.unpack(package.getvalue(), '1.2.3')
            ok('bad file name refused: ' + name, False)
        except ValueError:
            ok('bad file name refused: ' + name, True)
    order = launcher_code.order
    ok('versions in the right order', order('1.2.0') < order('1.10.0') and order('1.2.0-dev5') < order('1.2.0') and order('1.2.0-dev5') > order('1.1.9'))
finally:
    programs = listening()
    if launcher:
        launcher.kill()
    for number in programs:
        try:
            os.kill(number, 9)
        except OSError:
            pass
    github.shutdown()
    time.sleep(1)
    shutil.rmtree(WORK, ignore_errors=True)
ok.end()
