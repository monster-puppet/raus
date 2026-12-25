"""runs pico/app.py on a pretend Pico: timing, limits, heartbeat"""
import sys, types, time, threading, queue, os, tempfile, hashlib, base64
T0 = time.perf_counter(); us = lambda: int((time.perf_counter() - T0) * 1e6) & 0x3FFFFFFF
time.ticks_us = us; time.ticks_ms = lambda: us() // 1000
time.ticks_diff = lambda a, b: ((a - b + 0x20000000) & 0x3FFFFFFF) - 0x20000000; time.ticks_add = lambda a, b: (a + b) & 0x3FFFFFFF
log = []; ADCV = [0.5]; resets = []
class Pin:
    OUT = 1
    def __init__(s, n, m=None, value=0): s.n, s.v = n, value
    def value(s, v=None):
        if v is None: return s.v
        if v != s.v: log.append((us(), s.n, v))
        s.v = v
class PWM:
    def __init__(s, p): s.p = p; s.f = s.d = 0
    def freq(s, f): s.f = f
    def duty_u16(s, d): s.d = d; log.append((us(), 'pwm%d' % s.p.n, s.f, d / 65535))
class ADC:
    def __init__(s, n): pass
    def read_u16(s): return int(ADCV[0] / 1.5 / 3.3 * 65535)
sys.modules['machine'] = types.SimpleNamespace(Pin=Pin, PWM=PWM, ADC=ADC, reset=lambda: resets.append(1), WDT=lambda timeout: types.SimpleNamespace(feed=lambda: None))
sys.modules['_thread'] = types.SimpleNamespace(start_new_thread=lambda f, a: threading.Thread(target=f, args=a, daemon=True).start())
Q = queue.Queue(); real = sys.stdout; out = []
class In:
    def read(s, n): return Q.get()
class Poll:
    def register(s, *a): pass
    def poll(s, t):
        if not Q.empty(): return [1]
        time.sleep(.0002); return []
sys.modules['select'] = types.SimpleNamespace(poll=Poll, POLLIN=1); sys.stdin = In(); src = open('pico/app.py').read() + '\nmain()'; os.chdir('pico')
ns = {'print': lambda *a: out.append(' '.join(map(str, a))), '__name__': 'pico'}
sys.setswitchinterval(.0005); threading.Thread(target=lambda: exec(compile(src, 'main.py', 'exec'), ns), daemon=True).start(); time.sleep(.3)
say = lambda l: [Q.put(c) for c in l + '\n']
def ok(n, c): real.write(f"{'ok ' if c else 'BAD'} {n}\n")
say('T 1'); time.sleep(.1); ok('clock answers', any(x.startswith('T 1 ') for x in out))
log.clear(); t = us(); say(f'F 1 {t + 50000} 12000'); say(f'F 2 {t + 52000} 500000'); time.sleep(.25)
a = [e[0] - t for e in log if e[1] == 3]; b = [e[0] - t for e in log if e[1] == 4]
ok(f'puff on time (50 ms -> {a[0] / 1000:.1f}), length 12 ms -> {(a[1] - a[0]) / 1000:.1f}', abs(a[0] - 50000) < 4000 and abs(a[1] - a[0] - 12000) < 4000)
ok(f'puff of 500 ms is cut to {(b[1] - b[0]) / 1000:.0f} ms', b[1] - b[0] < 66000)
log.clear(); t = us(); say(f'F 0 {t + 40000} 20000'); say(f'F 0 {t + 50000} 20000'); time.sleep(.15); e = [x[0] - t for x in log if x[1] == 2]
ok(f'two overlapping puffs stay one opening ({(e[-1] - e[0]) / 1000:.0f} ms)', len(e) == 2 and 26000 < e[1] - e[0] < 36000)
say('V 55 1.0 52 9'); time.sleep(.05); d = [x[3] for x in log if str(x[1]).startswith('pwm')]; ok(f'magnets never more than {max(d) * 100:.0f} % on', max(d) <= .2501)
say('P 1.5'); time.sleep(.2); ok('pump starts', any(x[1] == 10 and x[2] == 1 for x in log))
ADCV[0] = .5 + 2.7 / 12 * 4; time.sleep(.4); ok('pump stops at too much pressure', [x for x in log if x[1] == 10][-1][2] == 0)
ADCV[0] = .5; S = ns['state']; S['pump_ms'] = ns['PUMP_MAX_MS'] + 100; say('P 1.5'); time.sleep(.1); log.clear()
for _ in range(4): say('P 1.5'); time.sleep(.2)
ok('hot pump stays off', S['hot'] and not any(x[1] == 10 and x[2] == 1 for x in log))
S['pump_ms'] = ns['PUMP_MAX_MS'] - ns['PUMP_REST_MS'] // 2; say('P 1.5'); time.sleep(.2); ok('pump may run again after 15 minutes of rest', any(x[1] == 10 and x[2] == 1 for x in log))
say('F 9 1 1'); say('nonsense'); say('V a b'); say('T 7'); time.sleep(.1); ok('bad messages do no harm', any(x.startswith('T 7 ') for x in out))
log.clear(); time.sleep(1.4); ok('no message for 1 second: all off', any(str(x[1]).startswith('pwm') and x[3] == 0 for x in log))
# ---- its own update, in an empty folder
here = os.getcwd(); good = open('app.py', 'rb').read().replace(b'\r\n', b'\n'); loader = open('main.py').read(); d = tempfile.mkdtemp(); os.chdir(d); open('app.py', 'wb').write(good); real_rename = os.rename
def send(b, h=None):
    out.clear(); say(f'U {len(b)}')
    for n in range(0, len(b), 120): say(f'W {n // 120} {base64.b64encode(b[n:n + 120]).decode()}')
    say(f'Y {h or hashlib.sha256(b).hexdigest()}'); time.sleep(.6)
send(good + b'# x', '0' * 64); ok('damaged program is refused', not resets and open('app.py', 'rb').read() == good and not os.path.exists('trial'))
new = good + b'# version 2\n'; send(new); ok('new program is saved and started', resets and open('app.py', 'rb').read() == new and open('old.py', 'rb').read() == good and os.path.exists('trial'))
def boot(run):
    sys.modules['app'] = types.SimpleNamespace(main=run); n = len(resets)
    try: exec(compile(loader, 'main.py', 'exec'), {'__name__': '__main__', 'print': lambda *a: None})
    except SystemExit: pass
    return len(resets) > n
sys.modules['machine'].reset = lambda: resets.append(1)
def broken(): raise ValueError('bad program')
ok('broken program: tries again', boot(broken) and boot(broken) and open('app.py', 'rb').read() == new); boot(broken); ok('then the old one comes back', open('app.py', 'rb').read() == good and not os.path.exists('trial'))
os.rename('app.py', 'old.py'); boot(lambda: None); ok('power cut while the files change', open('app.py', 'rb').read() == good)
os.chdir(here); real.flush(); os._exit(0)
