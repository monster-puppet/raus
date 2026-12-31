# RAUS, Raspberry Pi Pico (MicroPython). Save this file on the Pico as app.py. main.py starts it.
# Everything that must be on time or must be safe happens here: puffs, tray magnets, air pressure.
import sys, select, _thread, time, os, binascii, hashlib
from machine import Pin, PWM, ADC, WDT, reset

VALVE_PINS = (2, 3, 4, 5)          # valve 1 (back) .. valve 4 (front)
TRAY1, TRAY2 = PWM(Pin(6)), PWM(Pin(8))    # two PWM slices, so each tray has its own frequency
LED, PUMP = Pin(7, Pin.OUT, value=0), Pin(10, Pin.OUT, value=0)
SENSOR = ADC(26)

MAX_DUTY = 0.25                    # magnets are 12 V types on 24 V: never more than 25 % on
MAX_PULSE_US = 6000                # and never longer than this at a time, however slowly they shake
SLOW_HZ = 20                       # below this the second core makes the pulses: PWM cannot go that slow
MAX_PUFF_US = 60000                # a valve is never open longer than this
P_MAX = 2.1                        # bar, pump always off above this: the compressor is made for no more
TARGET_MAX = 1.9                   # bar, the Pi cannot ask for more
VOLT_OK = (0.3, 4.7)               # outside of this the pressure sensor is not connected properly: pump off
PUMP_MAX_MS = 25 * 60 * 1000       # manual allows 30 minutes, then it must cool
PUMP_REST_MS = 15 * 60 * 1000      # so long it stays off after that
HEARTBEAT_MS = 1000                # no message from the Pi: everything off

valves = [Pin(p, Pin.OUT, value=0) for p in VALVE_PINS]
N = 32
q_on = [0] * N; q_off = [0] * N; q_v = [-1] * N      # ring of planned puffs (-1 = free)
q_state = [0] * N
state = dict(target=0.0, p=0.0, v=0.0, pump_ms=0, late=0, run=True, hot=False)
slow = [0, 0]; pulse = [0, 0]      # trays that shake slowly: time between two pulses (0 = PWM does it) and their length, in us
last_msg = time.ticks_ms()

def valve_core():
    """second core: opens and closes the valves, and makes the pulses of a slow tray"""
    diff = time.ticks_diff; add = time.ticks_add; now = time.ticks_us
    pwms = (TRAY1, TRAY2); on = [False, False]; begin = [0, 0]; end = [0, 0]
    while state['run'] or on[0] or on[1]:
        t = now()
        for i in (0, 1):
            if on[i]:                                       # a pulse always ends, also when the tray was stopped meanwhile
                if diff(t, end[i]) >= 0: pwms[i].duty_u16(0); on[i] = False
            elif not slow[i]: begin[i] = t
            elif diff(t, begin[i]) >= 0:
                begin[i] = add(t, slow[i]); end[i] = add(t, pulse[i]); on[i] = True; pwms[i].duty_u16(65535)
        for i in range(N):
            v = q_v[i]
            if v < 0: continue
            if q_state[i] == 0 and diff(t, q_on[i]) >= 0:
                valves[v].value(1); q_state[i] = 1
            elif q_state[i] == 1 and diff(t, q_off[i]) >= 0:
                q_state[i] = 0; q_v[i] = -1
                for k in range(N):                      # another puff may still need this valve
                    if q_v[k] == v and q_state[k] == 1: break
                else: valves[v].value(0)

def puff(v, t_on, length):
    if not 0 <= v < 4: return False
    length = min(max(0, length), MAX_PUFF_US)
    if time.ticks_diff(t_on, time.ticks_us()) < -2000: state['late'] += 1; return False
    for i in range(N):
        if q_v[i] < 0:
            q_on[i] = t_on; q_off[i] = time.ticks_add(t_on, length); q_state[i] = 0; q_v[i] = v
            return True
    return False

def end_slow(i):
    """no more slow pulses. Waits until the last one is over, so that the second core does not touch the magnet any more"""
    if slow[i]: slow[i] = 0; time.sleep(MAX_PULSE_US / 1e6 + .002)

def tray(i, hz, strength):
    """strength 0..1 = pulse length, 1 means 25 % on-time, but never more than MAX_PULSE_US"""
    pwm = (TRAY1, TRAY2)[i]; end_slow(i)
    if strength <= 0 or hz <= 0: pwm.duty_u16(0); return
    hz = int(min(100, max(1, hz))); strength = min(1.0, strength)
    if hz < SLOW_HZ:
        pwm.duty_u16(0); pwm.freq(2000); pulse[i] = int(MAX_PULSE_US * strength); slow[i] = 1000000 // hz
    else: pwm.freq(hz); pwm.duty_u16(int(65535 * min(MAX_DUTY, hz * MAX_PULSE_US / 1e6) * strength))

def all_off():
    end_slow(0); end_slow(1)
    TRAY1.duty_u16(0); TRAY2.duty_u16(0); LED.value(0); PUMP.value(0); state['target'] = 0.0
    for i in range(N): q_v[i] = -1; q_state[i] = 0
    for v in valves: v.value(0)

def read_volt():
    """what the pressure sensor gives. About 0.5 V without pressure, near 0 V when it is not connected"""
    s = 0
    for _ in range(8): s += SENSOR.read_u16()
    return s / 8 / 65535 * 3.3 * 1.5                     # 10k / 20k divider

def to_bar(volt):
    return max(0.0, 15.0 * volt / 5.0 - 1.5)             # HK1100C on 5 V: 0.5-4.5 V = 0-12 bar

def dip(v, length):
    """open one valve and sample the pressure every 0.5 ms: shows if and when it really opens"""
    out = []; t0 = time.ticks_us(); puff(v, time.ticks_add(t0, 5000), length)
    for k in range(120):
        while time.ticks_diff(time.ticks_us(), t0) < k * 500: pass
        out.append(SENSOR.read_u16())
    return out

def own():
    """fingerprint of this program, so the Pi knows if it is the right one"""
    h = hashlib.sha256()
    with open('app.py', 'rb') as f:
        while True:
            b = f.read(512)
            if not b: break
            h.update(b)
    return binascii.hexlify(h.digest()).decode()[:12]

new = dict(f=None, h=None, n=0, size=0)
def renew(a):
    """a new program from the Pi, in small pieces. Everything is off meanwhile"""
    all_off(); c = a[0]
    if c == 'U':
        if new['f']: new['f'].close()
        size = int(a[1])
        if not 1000 < size < 100000: raise ValueError('size')
        new.update(f=open('new.py', 'wb'), h=hashlib.sha256(), n=0, size=size); print('U', 0)
    elif c == 'W':
        if not new['f'] or int(a[1]) != new['n']: raise ValueError('order')
        b = binascii.a2b_base64(a[2]); new['f'].write(b); new['h'].update(b); new['n'] += 1; print('W', new['n'])
    elif c == 'Y':
        new['f'].close(); new['f'] = None
        if os.stat('new.py')[6] != new['size'] or binascii.hexlify(new['h'].digest()).decode() != a[1]: os.remove('new.py'); raise ValueError('damaged')
        with open('trial', 'w') as f: f.write('')
        try: os.remove('old.py')
        except OSError: pass
        os.rename('app.py', 'old.py'); os.rename('new.py', 'app.py'); print('Y', 1); time.sleep(.2); state['run'] = False; reset()

def handle(line):
    a = line.split(); c = a[0]
    if c == 'T': print('T', a[1], time.ticks_us())                       # clock check
    elif c == 'F': print('F', int(puff(int(a[1]), int(a[2]), int(a[3]))))  # F valve time length
    elif c == 'V': tray(0, float(a[1]), float(a[2])); tray(1, float(a[3]), float(a[4]))
    elif c == 'P': state['target'] = min(float(a[1]), TARGET_MAX)
    elif c == 'L': LED.value(int(a[1]))
    elif c == 'S': print('S %.3f %d %d %d %.2f' % (state['p'], PUMP.value(), state['pump_ms'] // 1000, state['late'], state['v']))
    elif c == 'D': print('D', *dip(int(a[1]), int(a[2])))
    elif c == 'X': all_off()
    elif c == 'I':
        try: os.remove('trial')                                          # the Pi talks to this program: it works
        except OSError: pass
        print('I', me)
    elif c in 'UWY': renew(a)

def main():
    global last_msg, me
    me = own(); all_off(); _thread.start_new_thread(valve_core, ())
    wdt = WDT(timeout=4000); poll = select.poll(); poll.register(sys.stdin, select.POLLIN)
    buf = ''; t_p = time.ticks_ms()
    while True:
        wdt.feed()
        while poll.poll(0):
            ch = sys.stdin.read(1)
            if ch == '\n':
                last_msg = time.ticks_ms()
                try:
                    if buf.strip(): handle(buf)
                except Exception as e: print('E', repr(e))
                buf = ''
            elif len(buf) < 220: buf += ch
        now = time.ticks_ms()
        if time.ticks_diff(now, last_msg) > HEARTBEAT_MS: all_off()
        if time.ticks_diff(now, t_p) >= 20:
            dt = time.ticks_diff(now, t_p); t_p = now; volt = read_volt()
            state['v'] = state['v'] * .6 + volt * .4; state['p'] = p = state['p'] * .6 + to_bar(volt) * .4
            if PUMP.value(): state['pump_ms'] += dt
            else: state['pump_ms'] = max(0, state['pump_ms'] - dt // 2)
            if state['pump_ms'] > PUMP_MAX_MS: state['hot'] = True
            elif state['pump_ms'] <= PUMP_MAX_MS - PUMP_REST_MS // 2: state['hot'] = False   # the count falls at half speed
            hot = state['hot']; tg = state['target']
            if not VOLT_OK[0] <= state['v'] <= VOLT_OK[1] or p > P_MAX or tg <= 0 or hot or p > tg: PUMP.value(0)
            elif p < tg - .15: PUMP.value(1)
