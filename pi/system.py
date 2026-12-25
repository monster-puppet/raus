"""Wi-Fi and switching off, with the tools of Raspberry Pi OS itself (nmcli and systemctl), as the normal user.
The Wi-Fi password can be typed on the touchscreen, or on a phone: then the machine opens its own small Wi-Fi for a few minutes."""
import glob, json, os, re, secrets, select, subprocess, threading, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
HERE = os.path.dirname(os.path.abspath(__file__)); PORT = int(os.environ.get('RAUS_NET_PORT', '8645')); EIGHTY = int(os.environ.get('RAUS_SIGN_PORT', '80')); MINUTES = 5
class Trouble(Exception): pass
def split(l):
    """one line of nmcli -t: fields with ':' between them, and '\\:' for a real one"""
    return [re.sub(r'\\(.)', r'\1', x) for x in re.split(r'(?<!\\)(?:\\\\)*:', l)]
def clean(ssid, password):
    ssid, password = str(ssid or ''), str(password or '')
    if not 1 <= len(ssid.encode()) <= 32 or re.search(r'[\x00-\x1f\x7f]', ssid): raise Trouble('Choose a Wi-Fi first.')
    if password and (not 8 <= len(password.encode()) <= 63 or re.search(r'[\x00-\x1f\x7f]', password)): raise Trouble('A Wi-Fi password has 8 to 63 characters.')
    return ssid, password

class Nmcli:
    """the real thing"""
    NEW, OK, OWN = 'raus-wifi-new', 'raus-wifi', 'raus-setup'
    def run(s, *a, give=None, wait=30, must=True):
        try: r = subprocess.run(['nmcli', *a], input=give, capture_output=True, text=True, timeout=wait, env=dict(os.environ, LC_ALL='C.UTF-8'))
        except FileNotFoundError: raise Trouble('This Pi has no NetworkManager. Set the Wi-Fi up in Raspberry Pi OS.')
        except subprocess.TimeoutExpired: raise Trouble('The Wi-Fi does not answer.')
        if must and r.returncode: raise Trouble('The Wi-Fi of the Pi refused this. ' + (r.stderr.strip().splitlines() or [''])[-1][:160])
        return r.stdout
    def device(s):
        for l in s.run('-t', '-f', 'DEVICE,TYPE,STATE', 'device').splitlines():
            d = split(l)
            if len(d) > 2 and d[1] == 'wifi': return d[0], d[2]
        raise Trouble('No Wi-Fi was found on this Pi.')
    def now(s):
        o = dict(ssid=None, wired=False)
        for l in s.run('-t', '-f', 'TYPE,STATE,CONNECTION', 'device').splitlines():
            d = split(l)
            if d[0] == 'ethernet' and d[1] == 'connected': o['wired'] = True
        for l in s.run('-t', '-f', 'ACTIVE,SSID', 'device', 'wifi', 'list', '--rescan', 'no', must=False).splitlines():
            d = split(l)
            if d[0] == 'yes': o['ssid'] = d[1]
        return o
    def scan(s):
        dev, state = s.device()
        if state == 'unavailable': raise Trouble('The Wi-Fi is switched off. Set the Wi-Fi country in Raspberry Pi OS.')
        best = {}
        for l in s.run('-t', '-f', 'SSID,SIGNAL,SECURITY', 'device', 'wifi', 'list', 'ifname', dev, '--rescan', 'yes').splitlines():
            d = split(l)
            if len(d) > 2 and d[0] and int(d[1] or 0) > best.get(d[0], dict(signal=-1))['signal']: best[d[0]] = dict(ssid=d[0], signal=int(d[1] or 0), open=d[2] in ('', '--'), company='802.1X' in d[2])
        return sorted(best.values(), key=lambda x: -x['signal'])
    def join(s, ssid, password, hidden=False):
        """a new connection is tried first. The old one stays until the new one works"""
        dev, _ = s.device(); old = next((d[0] for d in map(split, s.run('-t', '-f', 'NAME,TYPE,DEVICE', 'connection', 'show', '--active').splitlines()) if len(d) > 2 and d[2] == dev and d[0] != s.OWN), None)
        s.run('connection', 'delete', s.NEW, must=False); q = ['set 802-11-wireless.ssid ' + ssid] + (['set 802-11-wireless.hidden yes'] if hidden else []) + (['set 802-11-wireless-security.key-mgmt wpa-psk', 'set 802-11-wireless-security.psk ' + password] if password else []) + ['save persistent', 'quit']
        s.run('connection', 'edit', 'type', 'wifi', 'con-name', s.NEW, give='\n'.join(q) + '\n')          # through the input, so the password never stands in the list of programs
        try: s.run('--wait', '40', 'connection', 'up', s.NEW, 'ifname', dev, wait=50)
        except Trouble:
            s.run('connection', 'delete', s.NEW, must=False)
            if old: s.run('--wait', '20', 'connection', 'up', old, must=False)
            raise Trouble(f'Could not connect to “{ssid}”. ' + ('Is the password right?' if password else 'Does it need a password?'))
        s.run('connection', 'delete', s.OK, must=False); s.run('connection', 'modify', s.NEW, 'connection.id', s.OK, 'connection.autoconnect-priority', '10')
    def open(s, ssid, password):
        dev, _ = s.device(); s.run('connection', 'delete', s.OWN, must=False); s.run('device', 'wifi', 'hotspot', 'ifname', dev, 'con-name', s.OWN, 'ssid', ssid, 'password', password, wait=40); s.run('connection', 'modify', s.OWN, 'connection.autoconnect', 'no')
        for l in s.run('-t', '-f', 'IP4.ADDRESS', 'device', 'show', dev).splitlines(): return split(l)[1].split('/')[0]
        return '10.42.0.1'
    def close(s): s.run('connection', 'delete', s.OWN, must=False)
    def leads(s): return os.path.exists('/etc/NetworkManager/dnsmasq-shared.d/50-raus.conf')      # install.sh made every web address lead here while the own Wi-Fi is on
    def off(s, again=False):
        r = subprocess.run(['systemctl', 'reboot' if again else 'poweroff'], capture_output=True, text=True, timeout=20)
        if r.returncode: raise Trouble('The Pi did not allow this. Use the menu of Raspberry Pi OS.')
class Pretend:
    """for trying it out: the right password is coffee123"""
    L = [('Roastery', 86, 0), ('Guest', 71, 1), ('Kaffe & Bröd', 48, 0), ('Neighbour_5G', 23, 0)]
    def __init__(s): s.ssid = 'Roastery'; s.log = []
    def now(s): return dict(ssid=s.ssid, wired=False)
    def scan(s): time.sleep(.8); return [dict(ssid=a, signal=b, open=bool(c), company=False) for a, b, c in s.L]
    def join(s, ssid, password, hidden=False):
        time.sleep(2)
        if not next((o for a, _, o in s.L if a == ssid), 0) and password != 'coffee123': raise Trouble(f'Could not connect to “{ssid}”. Is the password right?')
        s.ssid = ssid
    def leads(s): return False
    def open(s, ssid, password): time.sleep(.6); s.ssid = None; return '127.0.0.1'
    def close(s): s.ssid = s.ssid or 'Roastery'
    def off(s, again=False): s.log.append('restart' if again else 'off')

class Net:
    """one thing at a time, in the background. The page asks how far it is"""
    def __init__(s, virtual=False): s.do = Pretend() if virtual else Nmcli(); s.lock = threading.Lock(); s.list = []; s.work = None; s.error = None; s.spot = None; s.srv = None; s.sign = None; s.done = None; s.seen = (0, None)
    def show(s):
        if not s.work and not s.spot and time.time() - s.seen[0] > 4:
            try: s.seen = (time.time(), s.do.now())
            except Trouble as e: s.seen = (time.time(), dict(ssid=None, wired=False, why=str(e)))
        o = s.spot; return dict(now=s.seen[1], list=s.list, work=s.work, error=s.error, done=s.done, spot=o and dict(ssid=o['ssid'], password=o['password'], url=o['url'], joined=o['joined'], itself=o['itself'], left=max(0, int(o['end'] - time.monotonic()))))
    def _go(s, name, f):
        with s.lock:
            if s.work: raise Trouble('Just a moment, still working on the Wi-Fi.')
            s.work, s.error, s.done = name, None, None
        def run():
            try: f()
            except Trouble as e: s.error = str(e)
            except Exception as e: s.error = 'The Wi-Fi could not be changed.'; print('wifi:', type(e).__name__, flush=True)
            finally: s.work = None; s.seen = (0, s.seen[1])
        threading.Thread(target=run, daemon=True).start()
    def scan(s):
        def f(): s.list = s.do.scan()
        s._go('scan', f)
    def join(s, ssid, password, hidden=False):
        ssid, password = clean(ssid, password)
        def f(): s._shut(); s.do.join(ssid, password, hidden); s.done = ssid
        s._go('join', f)
    def phone(s):
        """the machine's own Wi-Fi, with a page for the phone"""
        def f():
            s._shut()
            try: s.list = s.do.scan() or s.list             # first: it cannot look around while its own Wi-Fi is on
            except Trouble: pass
            name = 'RAUS-' + ''.join(secrets.choice('23456789ABCDEFGHJKLMNPQRSTUVWXYZ') for _ in range(4)); pw = ''.join(secrets.choice('23456789abcdefghjkmnpqrstuvwxyz') for _ in range(10)); key = secrets.token_urlsafe(12); ip = s.do.open(name, pw)
            try: s.srv = ThreadingHTTPServer((ip, PORT), type('Door', (Door,), dict(net=s, key=key)))
            except OSError: s.do.close(); raise Trouble('The page for the phone could not be opened. Try again.')
            s.srv.daemon_threads = True; threading.Thread(target=s.srv.serve_forever, daemon=True).start(); s.spot = o = dict(ssid=name, password=pw, url=(os.environ.get('RAUS_NET_URL') or f'http://{ip}:{PORT}') + '/' + key, joined=False, itself=False, end=time.monotonic() + MINUTES * 60)
            if s.do.leads():                               # the phone tests if there is internet, lands here, and opens the page by itself
                try: s.sign = ThreadingHTTPServer((ip, EIGHTY), type('Sign', (Sign,), dict(url=o['url']))); s.sign.daemon_threads = True; threading.Thread(target=s.sign.serve_forever, daemon=True).start(); o['itself'] = True
                except OSError: s.sign = None
            threading.Timer(MINUTES * 60, lambda: s.spot is o and not s.work and s.stop()).start()
        s._go('spot', f)
    def _shut(s):
        for x in (s.srv, s.sign):
            if x: x.shutdown(); x.server_close()
        s.srv = s.sign = None
        if s.spot: s.spot = None; s.do.close()
    def stop(s): s._go('stop', s._shut)
    def ask(s, d):
        w = d.get('do')
        if w == 'scan': s.scan()
        elif w == 'join': s.join(d.get('ssid'), d.get('password'), d.get('hidden') is True)
        elif w == 'phone': s.phone()
        elif w == 'stop': s.stop()
        elif w == 'clear': s.error = s.done = None
        else: raise Trouble('Unknown.')
class Screen:
    """turns the touchscreen really off. The page is black anyway; this also switches the light behind it off, where the Pi can do that.
    It only does so if it can feel a touch by itself: a screen that nobody can wake up would be worse than one that glows"""
    TRY = (('wlopm', '--off', '*'), ('wlopm', '--on', '*')), (('xset', 'dpms', 'force', 'off'), ('xset', 'dpms', 'force', 'on'))
    def __init__(s, virtual=False): s.virtual = virtual; s.dark = False; s.way = None; s.lock = threading.Lock(); s.inputs = '/dev/input/event*'
    def _run(s, a):
        try: return subprocess.run(list(a), capture_output=True, timeout=5).returncode == 0
        except Exception: return False
    def off(s):
        with s.lock:
            if s.dark: return
            s.dark = True
        if s.virtual: return
        f = []
        for p in glob.glob(s.inputs):
            try: f.append(os.open(p, os.O_RDONLY | os.O_NONBLOCK))
            except OSError: pass
        if not f: return
        s.way = next((w for w in s.TRY if s._run(w[0])), None); threading.Thread(target=s._feel, args=(f,), daemon=True).start()
    def _feel(s, f):
        time.sleep(.5)                                     # the touch that switched it off does not count
        for x in f:
            try:
                while os.read(x, 4096): pass
            except OSError: pass
        while s.dark and not select.select(f, [], [], .5)[0]: pass
        s.on()
        for x in f: os.close(x)
    def on(s):
        with s.lock:
            if not s.dark: return
            s.dark = False
        if s.way: s._run(s.way[1]); s.way = None
def qr(text):
    """a QR code as a picture"""
    import cv2, numpy as np
    a = cv2.QRCodeEncoder_create().encode(text); a = np.pad(a[~np.all(a == 255, 1)][:, ~np.all(a == 255, 0)], 3, constant_values=255); return cv2.imencode('.png', np.kron(a, np.ones((10, 10), np.uint8)))[1].tobytes()
def wifi_code(ssid, password): e = lambda x: re.sub(r'([\\;,:"])', r'\\\1', x); return f'WIFI:T:WPA;S:{e(ssid)};P:{e(password)};;'

class Sign(BaseHTTPRequestHandler):
    """answers every web address in the machine's own Wi-Fi with: the page is over there"""
    url = ''; timeout = 10
    def log_message(s, *a): pass
    def do_GET(s): s.send_response(302); s.send_header('Location', s.url); s.send_header('Cache-Control', 'no-store'); s.send_header('Content-Length', '0'); s.end_headers()
    do_HEAD = do_POST = do_GET
class Door(BaseHTTPRequestHandler):
    """what the phone sees in the machine's own Wi-Fi: one page, only with the key from the QR code"""
    net = None; key = ''; timeout = 20
    def log_message(s, *a): pass
    def out(s, b, kind='application/json', code=200):
        b = b if isinstance(b, bytes) else json.dumps(b).encode(); s.send_response(code)
        for k, v in (('Content-Type', kind), ('Content-Length', str(len(b))), ('Cache-Control', 'no-store'), ('X-Frame-Options', 'DENY'), ('Referrer-Policy', 'no-referrer')): s.send_header(k, v)
        s.end_headers(); s.wfile.write(b)
    def mine(s): p = s.path.split('?')[0].strip('/').split('/'); return secrets.compare_digest(p[0].encode(), s.key.encode()) and '/'.join(p[1:])
    def do_GET(s):
        w = s.mine()
        if w is False: return s.out(b'Scan the code on the machine.', 'text/plain', 404)
        if s.net.spot: s.net.spot['joined'] = True
        if w == '':
            with open(os.path.join(HERE, 'wifi.html'), 'rb') as f: return s.out(f.read(), 'text/html; charset=utf-8')
        if w == 'list': return s.out([x for x in s.net.list if not x['company']])
        if w == 'inter.woff2':
            with open(os.path.join(HERE, 'inter.woff2'), 'rb') as f: return s.out(f.read(), 'font/woff2')
        s.out(dict(error='unknown'), code=404)
    def do_POST(s):
        n = int(s.headers.get('Content-Length') or 0); body = s.rfile.read(min(n, 2000)); org = s.headers.get('Origin')
        if s.mine() != '' or n > 2000 or s.headers.get('Content-Type') != 'application/json' or org and org.split('//')[-1] != s.headers.get('Host'): return s.out(dict(error='not allowed'), code=403)
        try: d = json.loads(body); ssid, pw = clean(d.get('ssid'), d.get('password'))
        except Trouble as e: return s.out(dict(error=str(e)), code=400)
        except (ValueError, AttributeError): return s.out(dict(error='not allowed'), code=400)
        s.out(dict(error=None)); hidden = d.get('hidden') is True
        def later():
            try: s.net.join(ssid, pw, hidden)
            except Trouble as e: s.net.error = str(e)
        threading.Timer(1.5, later).start()                # let the answer reach the phone before its connection ends
