"""Wi-Fi and switching off, with a pretend nmcli that remembers what it was told. python test_system.py"""
import json, os, sys, time, types, urllib.error, urllib.request
os.environ['RAUS_NET_PORT'] = '18645'; os.environ['RAUS_SIGN_PORT'] = '18080'
import system as S
bad = []; n = 0
def ok(what, x, more=''):
    global n; n += 1; print('ok ' if x else 'BAD', what, more if not x else '')
    if not x: bad.append(what)
def until(f, sec=8):
    e = time.time() + sec
    while time.time() < e:
        if f(): return True
        time.sleep(.02)
class Fake:
    """behaves like nmcli on a Pi, as far as it is used here"""
    def __init__(s): s.calls = []; s.con = {'home': dict(ssid='Old', psk='x')}; s.active = 'home'; s.right = {'Roastery': 'coffee: 1\\2'}; s.dead = False
    def run(s, a, input=None, **k):
        a = a[1:] if a[0] == 'nmcli' else a; s.calls.append((a, input)); r = lambda o='', c=0, e='': types.SimpleNamespace(stdout=o, returncode=c, stderr=e); j = ' '.join(a)
        if a[0] == 'systemctl': return r()
        if 'DEVICE,TYPE,STATE' in j: return r('eth0:ethernet:unavailable\nwlan0:wifi:connected\nlo:loopback:unmanaged\n')
        if 'TYPE,STATE,CONNECTION' in j: return r('ethernet:unavailable:\nwifi:connected:home\n')
        if 'ACTIVE,SSID' in j: return r(f"yes:{s.con[s.active]['ssid']}\nno:Other\n" if s.active else '')
        if 'SSID,SIGNAL,SECURITY' in j: return r('Roastery:40:WPA2\nRoastery:80:WPA2\nCaf\\:e \\\\ 1:55:\n:90:WPA2\nOffice:70:WPA2 802.1X\n')
        if 'show --active' in j: return r(f'{s.active}:802-11-wireless:wlan0\n' if s.active else '')
        if a[:2] == ['connection', 'delete']: s.con.pop(a[2], None); s.active = None if s.active == a[2] else s.active; return r()
        if a[:2] == ['connection', 'edit']:
            c = dict(l.split(' ', 2)[1:] for l in input.splitlines() if l.startswith('set ')); s.con[a[-1]] = dict(ssid=c['802-11-wireless.ssid'], psk=c.get('802-11-wireless-security.psk', ''), hidden=c.get('802-11-wireless.hidden')); return r()
        if 'connection up' in j:
            m = a[a.index('up') + 1]; c = s.con.get(m); good = c and (c['ssid'] == 'Old' or s.right.get(c['ssid']) == c['psk'])
            if good: s.active = m
            return r() if good else r(c=4, e='Error: secrets were required')
        if a[:2] == ['connection', 'modify']:
            if 'connection.id' in a: s.con[a[a.index('connection.id') + 1]] = s.con.pop(a[2]); s.active = 'raus-wifi'
            return r()
        if 'hotspot' in a: s.con['raus-setup'] = dict(ssid=a[a.index('ssid') + 1]); s.active = 'raus-setup'; return r()
        if 'IP4.ADDRESS' in j: return r('IP4.ADDRESS[1]:127.0.0.1/24\n')
        return r(c=2, e='unknown ' + j)
F = Fake(); S.subprocess = types.SimpleNamespace(run=F.run, TimeoutExpired=TimeoutError); N = S.Net(); done = lambda: until(lambda: not N.work)
ok('shows the Wi-Fi of now', N.show()['now']['ssid'] == 'Old'); N.ask(dict(do='scan')); done(); L = N.show()['list']; ok('finds networks, each once, strongest first', [(x['ssid'], x['signal']) for x in L] == [('Roastery', 80), ('Office', 70), ('Caf:e \\ 1', 55)], L); ok('knows open and company networks', [x['open'] for x in L] == [False, False, True] and L[1]['company'])
N.ask(dict(do='join', ssid='Roastery', password='wrong word')); done(); ok('wrong password: says so and goes back', 'password' in N.error and F.active == 'home' and 'raus-wifi-new' not in F.con, (N.error, F.active, F.con))
N.ask(dict(do='join', ssid='Roastery', password='coffee: 1\\2')); done(); ok('right password', N.done == 'Roastery' and F.active == 'raus-wifi' and N.show()['now']['ssid'] == 'Roastery', (N.error, F.active)); ok('the other connections of the Pi stay', 'home' in F.con); ok('password never in the list of programs', not any('coffee' in ' '.join(a) for a, _ in F.calls))
for a, b in (('Roastery', 'short'), ('', 'longenough'), ('x' * 33, 'longenough'), ('a\nset connection.permissions user:x', 'longenough'), ('Roastery', 'longenough\nquit'), ('Roastery', 'x' * 64)):
    try: N.ask(dict(do='join', ssid=a, password=b)); ok('refused: ' + repr((a[:12], b[:12])), False)
    except S.Trouble: ok('refused: ' + repr((a[:12], b[:12])), True)
# ---- with the phone
N.ask(dict(do='phone')); done(); o = N.show()['spot']; ok('own Wi-Fi is open', o and o['ssid'].startswith('RAUS-') and F.active == 'raus-setup', (o, N.error)); U = o['url']; B = U.rsplit('/', 1)[0]
def get(u, d=None, **h):
    try:
        with urllib.request.urlopen(urllib.request.Request(u, data=None if d is None else json.dumps(d).encode(), headers={'Content-Type': 'application/json', **h}), timeout=5) as r: return r.status, r.read()
    except urllib.error.HTTPError as e: return e.code, e.read()
import cv2, numpy as np
R = cv2.QRCodeDetector(); see = lambda b: R.detectAndDecode(cv2.imdecode(np.frombuffer(b, np.uint8), 0))[0]
ok('code for the phone opens the page', see(S.qr(U)) == U); w = S.wifi_code(o['ssid'], o['password']); ok('code for the Wi-Fi', see(S.qr(w)) == w and w == f"WIFI:T:WPA;S:{o['ssid']};P:{o['password']};;", w); ok('odd characters in the code', S.wifi_code('a;b', 'c:d\\e') == 'WIFI:T:WPA;S:a\\;b;P:c\\:d\\\\e;;')
ok('nothing without the key', get(B + '/')[0] == 404 and get(B + '/wrong/list')[0] == 404 and get(B + '/wrong', dict(ssid='Roastery', password='12345678'))[0] == 403); ok('not used yet', not N.show()['spot']['joined']); ok('page and list', b'Which Wi-Fi' in get(U)[1] and [x['ssid'] for x in json.loads(get(U + '/list')[1])] == ['Roastery', 'Caf:e \\ 1']); ok('screen shows that the phone is there', N.show()['spot']['joined'])
ok('phone: too short', get(U, dict(ssid='Roastery', password='123'))[0] == 400); ok('phone: another website', get(U, dict(ssid='Roastery', password='12345678'), Origin='http://evil.example')[0] == 403); ok('phone: nonsense', get(U, [1])[0] == 400)
ok('phone: right password', get(U, dict(ssid='Roastery', password='coffee: 1\\2'))[0] == 200); ok('machine changes over and closes its own Wi-Fi', until(lambda: N.done == 'Roastery') and N.spot is None and 'raus-setup' not in F.con and F.active == 'raus-wifi', (N.error, F.active))
try: get(U); ok('page is closed afterwards', False)
except (urllib.error.URLError, OSError): ok('page is closed afterwards', True)
N.do.leads = lambda: True; N.ask(dict(do='phone')); done(); o = N.show()['spot']
class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(s, *a): return None
def test_for_internet(p):
    try: urllib.request.build_opener(Stay).open('http://127.0.0.1:18080' + p, timeout=5); return None
    except urllib.error.HTTPError as e: return e.code, e.headers.get('Location')
ok('one code is enough: iPhone and Android are led to the page', o['itself'] and all(test_for_internet(p) == (302, o['url']) for p in ('/hotspot-detect.html', '/generate_204')), (o, N.error)); N.do.leads = lambda: False
N.ask(dict(do='stop')); done(); N.ask(dict(do='phone')); done(); ok('without the installer: two codes', not N.show()['spot']['itself']); N.ask(dict(do='stop')); done(); ok('cancel closes it', N.spot is None and 'raus-setup' not in F.con)
S.MINUTES = .01; N.ask(dict(do='phone')); done(); ok('closes by itself', until(lambda: N.spot is None) and 'raus-setup' not in F.con)
N.do.off(); N.do.off(True); ok('switch off and restart', [a for a, _ in F.calls if a[0] == 'systemctl'] == [['systemctl', 'poweroff'], ['systemctl', 'reboot']])
# ---- the screen
import tempfile
D = tempfile.mkdtemp(); C = []; good = ['xset']; S.subprocess = types.SimpleNamespace(run=lambda a, **k: (C.append(a), types.SimpleNamespace(returncode=0 if a[0] in good else 1))[1], TimeoutExpired=TimeoutError)
Z = S.Screen(); Z.inputs = D + '/none*'; Z.off(); ok('no way to feel a touch: the screen is only black, not off', Z.dark and not C); Z.on(); ok('and comes back', not Z.dark and not C)
if os.name != 'nt':
    os.mkfifo(D + '/event0'); hold = os.open(D + '/event0', os.O_RDWR | os.O_NONBLOCK); Z.inputs = D + '/event*'; Z.off(); ok('screen off, second way if the first is missing', [c[0] for c in C] == ['wlopm', 'xset'] and C[-1][-1] == 'off', C); os.write(hold, b'x' * 24); time.sleep(.9); ok('the touch that switched it off does not wake it', Z.dark); os.write(hold, b'x' * 24); ok('the next touch does', until(lambda: not Z.dark) and C[-1][-1] == 'on', C); Z.off(); Z.on(); ok('woken by the program', C[-1][-1] == 'on' and not Z.dark)
print(f'\n{n - len(bad)} of {n} right'); sys.exit(bool(bad))
