"""The control program with the REAL hardware code, on stand-ins for the Pico and the cameras.

Runs on any PC: python tests/test_web.py
"""
import base64
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import urllib.error
import urllib.request
import zipfile

import cv2
import numpy as np

DATA = tempfile.mkdtemp(prefix='raus_web_')
os.environ['RAUS_DATA'] = DATA
os.environ['RAUS_PORTS'] = '18652,18653,18654'
if not hasattr(time, 'CLOCK_BOOTTIME'):                    # Windows has no such clock
    time.CLOCK_BOOTTIME = 0
    time.clock_gettime = lambda clock: time.perf_counter()

from helper import PI, Checks, until

ok = Checks()

# ---- a Pico and two cameras that are not there
sent = []                              # every line that was sent to the Pico
open_now = []                          # what is open at the moment: 'pico', ('cam', 0), ('cam', 1)
cameras = [2]                          # how many cameras are plugged in
dead = [None]                          # the camera that is found but never gives a picture
mute = [False]                         # the Pico does not answer any more
program = ['old program!']             # what the Pico says it runs
received = bytearray()                 # the new program, as the Pico got it
late = [0]                             # puffs that the Pico says came too late
exposures = {}                         # for each camera: the settings it has now
ahead = [0.0]                          # seconds that the cameras have left out


volts = [1.17]                         # what the pressure sensor gives


class Serial:
    port = 'TEST'

    def __init__(self, *args, **more):
        self.answers = []
        open_now.append('pico')

    def write(self, data):
        line = data.decode().strip()
        sent.append(line)
        words = line.split()
        if mute[0]:
            return
        if words[0] == 'T':
            self.answers.append(f'T {words[1]} {int(time.perf_counter() * 1e6) & 0x3FFFFFFF}')
        if words[0] == 'S':
            self.answers.append(f'S 2.000 1 5 {late[0]} {volts[0]}')
        if words[0] == 'I':
            self.answers.append('I ' + program[0])
        if words[0] == 'U':
            received.clear()
            self.answers.append('U 0')
        if words[0] == 'W':
            received.extend(base64.b64decode(words[2]))
            self.answers.append(f'W {len(received)}')
        if words[0] == 'Y':
            ok('Pico gets the whole new program', hashlib.sha256(received).hexdigest() == words[1])
            program[0] = words[1][:12]
            self.answers.append('Y 1')
        if words[0] == 'F':
            self.answers.append('F 1')

    def readline(self):
        if self.answers:
            return (self.answers.pop(0) + '\n').encode()
        time.sleep(0.01)
        return b''

    def close(self):
        open_now.remove('pico')


class Request:
    def get_metadata(self):
        return dict(SensorTimestamp=int((time.perf_counter() + ahead[0]) * 1e9), AnalogueGain=7.98, ExposureTime=199, LensPosition=10.0)

    def __init__(self, size):
        self.size = size

    def make_array(self, name):
        return np.full((self.size[1], self.size[0], 3), 12, np.uint8)

    def release(self):
        pass


class Camera:
    global_camera_info = staticmethod(lambda: [0] * cameras[0])

    def __init__(self, number):
        self.number = number
        assert ('cam', number) not in open_now, 'camera still open'
        open_now.append(('cam', number))

    def create_video_configuration(self, **settings):
        return settings

    def configure(self, settings):
        self.size = settings['main']['size']
        self.now = dict(settings['controls'])
        self.chip = settings['sensor']['output_size']

    def set_controls(self, settings):
        self.now = {**getattr(self, 'now', {}), **settings}
        exposures[self.number] = self.now

    def start(self):
        pass

    def stop(self):
        assert not self.waits, 'the real one would wait forever'

    def close(self):
        open_now.remove(('cam', self.number))

    waits = False                      # somebody still wants a picture that never came

    def cancel_all_and_flush(self):
        self.waits = False

    def _wait(self, wait):
        if dead[0] == self.number:
            self.waits = True
            time.sleep(3600 if wait is None else wait)
            raise TimeoutError

    def capture_array(self, wait=None):
        self._wait(wait)
        return np.full((self.size[1], self.size[0], 3), 12, np.uint8)

    def capture_request(self, wait=None):
        self._wait(wait)
        time.sleep(1 / 120)
        return Request(self.size)


sys.modules['serial'] = types.SimpleNamespace(Serial=Serial)
sys.modules['picamera2'] = types.SimpleNamespace(Picamera2=Camera)
sys.modules['libcamera'] = types.SimpleNamespace(controls=types.SimpleNamespace(AfModeEnum=types.SimpleNamespace(Manual=0)))

import sorter.machine as machine
from control import collected
from control.collected import Collected
from control.control import Control
from control.records import Records
from control.server import serve
from sorter import collect, replay
from sorter.beans import OWN

machine.glob.glob = lambda pattern: ['TEST'] if 'ACM' in pattern else []

control = Control()
control.screen.inputs = os.path.join(DATA, 'none*')        # no real touchscreen in a test
control.cal['machine'] = 1.5
control.profiles.put('test', 'Test', colour=dict(w=[1.0, 0, 0], limit=50.0, good=[30.0, 0, 0]),
                     start={key: control.cal[key] for key in OWN})
free = lambda: until(lambda: not control.busy()) and not open_now

# ---- the cameras for the Cameras page
for round_ in (1, 2):
    control.eye.want()
    ok(f'cameras on, round {round_}', until(lambda: control.show()['cams']) and not control.busy())
    picture = until(lambda: control.picture('A'))          # the first picture of camera A may come a moment after that of B
    ok('picture', picture and picture[:2] == b'\xff\xd8')
    ok('nobody looks: all closed again', until(lambda: not open_now, 12) and not control.show()['cams'])
ok('Pico was updated only once', sum(line[0] == 'U' for line in sent) == 1)

# ---- jobs
control.start('sort')
until(lambda: control.state == 'running' and any(line[0] == 'V' for line in sent))
time.sleep(0.5)
lost = control.machine.lost
before = lost()
late[0] = 3                                                # the Pico says: three puffs came too late
ahead[0] += 10.0                                           # and both cameras leave out ten seconds of pictures
ok('the machine counts the pictures that the cameras left out and the puffs that reached the Pico too late',
   until(lambda: lost()[0] >= before[0] + 2 * 1190 and lost()[1] == before[1] + 3, 5), (before, lost()))
late[0] = 0
sent.clear()
control.stop()
free()
kinds = {line[0] for line in sent}
ok('after stop only X, S and T are sent: ' + ' '.join(sorted(kinds)), kinds <= set('XST') and 'X' in kinds)

control.start('sort')
began = time.time()
ok('no beans: switches itself off', until(lambda: control.state == 'done', 25))
print('    after %.0f s' % (time.time() - began))
ok('closed', free())

control.start('trays')
until(lambda: control.state == 'running')
control.set_trays([55, 0.4, 52, 0.7])
ok('tray sliders reach the Pico', until(lambda: 'V 55.0 0.400 52.0 0.700' in sent))
control.stop()
ok('closed', free())

# ---- single parts on their own
sent.clear()
ok('the light goes on, without cameras', control.test(dict(do='light', on=True)) is None and until(lambda: 'L 1' in sent) and open_now == ['pico'])
ok('and the page hears it', control.show()['light'] is True and control.show()['job'] == 'test')
ok('a valve puffs once', control.test(dict(do='valve', n=3)) is None and until(lambda: any(line[:4] == 'F 2 ' for line in sent)))
ok('for 50 ms', [line.split()[3] for line in sent if line[0] == 'F'] == ['50000'], sent)
shake = lambda one, two, hz=50, power=.5: control.test(dict(do='trays', on=[one, two], hz=hz, power=power))
shake(True, False, 3)
ok('tray 1 shakes alone, also slowly', until(lambda: 'V 3.0 0.500 3.0 0.000' in sent))
shake(True, True, 500, 7)
ok('both, within the limits', until(lambda: 'V 100.0 1.000 100.0 1.000' in sent))
shake(False, False)
ok('and they stop', until(lambda: 'V 50.0 0.000 50.0 0.000' in sent))
control.test(dict(do='pump'))
ok('the compressor starts and stops by itself', until(lambda: 'P 1.0' in sent) and until(lambda: control.show()['pumping'], 1)
   and until(lambda: 'P 0' in sent, 8) and until(lambda: not control.show()['pumping'], 1))
ok('nothing else starts meanwhile', control.start('trays') == 'busy')
control.test(dict(do='light', on=False))
ok('the light goes off, and the test ends by itself', until(lambda: 'L 0' in sent) and until(lambda: not control.busy(), 12) and control.state == 'idle')
ok('closed', free())
control.eye.want_air()
ok('the pressure is read without a job and without cameras', until(lambda: control.show().get('volts') == 1.17) and control.show()['bar'] == 2.0
   and not control.busy() and open_now == ['pico'])
ok('a job gets the Pico at once', control.test(dict(do='valve', n=1)) is None and until(lambda: control.state == 'running') and free())
control.eye.want_air()
until(lambda: open_now == ['pico'])
ok('whoever wants pictures gets them', until(lambda: control.eye.want() or len(open_now) == 3, 12))
ok('and all goes off when nobody looks', until(lambda: not open_now, 12))
volts[0] = 0.04
control.test(dict(do='light', on=True))
time.sleep(1.5)
ok('without the pressure sensor the light still works', control.busy() and not control.error)
control.test(dict(do='pump'))
ok('but the compressor does not, and the page says why', until(lambda: 'pressure sensor' in (control.error or ''), 5) and free(), control.error)
volts[0] = 1.17
control.test(dict(do='light', on=True))
until(lambda: control.state == 'running')
shake(True, False)
control.stop()
ok('Stop ends it too, and light and trays are off', free() and control.show()['light'] is False and control.show()['shake']['on'] == [False, False])
shake(False, False, 7)
ok('moving a slider starts nothing', not control.busy() and control.show()['shake']['hz'] == 7)
control.start('trays')
ok('no test while something else runs', control.test(dict(do='light', on=True)) == 'The machine is busy.' and not control.light)
control.stop()
free()

# a second tap on Stop at the very moment the job ends
ended, leave = threading.Event(), threading.Event()
run = control._run


def run_and_stay(job):
    """The thread of a job is still there for a moment after the job has said how it ended."""
    run(job)
    ended.set()
    leave.wait(10)


control._run = run_and_stay
control.start('trays')
until(lambda: control.state == 'running')
control.stop()
ended.wait(10)
control.stop()
ok('a stop at the moment a job ends does not leave it on "stopping"', control.state == 'idle', control.state)
leave.set()
control._run = run
ok('closed', free())

write_down = control._write_down
control._write_down = lambda: 1 / 0
control.start('trays')
until(lambda: control.state == 'running')
control.stop()
ok('a job that cannot finish cleanly still ends, with a message',
   until(lambda: not control.busy()) and control.state == 'error' and control.error == 'division by zero' and not open_now,
   (control.state, control.error))
control._write_down = write_down

control.start('calibrate')
ok('asks for paper', until(lambda: control.question))
control.stop()
ok('cancel at a question changes nothing', free() and control.state == 'idle' and not os.path.exists(control.calibration_file))

control.eye.want()
until(lambda: control.show()['cams'])
control.start('trays')
ok('a job closes the cameras first', until(lambda: control.state == 'running') and open_now == ['pico'])
control.eye.want()
ok('and they stay closed', open_now == ['pico'] and not control.show()['cams'])
control.stop()
ok('closed', free())

control.eye.want()
time.sleep(0.2)
control.start('sort')
ok('also while they are still opening', until(lambda: control.state == 'running' and control.show()['cams']) and len(open_now) == 3)
control.stop()
ok('closed', free())

# ---- things that are missing or break
cameras[0] = 1
control.eye.want()
ok('one camera missing', until(lambda: control.show()['eye']) and not open_now)
print('   ', control.eye.error)
control.start('sort')
ok('and when sorting', free() and control.error)
cameras[0] = 2

# a camera with a bad cable: it is found, but never gives a picture
silent = 'Camera B does not answer. Check both ends of its flat cable, with the power off.'
control.eye.error, control.eye._failed, dead[0] = 'The Pico was not found.', 0, 1
control.eye.want()
ok('a new try: the old message is gone', until(lambda: control.eye.error is None, 1))
ok('one camera gives no picture: says which one', until(lambda: control.show()['eye'], 8) == silent, control.eye.error)
ok('and lets go of the cameras and the Pico', until(lambda: not open_now, 2), open_now)
control.start('sort')
ok('a job says the same', free() and control.error == silent, control.error)
dead[0] = None
control.start('sort')
until(lambda: control.show()['cams'])
dead[0] = 0
ok('a camera that stops in the middle of a job', until(lambda: not control.busy(), 12) and not open_now
   and control.error == silent.replace('B', 'A', 1), (control.error, open_now))
dead[0] = None
control.eye._failed = 0                                # do not wait before the cameras are tried again

control.start('sort')
until(lambda: control.show()['cams'])
mute[0] = True
ok('Pico silent: stops with a message', until(lambda: not control.busy(), 15) and control.error)
print('   ', control.error)
ok('closed', not open_now)
mute[0] = False

machine.glob.glob = lambda pattern: []
control.start('trays')
ok('no Pico', free() and control.error)
control.test(dict(do='light', on=True))
ok('no Pico: the light does not claim to be on', free() and control.error and not control.light)
print('   ', control.error)
machine.glob.glob = lambda pattern: ['TEST'] if 'ACM' in pattern else []

# ---- what is kept of a batch
results = control.records.all()
ok('every sorting run left a line, numbered in order',
   [result['n'] for result in results] == list(range(1, len(results) + 1)) and len(results) == 7, results)
ok('with its outcome', [result['outcome'] for result in results] == ['stopped', 'finished', 'stopped', 'failed', 'failed', 'failed', 'failed'],
   [result['outcome'] for result in results])
ok('and what it was sorted with', all(result['profile'] == 'test' and set(result['settings']) == {'target_rate', 'strict', 'stop_after', 'pressure'}
                                      for result in results))
ok('a batch without a single bean has no timing readout', all('timing' not in result for result in results), results)
with open(control.records.lines, 'ab') as f:
    f.write(b'\n{"batch": "cut short by a power c')
ok('a line cut short by a power cut is passed over', len(control.records.all()) == 7 and control.records.all(after=3)[0]['n'] == 4)

# ---- History: the timing readout of a batch is passed on, if it has one
other = Records(os.path.join(DATA, 'other'), os.path.join(DATA, 'other', 'batches.csv'))
batch = dict(batch='b1', name='Before', outcome='finished', profile='test', started=1.0, ended=61.0, seconds=60, beans=100, removed=5)
tight = dict(pictures=9, age_ms=[12.0, 12.0, 12.2], decisions=9, left_ms=[8.0, 3.0, 2.0], hurried=1, skipped=0, too_late=0, late_at_pico=0)
other.keep(dict(batch))
other.keep(dict(batch, name='Now', timing=tight))
rows = other.history(control.profiles)
ok('History passes the timing readout on, and a batch from before version 2.1.0 looks as it always did',
   [row['name'] for row in rows] == ['Now', 'Before'] and rows[0].get('timing') == tight
   and set(rows[1]) == {'start', 'name', 'beans', 'quakers', 'seconds', 'finished', 'profile', 'batch'}, rows)

# ---- data for working on the machine: only when the owner has switched it on
ok('a machine collects no data unless it is told to', control.prefs['collect'] is False and not os.path.exists(control.collected.folder)
   and control.collected.show()['batches'] == 0 and control.history() == control.records.history(control.profiles))
control.prefer(dict(collect=True))
first_burst, collect.FIRST_BURST = collect.FIRST_BURST, 0.4
control.start('sort', batch='With data', id='data1')
until(lambda: control.collector and control.collector.counts['bursts'], 20)
time.sleep(0.7)
control.stop()
ok('closed', free())
collect.FIRST_BURST = first_burst
folder = os.path.join(DATA, 'collected', 'data1')
read = lambda name: json.load(open(os.path.join(folder, name), encoding='utf-8'))
ok('switched on, a batch leaves a folder that says what it was sorted with',
   os.path.isdir(folder) and read('about.json')['calibration'] == json.loads(json.dumps(control.cal_now))
   and read('about.json')['calibration']['colour'] and read('about.json')['name'] == 'With data'
   and read('about.json')['profile'] == dict(id='test', name=control.profile_now['name'])
   and (read('about.json')['pictures_per_second'], read('about.json')['picture_size']) == (120, [384, 216]), os.listdir(DATA))
summary = read('summary.json')
print('    collected:', {key: value for key, value in summary.items() if key != 'outcome'})
pictures = list(replay.lines(folder, 'pictures.jsonl'))
ok('every picture that the sorter got is in it, with both times',
   summary['pictures'] == len(pictures) > 60 and summary['missed'] == 0 and {picture[0] for picture in pictures} == {'A', 'B'}
   and all(isinstance(picture[1], float) and isinstance(picture[2], float) and picture[3] == [] for picture in pictures), (summary, pictures[:2]))
ok('and how the batch ended, as History and the apps get it',
   dict(summary['outcome'], n=control.records.all()[-1]['n']) == control.records.all()[-1] and summary['outcome']['name'] == 'With data'
   and summary['outcome']['outcome'] == 'stopped' and summary['bytes'] > 10000, summary)
bursts = list(replay.lines(folder, 'bursts.jsonl'))
whole = cv2.imread(os.path.join(folder, 'bursts', bursts[0]['file'])) if bursts else None
ok('a burst holds whole pictures of both cameras exactly as they were taken',
   bursts and {burst['camera'] for burst in bursts} == {'A', 'B'} and len(bursts) <= 48
   and whole is not None and whole.shape == (216, 384, 3) and int(whole.min()) == int(whole.max()) == 12, len(bursts))
empty, masked = (cv2.imread(os.path.join(folder, name + '_A.png'), cv2.IMREAD_UNCHANGED) for name in ('empty', 'masked'))
ok('what each camera took for the empty machine is kept too',
   empty is not None and empty.shape == (216, 384, 3) and int(empty.max()) == 12 + 14
   and masked is not None and masked.shape == (216, 384) and int(masked.min()) == 255 and os.path.exists(os.path.join(folder, 'masked_B.png')))
readings = list(replay.lines(folder, 'readings.jsonl'))
ok('and the readings of the Pico: pressure, pump, puffs that came too late',
   readings and readings[-1]['pico'] == [2.0, 1.0, 5.0, 0.0, 1.17] and readings[-1]['lost'][1] == 0 and readings[-1]['good'] == 0, readings[-1:])
rows = control.history()
ok('History knows which batches have data', control.collected.about('data1') == dict(mb=round(summary['bytes'] / 1e6, 1), beans=0, checked=None)
   and control.collected.about('nothing') is None and control.collected.about('../collected') is None
   and all('data' not in row for row in rows), rows[:1])

# the oldest batches make room, and only as many as needed
store = Collected(os.path.join(DATA, 'room'))
for age, name in enumerate(('newest', 'middle', 'oldest')):
    os.makedirs(os.path.join(store.folder, name))
    with open(os.path.join(store.folder, name, 'pictures.jsonl'), 'w') as f:
        f.write('x' * 1000)
    os.utime(os.path.join(store.folder, name), (time.time() - 1000 * age, time.time() - 1000 * age))
free_mb = collected.free_mb
collected.free_mb = lambda folder: 1700.0 - 150 * len(os.listdir(store.folder))       # every batch takes 150 MB of a small disk
ok('the batches are known oldest first, with their size', store.batches() == ['oldest', 'middle', 'newest'] and store.size('oldest') == 1000
   and store.show() == dict(batches=3, mb=0.0, free_mb=1250))
ok('before a batch the oldest ones are deleted until there is room, and no more', store.make_room() and store.batches() == ['newest'])
collected.free_mb = lambda folder: 900.0
ok('and if that is not enough, nothing is collected, and the batch that runs is left alone',
   not store.make_room(busy='newest') and store.batches() == ['newest'])
control.collected.make_room = lambda busy=None: False
control.start('sort', id='noroom')
ok('a full disk: the batch runs without collecting, and says so',
   until(lambda: control.state == 'running' and 'No data is collected: the disk is full.' in control.lines, 20) and control.collector is None,
   control.lines)
control.stop()
ok('closed', free() and not os.path.exists(os.path.join(DATA, 'collected', 'noroom')))
del control.collected.make_room
collected.free_mb = free_mb
ok('a batch with a name that is no folder name sorts without data', control.start('sort', id='../outside') is None
   and until(lambda: control.state == 'running' and any('No data is collected' in line for line in control.lines), 20), control.lines)
control.stop()
ok('closed', free() and os.listdir(os.path.join(DATA, 'collected')) == ['data1'])

# ---- wishes that are refused
state_before = control.state
try:
    control.start('sort', use=dict(strict='much'))
    refused = False
except ValueError:
    refused = True
ok('a wish that cannot be right is refused and changes nothing', refused and control.state == state_before and not control.busy())
ok('unknown beans', control.start('sort', profile='nothing') == 'unknown_profile')
started = control.start('sort', id='one')
control.stop()
free()
ok('the same batch is not started twice', started is None and control.start('sort', id='one') == 'used')
ok('new beans need a name', control.start('teach') == 'no_name')
control.cal['machine'] = None
ok('a machine that is not calibrated does not sort', control.start('sort') == 'not_calibrated' and control.start('trays') is None)
control.stop()
free()
control.cal['machine'] = 1.5

# ---- the page server
server = serve(control)
threading.Thread(target=server.serve_forever, daemon=True).start()
ADDRESS = 'http://127.0.0.1:18652'


def ask(path, wish=None, method=None, **headers):
    """One request to the page server: (status, headers, body)."""
    data = None if wish is None else json.dumps(wish).encode()
    if data is not None:
        headers.setdefault('Content-Type', 'application/json')
    request = urllib.request.Request(ADDRESS + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            return answer.status, answer.headers, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()
    except (urllib.error.URLError, ConnectionError):       # the server hung up without reading the rest
        return 0, {}, b''


status, headers, body = ask('/state')
state = json.loads(body)
ok('the page can read the state', status == 200 and state['state'] in ('idle', 'error') and headers['Cache-Control'] == 'no-store', state)
ok('with everything the page shows', set(state) >= {
    'version', 'setup', 'leaving', 'dark', 'prefs', 'state', 'job', 'virtual', 'ready', 'profiles', 'profile', 'using', 'wrong',
    'lesson', 'photos', 'roast', 'retime', 'lines', 'question', 'error', 'result', 'batch', 'batch_id', 'by', 'countdown',
    'resting', 'how', 'tray', 'shake', 'pumping', 'set', 'limits', 'cams', 'eye'}, sorted(state))
status, headers, body = ask('/')
ok('the page itself', status == 200 and headers['Content-Type'].startswith('text/html') and b'<html' in body.lower())
ok('its font and its picture', ask('/inter.woff2')[1]['Content-Type'] == 'font/woff2' and ask('/wall_dark.jpg')[1]['Content-Type'] == 'image/jpeg')
ok('only from this machine itself', ask('/state', Host='evil.example')[0] == 403 and ask('/stop', {}, Host='evil.example')[0] == 403)
ok('no other website may send wishes', ask('/stop', {}, Origin='http://evil.example')[0] == 403
   and ask('/stop', {}, Origin='http://127.0.0.1:18652')[0] == 200)
ok('wishes are JSON', ask('/stop', {}, **{'Content-Type': 'text/plain'})[0] == 403)
ok('and short', ask('/stop', dict(x='y' * 5000))[0] in (413, 0))
ok('unknown addresses', ask('/nothing')[0] == 404 and ask('/nothing', {})[0] == 404 and ask('/start', dict(job='dance'))[0] == 404
   and ask('/pretend', dict(roast='dark'))[0] == 404)
ok('a test of a part that does not exist', ask('/test', dict(do='valve', n=5))[0] == 400 and ask('/test', dict(do='trays', on=[1, 0], hz=5, power=1))[0] == 400 and ask('/test', dict(do='laser'))[0] == 400)
ok('a wish that makes no sense', ask('/trays', dict(v=[1, 2]))[0] == 400 and ask('/results?after=x')[0] == 400)
status, _, body = ask('/start', dict(job='sort', profile='nothing'))
ok('why a job does not start', json.loads(body) == dict(error='This bean profile does not exist.', code='unknown_profile', batch=None), body)
status, _, body = ask('/results?after=3')
ok('results for the connected apps', [result['n'] for result in json.loads(body)] == list(range(4, len(control.records.all()) + 1))
   and len(json.loads(body)) >= 3, body)
ok('history for the page', ask('/history')[0] == 200 and isinstance(json.loads(ask('/history')[2]), list))
ok('no photos without a lesson', ask('/teach')[0] == 404 and ask('/teach/0')[0] == 404 and ask('/removed/00001A')[0] == 404
   and json.loads(ask('/removed')[2]) == [])
ok('no codes without the own Wi-Fi', ask('/net/wifi.png')[0] == 404 and ask('/net')[0] == 200)
status, _, body = ask('/link/state')
ok('without the connection program the page hears so', status == 503 and json.loads(body)['off'] is True, body)

# films, also in pieces
PAGE = os.path.join(PI, 'page')
film = os.path.join(PAGE, 'films', 'boxes.mp4')
with open(film, 'rb') as f:
    whole = f.read()
status, headers, body = ask('/films/boxes.mp4')
ok('a film', status == 200 and body == whole and headers['Content-Type'] == 'video/mp4' and headers['Accept-Ranges'] == 'bytes'
   and headers['Cache-Control'] == 'max-age=86400')
size = len(whole)
for wanted, first, last in (('bytes=0-99', 0, 99), ('bytes=100-', 100, size - 1), ('bytes=-50', size - 50, size - 1),
                            (f'bytes=10-{size + 500}', 10, size - 1)):
    status, headers, body = ask('/films/boxes.mp4', Range=wanted)
    ok('a piece of a film: ' + wanted, status == 206 and body == whole[first:last + 1]
       and headers['Content-Range'] == f'bytes {first}-{last}/{size}' and headers['Content-Length'] == str(last - first + 1),
       (status, headers.get('Content-Range')))
ok('a piece that does not exist', ask('/films/boxes.mp4', Range=f'bytes={size + 5}-')[0] == 416)
ok('a piece that makes no sense: the whole film', ask('/films/boxes.mp4', Range='bytes=a-b')[0] == 200)
ok('no other files', ask('/films/..%2Fwall_dark.jpg')[0] == 404 and ask('/films/nothing.mp4')[0] == 404 and ask('/page/..%2F..%2Fweb.py')[0] == 404
   and ask('/page/index.html')[0] == 404)

# the files of the page
for name in sorted(os.listdir(PAGE)):
    if name.endswith(('.css', '.js')):
        status, headers, body = ask('/page/' + name)
        kind = 'text/css' if name.endswith('.css') else 'text/javascript'
        ok('page file ' + name, status == 200 and headers['Content-Type'].startswith(kind) and len(body) > 0)

# the cameras over the page
status, _, body = ask('/cam/A')
ok('first look: the cameras are switched on', status in (200, 204))
ok('then pictures come', until(lambda: ask('/cam/B')[0] == 200, 10) and ask('/cam/A')[2][:2] == b'\xff\xd8')
NORMAL = dict(AeEnable=False, ExposureTime=200, AnalogueGain=8.0)
normal = lambda: all({key: exposures[n].get(key) for key in NORMAL} == NORMAL for n in (0, 1))
bright = lambda: all(exposures[n]['AeEnable'] is True and exposures[n]['LensPosition'] == 10.0 for n in (0, 1))
ok('the normal pictures have the short exposure', normal())
ok('the page Debug gets bright ones, with the same focus', until(lambda: ask('/cam/A?bright=1&5')[0] and bright(), 8), exposures)
ok('and they are pictures', until(lambda: ask('/cam/B?bright=1&6')[2][:2] == b'\xff\xd8'))
how = control.show()['how']
ok('the page hears how they are taken', set(how) == {'A', 'B'} and how['A']['iso'] == 798 and how['A']['exposure_us'] == 199 and how['A']['focus'] == 10 and how['A']['fps'] > 0, how)
ok('whoever wants the normal ones gets them', until(lambda: ask('/cam/A?7')[0] and normal()))
ok('also while somebody else asks for bright ones', ask('/cam/A?bright=1')[0] == 200 and not until(lambda: ask('/cam/A')[0] and bright(), 1) and normal())
until(lambda: ask('/cam/A?bright=1')[0] and bright(), 8)
answer = ask('/test', dict(do='light', on=True))
ok('a test of a part takes over from the bright pictures', json.loads(answer[2])['error'] is None
   and until(lambda: control.state == 'running') and open_now == ['pico'] and control.error is None)
ok('and they stay off meanwhile', ask('/cam/A?bright=1')[0] == 204 and open_now == ['pico'])
control.stop()
free()
until(lambda: ask('/cam/A?bright=1')[0] and open_now and bright(), 8)
control.start('check')
ok('a job always has the short exposure', until(lambda: control.state == 'running' and len(open_now) == 3) and normal() and not control.machine.bright)
control.stop()
ok('closed', free())
ask('/cam/A')
ok('the cameras go off again when nobody looks', until(lambda: len(open_now) == 3) and until(lambda: not open_now, 12))

# ---- the size of the camera pictures
ok('small pictures are the usual ones', control.prefs['size'] == 384)
ask('/cam/A')
ok('the cameras run with them', until(lambda: control.eye.machine and control.eye.machine.look('A')) and control.eye.machine.look('A')[0].shape == (216, 384, 3))
ask('/prefs', dict(size=768))
ok('another size is taken at once, also while somebody looks', until(lambda: ask('/cam/A')[0] and control.eye.machine and control.eye.machine.look('A')
   and control.eye.machine.look('A')[0].shape == (432, 768, 3), 12) and Control().prefs['size'] == 768)
for nonsense in (100, '384', True, None, [384]):
    ask('/prefs', dict(size=nonsense))
ok('no other sizes', control.prefs['size'] == 768)
ask('/prefs', dict(size=384))
ok('and back', control.prefs['size'] == 384)

# ---- the colour from every pixel, or faster
exact = lambda: [finder.exact for finder in control.eye.machine.finders.values()] if control.eye.machine else []
ok('every pixel is the usual way', control.prefs['exact'] is True and until(lambda: ask('/cam/A')[0] and exact() == [True, True], 12))
ask('/prefs', dict(exact=False))
ok('the faster way is taken at once, and remembered', until(lambda: ask('/cam/A')[0] and exact() == [False, False], 12) and Control().prefs['exact'] is False)
for nonsense in (0, 1, 'true', None):
    ask('/prefs', dict(exact=nonsense))
ok('nothing but yes or no', control.prefs['exact'] is False)
ask('/prefs', dict(exact=True))
ok('and back to every pixel', control.prefs['exact'] is True)

# ---- the pictures per second
rate = lambda: [exposures[n].get('FrameRate') for n in (0, 1)]
chip = lambda: [camera.chip for camera in control.eye.machine.cameras.values()] if control.eye.machine else []
ok('120 pictures per second are usual', control.prefs['fps'] == 120 and until(lambda: ask('/cam/A')[0] and rate() == [120, 120], 12), rate())
ask('/prefs', dict(fps=56))
ok('both cameras take another rate at once, and it is remembered', until(lambda: ask('/cam/A')[0] and rate() == [56, 56], 12) and Control().prefs['fps'] == 56, rate())
for nonsense in (90, '120', True, None, 0):
    ask('/prefs', dict(fps=nonsense))
ok('with 56 the whole chip is read', until(lambda: ask('/cam/A')[0] and chip() == [(2304, 1296)] * 2, 12), chip())
ok('no other rates', control.prefs['fps'] == 56)
ask('/prefs', dict(fps=120))
ok('and back to 120', control.prefs['fps'] == 120)

# ---- the drop test: one bean at a time, on the pretend machine
was_virtual, control.virtual = control.virtual, True
ok('the drop test starts', json.loads(ask('/start', dict(job='drop'))[2])['error'] is None)
ok('it tells about every bean', until(lambda: len((json.loads(ask('/state')[2]).get('drop') or dict(beans=[]))['beans']) >= 2, 15))
first = json.loads(ask('/state')[2])['drop']['beans'][0]
ok('how often both cameras saw it, and its brightness', first['n'] == 1 and all(first[cam] and first[cam]['pictures'] >= 3 and 20 < first[cam]['light'] < 80 for cam in 'AB'), first)
ok('its fall is shown from both cameras', all(ask('/drop/1' + cam)[2][:2] == b'\xff\xd8' for cam in 'AB'))
ok('but no other bean', all(ask('/drop/' + name)[0] == 404 for name in ('99A', '1C', '', 'A', '../A')))
ask('/stop', {})
ok('it stops, and the beans stay to be looked at', free() and control.error is None and ask('/drop/1A')[0] == 200, control.error)
kept = os.path.join(DATA, 'drop_test')
lines = [json.loads(line) for line in open(os.path.join(kept, 'drops.jsonl'))]
import cv2
ok('every picture of every bean is kept, with what was found in it, and also empty ones', len(lines) == len(control.drops) >= 2 and all(
    cv2.imread(os.path.join(kept, one['file'])).shape == (216, 384, 3) for line in lines for one in line['pictures'])
    and any(one['beans'] for one in lines[0]['pictures']) and any(not one['beans'] for one in lines[0]['pictures'])
    and 'exposure_us' in json.load(open(os.path.join(kept, 'about.json')))['calibration'], len(lines))
before = sorted(os.listdir(kept))
control.start('drop')
until(lambda: control.state == 'running')
control.stop()
ok('a test without a bean leaves the one before', free() and sorted(os.listdir(kept)) == before)
control.start('drop')
until(lambda: control.drops, 15)
control.stop()
ok('only the last test is kept', free() and len(open(os.path.join(kept, 'drops.jsonl')).readlines()) == len(control.drops) < len(lines) + 1
   and not control.error, control.error)
control.virtual = was_virtual

status, _, body = ask('/start', dict(job='sort', batch='=1+1'))
answer = json.loads(body)
ok('start over the page', status == 200 and answer['error'] is None and answer['batch'], answer)
ok('runs', until(lambda: json.loads(ask('/state')[2])['state'] == 'running'))
ask('/stop', {})
ok('stop over the page', free())
ok('prefs are kept', json.loads(ask('/prefs', dict(standby=30))[2]) == dict(error=None)
   and json.loads(ask('/state')[2])['prefs'] == dict(standby=30, collect=True, logo='raus', size=384, exact=True, fps=120)
   and json.load(open(os.path.join(DATA, 'prefs.json'))) == dict(standby=30, collect=True, logo='raus', size=384, exact=True, fps=120))

# the collected data over the page
kept = json.loads(ask('/collected')[2])
ok('Settings can ask how much data is kept', kept['batches'] == len(os.listdir(os.path.join(DATA, 'collected'))) == 2 and kept['mb'] > 0
   and kept['free_mb'] > 0, kept)
status, headers, body = ask('/collected/data1.zip')
packed = zipfile.ZipFile(io.BytesIO(body)) if status == 200 else None
ok('a batch comes as one zip file with everything in it',
   packed and headers['Content-Type'] == 'application/zip' and headers['Content-Disposition'] == 'attachment; filename="raus_data1.zip"'
   and packed.testzip() is None and {'data1/about.json', 'data1/pictures.jsonl', 'data1/summary.json', 'data1/empty_A.png'} <= set(packed.namelist())
   and packed.read('data1/pictures.jsonl') == open(os.path.join(folder, 'pictures.jsonl'), 'rb').read()
   and sum(name.startswith('data1/bursts/') for name in packed.namelist()) == len(bursts), status)
ok('only a batch that has data, and nothing else of the disk',
   [ask(path)[0] for path in ('/collected/nothing.zip', '/collected/..zip', '/collected/%2e%2e.zip', '/collected/data1', '/collected/.zip',
                              '/collected/data1/about.json', '/collected/../prefs.json.zip')] == [404] * 7)
ok('the page server still answers after a download', ask('/state')[0] == 200)
ok('what was counted by hand in the two boxes is kept with the batch',
   json.loads(ask('/checked', dict(batch='data1', kept=[100, 2], out=[60, 5]))[2]) == dict(error=None)
   and {key: read('checked.json')[key] for key in ('kept', 'out')} == dict(kept=[100, 2], out=[60, 5])
   and control.collected.about('data1')['checked'] == dict(kept=[100, 2], out=[60, 5]))
ok('a count that cannot be right is refused, and the old one stays',
   all(json.loads(ask('/checked', wish)[2])['error'] for wish in (
       dict(batch='data1', kept=[10, 11], out=[1, 0]), dict(batch='data1', kept=[10, 1]), dict(batch='data1', kept=[-1, 0], out=[1, 0]),
       dict(batch='data1', kept='10', out=[1, 0]), dict(batch='data1', kept=[1.5, 0], out=[1, 0]), dict(batch='data1', kept=[True, 0], out=[1, 0]),
       dict(batch='nothing', kept=[1, 0], out=[1, 0]), dict(batch='../collected/data1', kept=[1, 0], out=[1, 0]), dict()))
   and read('checked.json')['kept'] == [100, 2])
ok('collecting can be switched off again', ask('/prefs', dict(collect=False))[0] == 200 and control.prefs == dict(standby=30, collect=False, logo='raus', size=384, exact=True, fps=120)
   and ask('/prefs', dict(collect='yes'))[0] == 200 and control.prefs['collect'] is False
   and json.load(open(os.path.join(DATA, 'prefs.json'))) == dict(standby=30, collect=False, logo='raus', size=384, exact=True, fps=120) and Control().prefs == dict(standby=30, collect=False, logo='raus', size=384, exact=True, fps=120))
ok('the logo can be chosen, and only one that exists', ask('/prefs', dict(logo='ladn'))[0] == 200 and Control().prefs['logo'] == 'ladn'
   and ask('/prefs', dict(logo='x'))[0] == 200 and control.prefs['logo'] == 'ladn' and ask('/ladn.png')[1]['Content-Type'] == 'image/png'
   and ask('/prefs', dict(logo='raus'))[0] == 200 and control.prefs['logo'] == 'raus')
ok('deleting needs the right word', ask('/collected', dict(delete='some'))[0] == 404 and ask('/collected', {})[0] == 404 and os.path.isdir(folder))
ok('all collected data can be deleted', json.loads(ask('/collected', dict(delete='all'))[2]) == dict(error=None) and not os.path.exists(folder)
   and json.loads(ask('/collected')[2])['batches'] == 0 and ask('/collected/data1.zip')[0] == 404)
ok('setup step is kept', ask('/setup', dict(step=3))[0] == 200 and json.load(open(os.path.join(DATA, 'setup.json'))) == dict(step=3)
   and Control().step == 3)
ask('/setup', dict(step=None))
ok('air pressure within its limits', ask('/settings', dict(pressure=9))[0] == 200 and control.cal['pressure'] == 1.9
   and json.load(open(control.calibration_file))['pressure'] == 1.9)
ok('bean profile: new, changed, chosen, removed',
   json.loads(ask('/profile', dict(name='Kenya AA', settings=dict(strict=99)))[2])['error'] is None
   and control.profiles.get('kenya-aa')['settings']['strict'] == 6
   and json.loads(ask('/choose', dict(id='kenya-aa'))[2])['error'] is None and control.profiles.data['last'] == 'kenya-aa'
   and json.loads(ask('/choose', dict(id='nothing'))[2])['error'] == 'This bean profile does not exist.'
   and json.loads(ask('/profile', dict(id='kenya-aa', remove=True))[2])['error'] is None and not control.profiles.get('kenya-aa'))

# wishes that save at the same moment: a double tap, or the touchscreen and a phone
def press(path, wish):
    for _ in range(25):
        answers.append(ask(path, wish)[0])


answers = []
together = [threading.Thread(target=press, args=wish) for wish in (
    ('/prefs', dict(standby=30)), ('/prefs', dict(standby=31)), ('/setup', dict(step=2)), ('/setup', dict(step=3)),
    ('/settings', dict(pressure=1.5)), ('/settings', dict(pressure=1.6)))]
for thread in together:
    thread.start()
for thread in together:
    thread.join()
ok('wishes that save at the same moment all get through', answers == [200] * 150
   and json.load(open(os.path.join(DATA, 'prefs.json')))['standby'] in (30, 31)
   and json.load(open(os.path.join(DATA, 'setup.json')))['step'] in (2, 3)
   and json.load(open(control.calibration_file))['pressure'] in (1.5, 1.6), sorted(set(answers)))
ask('/setup', dict(step=None))
for nonsense in ('[1, 2]', '{"items": [1]}', 'null', '{'):
    with open(os.path.join(DATA, 'nonsense.json'), 'w') as f:
        f.write(nonsense)
    ok('a profile file that makes no sense: no profiles, but it starts: ' + nonsense,
       type(control.profiles)(os.path.join(DATA, 'nonsense.json'), dict(colour=None)).data == dict(last=None, items={}))
ok('screen: dark and on again', ask('/screen', dict(on=False))[0] == 200 and control.screen.dark
   and ask('/screen', dict(on=True))[0] == 200 and not control.screen.dark)
server.shutdown()
server.server_close()
shutil.rmtree(DATA, ignore_errors=True)
ok.end()
