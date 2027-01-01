"""Wi-Fi and switching off, with a pretend nmcli that remembers what it was told. python tests/test_system.py"""
import http.client
import json
import os
import shutil
import tempfile
import time
import types
import urllib.error
import urllib.request

os.environ['RAUS_NET_PORT'] = '18645'
os.environ['RAUS_SIGN_PORT'] = '18080'

from helper import Checks, until

import cv2
import numpy as np

import system
import system.screen
import system.wifi

ok = Checks()


class FakeNmcli:
    """Behaves like nmcli on a Pi, as far as it is used here."""

    def __init__(self):
        self.calls = []
        self.connections = {'home': dict(ssid='Old', psk='x')}
        self.active = 'home'
        self.right = {'Roastery': 'coffee: 1\\2'}          # the right password of each Wi-Fi
        self.fails = None                                  # a command with this in it does not work

    def run(self, command, input=None, **more):
        command = command[1:] if command[0] == 'nmcli' else command
        self.calls.append((command, input))
        answer = lambda out='', code=0, error='': types.SimpleNamespace(stdout=out, returncode=code, stderr=error)
        line = ' '.join(command)
        if self.fails and self.fails in line:
            return answer(code=1, error='Error: this did not work')
        if command[0] == 'systemctl':
            return answer()
        if 'DEVICE,TYPE,STATE' in line:
            return answer('eth0:ethernet:unavailable\nwlan0:wifi:connected\nlo:loopback:unmanaged\n')
        if 'TYPE,STATE,CONNECTION' in line:
            return answer('ethernet:unavailable:\nwifi:connected:home\n')
        if 'ACTIVE,SSID' in line:
            return answer(f"yes:{self.connections[self.active]['ssid']}:64\nno:Other:90\n" if self.active else '')
        if 'SSID,SIGNAL,SECURITY' in line:
            return answer('Roastery:40:WPA2\nRoastery:80:WPA2\nCaf\\:e \\\\ 1:55:\n:90:WPA2\nOffice:70:WPA2 802.1X\n')
        if 'show --active' in line:
            return answer(f'{self.active}:802-11-wireless:wlan0\n' if self.active else '')
        if command[:2] == ['connection', 'delete']:
            self.connections.pop(command[2], None)
            self.active = None if self.active == command[2] else self.active
            return answer()
        if command[:2] == ['connection', 'edit']:
            wanted = dict(row.split(' ', 2)[1:] for row in input.splitlines() if row.startswith('set '))
            self.connections[command[-1]] = dict(ssid=wanted['802-11-wireless.ssid'], psk=wanted.get('802-11-wireless-security.psk', ''),
                                                 hidden=wanted.get('802-11-wireless.hidden'))
            return answer()
        if 'connection up' in line:
            name = command[command.index('up') + 1]
            connection = self.connections.get(name)
            good = connection and (connection['ssid'] == 'Old' or self.right.get(connection['ssid']) == connection['psk'])
            if good:
                self.active = name
            return answer() if good else answer(code=4, error='Error: secrets were required')
        if command[:2] == ['connection', 'modify']:
            if 'connection.id' in command:
                self.connections[command[command.index('connection.id') + 1]] = self.connections.pop(command[2])
                self.active = 'raus-wifi'
            return answer()
        if 'hotspot' in command:
            self.connections['raus-setup'] = dict(ssid=command[command.index('ssid') + 1])
            self.active = 'raus-setup'
            return answer()
        if 'GENERAL.TYPE,IP4.ADDRESS' in line:
            return answer('GENERAL.TYPE:ethernet\n\nGENERAL.TYPE:wifi\nIP4.ADDRESS[1]:192.168.68.77/22\n\n'
                          'GENERAL.TYPE:loopback\nIP4.ADDRESS[1]:127.0.0.1/8\n')
        if 'IP4.ADDRESS' in line:
            return answer('IP4.ADDRESS[1]:127.0.0.1/24\n')
        return answer(code=2, error='unknown ' + line)


fake = FakeNmcli()
system.wifi.subprocess = types.SimpleNamespace(run=fake.run, TimeoutExpired=TimeoutError)
net = system.Net()
done = lambda: until(lambda: not net.work)

# ---- on the touchscreen
ok('shows the Wi-Fi of now', net.show()['now']['ssid'] == 'Old')
ok('shows the address, but not the one of the Pi for itself', net.show()['now']['addresses'] == ['192.168.68.77'], net.show()['now'])
net.ask(dict(do='scan'))
done()
found = net.show()['list']
ok('finds networks, each once, strongest first',
   [(network['ssid'], network['signal']) for network in found] == [('Roastery', 80), ('Office', 70), ('Caf:e \\ 1', 55)], found)
ok('knows open and company networks', [network['open'] for network in found] == [False, False, True] and found[1]['company'])
net.ask(dict(do='join', ssid='Roastery', password='wrong word'))
done()
ok('wrong password: says so and goes back', 'password' in net.error and fake.active == 'home' and 'raus-wifi-new' not in fake.connections,
   (net.error, fake.active, fake.connections))
net.ask(dict(do='join', ssid='Roastery', password='coffee: 1\\2'))
done()
ok('right password', net.done == 'Roastery' and fake.active == 'raus-wifi' and net.show()['now']['ssid'] == 'Roastery', (net.error, fake.active))
ok('the other connections of the Pi stay', 'home' in fake.connections)
ok('password never in the list of programs', not any('coffee' in ' '.join(command) for command, _ in fake.calls))
for ssid, password in (('Roastery', 'short'), ('', 'longenough'), ('x' * 33, 'longenough'),
                       ('a\nset connection.permissions user:x', 'longenough'), ('Roastery', 'longenough\nquit'), ('Roastery', 'x' * 64)):
    try:
        net.ask(dict(do='join', ssid=ssid, password=password))
        ok('refused: ' + repr((ssid[:12], password[:12])), False)
    except system.Trouble:
        ok('refused: ' + repr((ssid[:12], password[:12])), True)

# ---- with the phone
net.ask(dict(do='phone'))
done()
spot = net.show()['spot']
ok('own Wi-Fi is open', spot and spot['ssid'].startswith('RAUS-') and fake.active == 'raus-setup', (spot, net.error))
PAGE = spot['url']
BASE = PAGE.rsplit('/', 1)[0]


def get(url, wish=None, **headers):
    data = None if wish is None else json.dumps(wish).encode()
    request = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json', **headers})
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


# The QR codes are read back. Not every OpenCV can read them: the one of Raspberry Pi OS 12 only finds them.
# The code for the word RAUS, square by square, tells which kind this computer has.
# OpenCV also misses about one clean code in a hundred at a given size, so a code is shown to it in several ways.
KNOWN = ('111111101011101111111', '100000100011001000001', '101110101101001011101', '101110101100101011101',
         '101110101001001011101', '100000100111101000001', '111111101010101111111', '000000000001100000000',
         '111100101111110011101', '011110000001111000010', '101000100111000001100', '001110001011001111110',
         '011101110110100100111', '000000001101001000001', '111111100101100100000', '100000100010000110101',
         '101110100100111111001', '101110101111001111110', '101110101110101100000', '100000101000010100100',
         '111111101100010010010')
known = np.array([[255 * (square == '0') for square in row] for row in KNOWN], np.uint8)
reader = cv2.QRCodeDetector()
picture = lambda png: cv2.imdecode(np.frombuffer(png, np.uint8), 0)


def views(png):
    """The code with more or less white around it, larger and smaller."""
    code = picture(png)
    for rim, size in ((0, 1), (40, 1), (40, 0.75), (40, 0.5), (100, 1), (100, 0.7), (20, 1.3), (60, 0.6)):
        larger = cv2.copyMakeBorder(code, rim, rim, rim, rim, cv2.BORDER_CONSTANT, value=255)
        yield cv2.resize(larger, None, fx=size, fy=size, interpolation=cv2.INTER_AREA)


if reader.detectAndDecode(np.kron(np.pad(known, 4, constant_values=255), np.ones((10, 10), np.uint8)))[0] == 'RAUS':
    shows = lambda png, text: any(reader.detectAndDecode(view)[0] == text for view in views(png))
else:
    print('    the OpenCV of this computer cannot read QR codes: they are only looked for, and one is compared with a known code')
    as_always = np.array_equal(picture(system.qr('RAUS'))[35:-30:10, 35:-30:10], known)
    shows = lambda png, text: as_always and any(reader.detect(view)[0] for view in views(png))
ok('code for the phone opens the page', shows(system.qr(PAGE), PAGE))
code = system.wifi_code(spot['ssid'], spot['password'])
ok('code for the Wi-Fi', shows(system.qr(code), code) and code == f"WIFI:T:WPA;S:{spot['ssid']};P:{spot['password']};;", code)
ok('odd characters in the code', system.wifi_code('a;b', 'c:d\\e') == 'WIFI:T:WPA;S:a\\;b;P:c\\:d\\\\e;;')
ok('nothing without the key', get(BASE + '/')[0] == 404 and get(BASE + '/wrong/list')[0] == 404
   and get(BASE + '/wrong', dict(ssid='Roastery', password='12345678'))[0] == 403)
ok('not used yet', not net.show()['spot']['joined'])
ok('page and list', b'Which Wi-Fi' in get(PAGE)[1] and [network['ssid'] for network in json.loads(get(PAGE + '/list')[1])] == ['Roastery', 'Caf:e \\ 1'])
ok('screen shows that the phone is there', net.show()['spot']['joined'])
ok('phone: too short', get(PAGE, dict(ssid='Roastery', password='123'))[0] == 400)
ok('phone: another website', get(PAGE, dict(ssid='Roastery', password='12345678'), Origin='http://evil.example')[0] == 403)
ok('phone: nonsense', get(PAGE, [1])[0] == 400)


def with_length(length):
    """The answer to a wish that says this about its own length."""
    phone = http.client.HTTPConnection('127.0.0.1', 18645, timeout=5)
    try:
        phone.putrequest('POST', PAGE[len(BASE):])
        phone.putheader('Content-Type', 'application/json')
        phone.putheader('Content-Length', length)
        phone.endheaders()
        return phone.getresponse().status
    except (http.client.HTTPException, OSError) as error:
        return type(error).__name__
    finally:
        phone.close()


ok('phone: a length that is no number', with_length('many') == 403, with_length('many'))
ok('phone: right password', get(PAGE, dict(ssid='Roastery', password='coffee: 1\\2'))[0] == 200)
ok('machine changes over and closes its own Wi-Fi',
   until(lambda: net.done == 'Roastery') and net.spot is None and 'raus-setup' not in fake.connections and fake.active == 'raus-wifi',
   (net.error, fake.active))
try:
    get(PAGE)
    ok('page is closed afterwards', False)
except (urllib.error.URLError, OSError):
    ok('page is closed afterwards', True)

net.pi.leads = lambda: True
net.ask(dict(do='phone'))
done()
spot = net.show()['spot']


class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def test_for_internet(path):
    """What a phone does when it has joined a Wi-Fi."""
    try:
        urllib.request.build_opener(Stay).open('http://127.0.0.1:18080' + path, timeout=5)
        return None
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get('Location')


ok('one code is enough: iPhone and Android are led to the page',
   spot['itself'] and all(test_for_internet(path) == (302, spot['url']) for path in ('/hotspot-detect.html', '/generate_204')),
   (spot, net.error))
net.pi.leads = lambda: False
net.ask(dict(do='stop'))
done()
net.ask(dict(do='phone'))
done()
ok('without the installer: two codes', not net.show()['spot']['itself'])
net.ask(dict(do='stop'))
done()
ok('cancel closes it', net.spot is None and 'raus-setup' not in fake.connections)
net.MINUTES = 0.01
net.ask(dict(do='phone'))
done()
ok('closes by itself', until(lambda: net.spot is None) and 'raus-setup' not in fake.connections)
done()
net.ask(dict(do='phone'))
done()
net.work = 'scan'                                          # the Wi-Fi is busy at the moment at which the time is up
time.sleep(1.2)
still_open = net.spot is not None
net.work = None
ok('busy when the time is up: closes right after', still_open and until(lambda: net.spot is None) and 'raus-setup' not in fake.connections)
done()
fake.fails = 'connection.autoconnect'
net.ask(dict(do='phone'))
done()
fake.fails = None
ok('an own Wi-Fi that did not open completely is closed again', bool(net.error) and net.spot is None and 'raus-setup' not in fake.connections,
   (net.error, list(fake.connections)))
net.ask(dict(do='clear'))
net.pi.off()
net.pi.off(True)
ok('switch off and restart',
   [command for command, _ in fake.calls if command[0] == 'systemctl'] == [['systemctl', 'poweroff'], ['systemctl', 'reboot']])

# ---- the screen
folder = tempfile.mkdtemp()
commands = []
works = ['xset']                       # the tools that this pretend Pi has


def run(command, **more):
    commands.append(command)
    return types.SimpleNamespace(returncode=0 if command[0] in works else 1)


system.screen.subprocess = types.SimpleNamespace(run=run, TimeoutExpired=TimeoutError)
from system.screen import real_touch
with tempfile.TemporaryDirectory() as desk:
    ok('no desktop settings: nothing happens', real_touch(desk) is False and not os.listdir(desk))
    line = '<touch deviceName="A (USB 3-1)" mapToOutput="HDMI-A-1" mouseEmulation="%s"/>\n<mouse mouseEmulation="yes"/>'
    with open(os.path.join(desk, 'rc.xml'), 'w', encoding='utf-8') as f:
        f.write(line % 'yes')
    real_touch(desk)
    with open(os.path.join(desk, 'rc.xml'), encoding='utf-8') as f:
        ok('a finger on the touchscreen is no mouse, and nothing else changes', f.read() == line % 'no')
    ok('and only once', real_touch(desk) is False)
    ok('the desktop is told once', os.name == 'nt' or [command[0] for command in commands] == ['pkill'], commands)
    del commands[:]

screen = system.Screen()
screen.inputs = folder + '/none*'
screen.off()
ok('no way to feel a touch: the screen is only black, not off', screen.dark and not commands)
screen.on()
ok('and comes back', not screen.dark and not commands)
if os.name != 'nt':
    os.mkfifo(folder + '/event0')
    touch = os.open(folder + '/event0', os.O_RDWR | os.O_NONBLOCK)
    screen.inputs = folder + '/event*'
    screen.off()
    ok('screen off, second way if the first is missing', [command[0] for command in commands] == ['wlopm', 'xset'] and commands[-1][-1] == 'off', commands)
    os.write(touch, b'x' * 24)
    time.sleep(0.9)
    ok('the touch that switched it off does not wake it', screen.dark)
    os.write(touch, b'x' * 24)
    ok('the next touch does', until(lambda: not screen.dark) and commands[-1][-1] == 'on', commands)
    screen.off()
    screen.on()
    ok('woken by the program', commands[-1][-1] == 'on' and not screen.dark)

    def run_and_wake(command, **more):
        """Somebody wakes the screen at the very moment at which it is being switched off."""
        answer = run(command, **more)
        if command[0] in works and command[-1] == 'off':
            screen.on()
        return answer

    system.screen.subprocess.run = run_and_wake
    del commands[:]
    screen.off()
    ok('woken while it was going off: it is on', not screen.dark and [command[-1] for command in commands if command[0] in works] == ['off', 'on'], commands)
system.screen.subprocess.run = run
note = os.path.join(folder, 'dark')
before = system.Screen(True, note)
before.off()
after = system.Screen(True, note)
after.resume()
ok('the program starts again: a dark screen stays dark', after.dark)
after.on()
again = system.Screen(True, note)
again.resume()
ok('and one that was on stays on', not again.dark and not os.path.exists(note))
again.off()
system.screen.this_start = lambda: 'the Pi was switched on again'
again = system.Screen(True, note)
again.resume()
ok('after switching the Pi on it is bright', not again.dark and not os.path.exists(note))
shutil.rmtree(folder, ignore_errors=True)
ok.end()
