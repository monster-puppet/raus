"""the control page with the REAL hardware code, on stand-ins for the Pico and the cameras. Runs on any PC: python test_web.py"""
import sys, time, types, threading, tempfile, os, numpy as np
if not hasattr(time, 'CLOCK_BOOTTIME'): time.CLOCK_BOOTTIME = 0; time.clock_gettime = lambda c: time.perf_counter()
ok = lambda n, x: print('ok ' if x else 'BAD', n)
sent = []; ncam = [2]; open_now = []; mute = [False]; pico = ['old program!']; got = bytearray()
import hashlib, base64
class Serial:
    def __init__(s, *a, **k): s.o = []; open_now.append('pico')
    def write(s, b):
        l = b.decode().strip(); sent.append(l); a = l.split()
        if mute[0]: return
        if a[0] == 'T': s.o.append(f'T {a[1]} {int(time.perf_counter() * 1e6) & 0x3FFFFFFF}')
        if a[0] == 'S': s.o.append('S 2.000 1 5 0')
        if a[0] == 'I': s.o.append('I ' + pico[0])
        if a[0] == 'U': got.clear(); s.o.append('U 0')
        if a[0] == 'W': got.extend(base64.b64decode(a[2])); s.o.append(f'W {len(got)}')
        if a[0] == 'Y': ok('Pico gets the whole new program', hashlib.sha256(got).hexdigest() == a[1]); pico[0] = a[1][:12]; s.o.append('Y 1')
        if a[0] == 'F': s.o.append('F 1')
    def readline(s): return (s.o.pop(0) + '\n').encode() if s.o else (time.sleep(.01), b'')[1]
    def close(s): open_now.remove('pico')
    port = 'TEST'
class Req:
    def get_metadata(s): return dict(SensorTimestamp=int(time.perf_counter() * 1e9))
    def make_array(s, n): return np.full((432, 768, 3), 12, np.uint8)
    def release(s): pass
class Cam:
    global_camera_info = staticmethod(lambda: [0] * ncam[0])
    def __init__(s, i): s.i = i; assert ('cam', i) not in open_now, 'camera still open'; open_now.append(('cam', i))
    def create_video_configuration(s, **k): return k
    def configure(s, c): pass
    def set_controls(s, c): pass
    def start(s): pass
    def stop(s): pass
    def close(s): open_now.remove(('cam', s.i))
    def capture_array(s): return np.full((432, 768, 3), 12, np.uint8)
    def capture_request(s): time.sleep(1 / 120); return Req()
sys.modules['serial'] = types.SimpleNamespace(Serial=Serial); sys.modules['picamera2'] = types.SimpleNamespace(Picamera2=Cam)
sys.modules['libcamera'] = types.SimpleNamespace(controls=types.SimpleNamespace(AfModeEnum=types.SimpleNamespace(Manual=0)))
import web, sorter.machine as M
M.glob.glob = lambda p: ['TEST'] if 'ACM' in p else []
c = web.Control(); d = tempfile.mkdtemp(); c.file = os.path.join(d, 'c.json'); c.log = os.path.join(d, 'b.csv'); c.dir = d; c.beans = web.Profiles(os.path.join(d, 'p.json'), {}); c.cal['machine'] = 1.5; c.beans.put('test', 'Test', colour=dict(w=[1., 0, 0], limit=50., good=[30., 0, 0]), start={k: c.cal[k] for k in web.OWN})
def until(f, sec=8):
    e = time.time() + sec
    while time.time() < e and not f(): time.sleep(.02)
    return f()
free = lambda: until(lambda: not c.busy()) and not open_now
for r in (1, 2):
    c.eye.want(); ok(f'cameras on, round {r}', until(lambda: c.show()['cams']) and not c.busy()); j = c.picture('A'); ok('picture', j and j[:2] == b'\xff\xd8'); ok('nobody looks: all closed again', until(lambda: not open_now, 12) and not c.show()['cams'])
ok('Pico was updated only once', sum(x[0] == 'U' for x in sent) == 1)
c.start('sort'); until(lambda: c.state == 'running' and any(x[0] == 'V' for x in sent)); time.sleep(.5); sent.clear(); c.stop(); free()
ok('after stop only X, S and T are sent: ' + ' '.join(sorted({x[0] for x in sent})), {x[0] for x in sent} <= set('XST') and any(x[0] == 'X' for x in sent))
c.start('sort'); t = time.time(); ok('no beans: switches itself off', until(lambda: c.state == 'done', 25)); print('    after %.0f s' % (time.time() - t)); ok('closed', free())
c.start('trays'); until(lambda: c.state == 'running'); c.set_trays([55, .4, 52, .7]); ok('tray sliders reach the Pico', until(lambda: 'V 55.0 0.400 52.0 0.700' in sent)); c.stop(); ok('closed', free())
c.start('calibrate'); ok('asks for paper', until(lambda: c.question)); c.stop(); ok('cancel at a question changes nothing', free() and c.state == 'idle' and not os.path.exists(c.file))
c.eye.want(); until(lambda: c.show()['cams']); c.start('trays'); ok('a job closes the cameras first', until(lambda: c.state == 'running') and open_now == ['pico']); c.eye.want(); ok('and they stay closed', open_now == ['pico'] and not c.show()['cams']); c.stop(); ok('closed', free())
c.eye.want(); time.sleep(.2); c.start('sort'); ok('also while they are still opening', until(lambda: c.state == 'running' and c.show()['cams']) and len(open_now) == 3); c.stop(); ok('closed', free())
ncam[0] = 1; c.eye.want(); ok('one camera missing', until(lambda: c.show()['eye']) and not open_now); print('   ', c.eye.error); c.start('sort'); ok('and when sorting', free() and c.error); ncam[0] = 2; c.eye.bad = 0
c.start('sort'); until(lambda: c.show()['cams']); mute[0] = True; ok('Pico silent: stops with a message', until(lambda: not c.busy(), 15) and c.error); print('   ', c.error); ok('closed', not open_now); mute[0] = False
M.glob.glob = lambda p: []; c.start('trays'); ok('no Pico', free() and c.error); print('   ', c.error)
