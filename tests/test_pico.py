"""Runs pico/app.py on a pretend Pico: timing, limits, heartbeat, and its own update. python tests/test_pico.py"""
import base64
import hashlib
import os
import queue
import shutil
import sys
import tempfile
import threading
import time
import types

from helper import TOP, Checks

ok = Checks()
PICO = os.path.join(TOP, 'pico')

# ---- the clock of MicroPython: microseconds that start again at 2^30
T0 = time.perf_counter()
us = lambda: int((time.perf_counter() - T0) * 1e6) & 0x3FFFFFFF
time.ticks_us = us
time.ticks_ms = lambda: us() // 1000
time.ticks_diff = lambda a, b: ((a - b + 0x20000000) & 0x3FFFFFFF) - 0x20000000
time.ticks_add = lambda a, b: (a + b) & 0x3FFFFFFF

log = []                               # everything that a pin did: (time, pin, value), or (time, 'pwm6', frequency, share of the time on)
sensor_volts = [0.5]                   # what the pressure sensor gives; 0.5 V is no pressure
resets = []


class Pin:
    OUT = 1

    def __init__(self, number, mode=None, value=0):
        self.number, self.is_on = number, value

    def value(self, value=None):
        if value is None:
            return self.is_on
        if value != self.is_on:
            log.append((us(), self.number, value))
        self.is_on = value


class PWM:
    def __init__(self, pin):
        self.pin = pin
        self.hz = 0

    def freq(self, hz):
        self.hz = hz

    def duty_u16(self, duty):
        log.append((us(), 'pwm%d' % self.pin.number, self.hz, duty / 65535))


class ADC:
    def __init__(self, number):
        pass

    def read_u16(self):
        return int(sensor_volts[0] / 1.5 / 3.3 * 65535)


sys.modules['machine'] = types.SimpleNamespace(Pin=Pin, PWM=PWM, ADC=ADC, reset=lambda: resets.append(1),
                                               WDT=lambda timeout: types.SimpleNamespace(feed=lambda: None))
sys.modules['_thread'] = types.SimpleNamespace(start_new_thread=lambda run, args: threading.Thread(target=run, args=args, daemon=True).start())

typed = queue.Queue()                  # what the Pi sends, letter by letter
answers = []                           # what the Pico prints


class Keyboard:
    def read(self, count):
        return typed.get()


class Poll:
    def register(self, *args):
        pass

    def poll(self, wait):
        if not typed.empty():
            return [1]
        time.sleep(0.0002)
        return []


sys.modules['select'] = types.SimpleNamespace(poll=Poll, POLLIN=1)
sys.stdin = Keyboard()
with open(os.path.join(PICO, 'app.py')) as f:
    program = f.read() + '\nmain()'
os.chdir(PICO)
pico = {'print': lambda *words: answers.append(' '.join(map(str, words))), '__name__': 'pico'}
sys.setswitchinterval(0.0005)
threading.Thread(target=lambda: exec(compile(program, 'main.py', 'exec'), pico), daemon=True).start()
time.sleep(0.3)


def say(line):
    for letter in line + '\n':
        typed.put(letter)


# ---- puffs, magnets, pump
say('T 1')
time.sleep(0.1)
ok('clock answers', any(answer.startswith('T 1 ') for answer in answers))

log.clear()
t = us()
say(f'F 1 {t + 50000} 12000')
say(f'F 2 {t + 52000} 500000')
time.sleep(0.25)
valve2 = [event[0] - t for event in log if event[1] == 3]
valve3 = [event[0] - t for event in log if event[1] == 4]
ok(f'puff on time (50 ms -> {valve2[0] / 1000:.1f}), length 12 ms -> {(valve2[1] - valve2[0]) / 1000:.1f}',
   abs(valve2[0] - 50000) < 4000 and abs(valve2[1] - valve2[0] - 12000) < 4000)
ok(f'puff of 500 ms is cut to {(valve3[1] - valve3[0]) / 1000:.0f} ms', valve3[1] - valve3[0] < 66000)

log.clear()
t = us()
say(f'F 0 {t + 40000} 20000')
say(f'F 0 {t + 50000} 20000')
time.sleep(0.15)
valve1 = [event[0] - t for event in log if event[1] == 2]
ok(f'two overlapping puffs stay one opening ({(valve1[-1] - valve1[0]) / 1000:.0f} ms)', len(valve1) == 2 and 26000 < valve1[1] - valve1[0] < 36000)

say('V 55 1.0 52 9')
time.sleep(0.05)
on_time = [event[3] for event in log if str(event[1]).startswith('pwm')]
ok(f'magnets never more than {max(on_time) * 100:.0f} % on', max(on_time) <= 0.2501)

magnet = lambda: [event for event in log if event[1] == 'pwm6']
log.clear()
say('V 5 1.0 5 0')
time.sleep(0.9)
beats = magnet()
begins = [event[0] for event in beats if event[3] == 1]
lengths = [b[0] - a[0] for a, b in zip(beats, beats[1:]) if a[3] == 1]
ok(f'5 shakes per second: {len(begins)} pulses in 0.9 s, the longest {max(lengths) / 1000:.1f} ms', 4 <= len(begins) <= 6
   and all(abs(b - a - 200000) < 8000 for a, b in zip(begins, begins[1:])) and max(lengths) < 12000 and all(event[3] in (0, 1) for event in beats))
say('V 60 1.0 5 0')
time.sleep(0.4)
ok('back to fast: steady again', magnet()[-1][2:] == (60, 0.25) or abs(magnet()[-1][3] - .25) < .001 and magnet()[-1][2] == 60)
say('V 1 1.0 1 1.0')
time.sleep(0.05)
say('X')
time.sleep(0.1)
log.clear()
time.sleep(0.8)
ok('off while it shakes slowly: stays off', not any(str(event[1]).startswith('pwm') and event[3] for event in log))
say('V 100 1.0 25 1.0')
time.sleep(0.05)
ok('no pulse longer than 6 ms', all(event[3] / event[2] <= 0.00601 for event in log if str(event[1]).startswith('pwm') and event[3]))

pump = lambda: [event for event in log if event[1] == 10]
say('P 1.5')
time.sleep(0.2)
ok('pump starts', any(event[2] == 1 for event in pump()))
sensor_volts[0] = 0.5 + 2.7 / 12 * 4
time.sleep(0.4)
ok('pump stops at too much pressure', pump()[-1][2] == 0)
ok('the Pi gets the volts of the sensor', abs(pico['state']['v'] - sensor_volts[0]) < .03 and abs(pico['state']['p'] - 2.7) < .1, pico['state'])

for volts, words in ((0.04, 'without the sensor'), (4.9, 'with a wrong signal')):
    sensor_volts[0] = 0.5
    for _ in range(3):
        say('P 1.5')
        time.sleep(0.2)
    began = pump()[-1][2] == 1
    sensor_volts[0] = volts
    for _ in range(3):
        say('P 1.5')
        time.sleep(0.2)
    ok('pump stops ' + words, began and pump()[-1][2] == 0)
say('P 9')
time.sleep(0.05)
ok('never asked for more than 1.9 bar', pico['state']['target'] == 1.9)
sensor_volts[0] = 0.5
state = pico['state']
state['pump_ms'] = pico['PUMP_MAX_MS'] + 100
say('P 1.5')
time.sleep(0.1)
log.clear()
for _ in range(4):
    say('P 1.5')
    time.sleep(0.2)
ok('hot pump stays off', state['hot'] and not any(event[2] == 1 for event in pump()))
state['pump_ms'] = pico['PUMP_MAX_MS'] - pico['PUMP_REST_MS'] // 2
say('P 1.5')
time.sleep(0.2)
ok('pump may run again after 15 minutes of rest', any(event[2] == 1 for event in pump()))

say('F 9 1 1')
say('nonsense')
say('V a b')
say('T 7')
time.sleep(0.1)
ok('bad messages do no harm', any(answer.startswith('T 7 ') for answer in answers))

log.clear()
time.sleep(1.4)
ok('no message for 1 second: all off', any(str(event[1]).startswith('pwm') and event[3] == 0 for event in log))

# ---- its own update, in an empty folder
with open('app.py', 'rb') as f:
    good = f.read().replace(b'\r\n', b'\n')
with open('main.py') as f:
    starter = f.read()
FOLDER = tempfile.mkdtemp(prefix='raus_pico_')
os.chdir(FOLDER)
with open('app.py', 'wb') as f:
    f.write(good)


def read(name):
    with open(name, 'rb') as f:
        return f.read()


def send(new, fingerprint=None):
    """Sends a new program the way the Pi does it."""
    answers.clear()
    say(f'U {len(new)}')
    for start in range(0, len(new), 120):
        say(f'W {start // 120} {base64.b64encode(new[start:start + 120]).decode()}')
    say(f'Y {fingerprint or hashlib.sha256(new).hexdigest()}')
    time.sleep(0.6)


send(good + b'# x', '0' * 64)
ok('damaged program is refused', not resets and read('app.py') == good and not os.path.exists('trial'))
new = good + b'# version 2\n'
send(new)
ok('new program is saved and started', resets and read('app.py') == new and read('old.py') == good and os.path.exists('trial'))


def boot(app_main):
    """Switches the Pico on: runs main.py with this as the program. True if the Pico started again."""
    sys.modules['app'] = types.SimpleNamespace(main=app_main)
    before = len(resets)
    try:
        exec(compile(starter, 'main.py', 'exec'), {'__name__': '__main__', 'print': lambda *words: None})
    except SystemExit:
        pass
    return len(resets) > before


def broken():
    raise ValueError('bad program')


ok('broken program: tries again', boot(broken) and boot(broken) and read('app.py') == new)
boot(broken)
ok('then the old one comes back', read('app.py') == good and not os.path.exists('trial'))
os.rename('app.py', 'old.py')
boot(lambda: None)
ok('power cut while the files change', read('app.py') == good)
os.chdir(tempfile.gettempdir())        # a folder that is in use cannot be deleted
shutil.rmtree(FOLDER, ignore_errors=True)
ok.end(at_once=True)                   # the pretend Pico runs for ever
