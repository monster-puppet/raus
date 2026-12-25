"""The real machine: Pico over USB, two Camera Module 3. Same functions as twin.py, so the same calibration runs on both."""
import time, threading, queue, glob, collections, os, hashlib, base64, cv2, numpy as np
from .pictures import cut, find, newest
from .vision import Finder
now = lambda: time.clock_gettime(time.CLOCK_BOOTTIME)      # the clock the cameras use

class Stopped(Exception): pass

class Pico:
    def __init__(s, port=None):
        import serial
        ports = [port] if port else glob.glob('/dev/serial/by-id/*MicroPython*') + glob.glob('/dev/ttyACM*')
        if not ports: raise RuntimeError('The Pico was not found. Check its USB cable.')
        s.p = serial.Serial(ports[0], 115200, timeout=.5); s.lock = threading.Lock(); s.off = 0.; s.locked = False; s.status = [0.] * 4; s.check(); s.sync(); s.alive = True
        s.th = threading.Thread(target=s._beat, daemon=True); s.th.start()
    def check(s, file=os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'pico', 'app.py')):
        """the Pico must run the program that belongs to this version. If not, it gets it now, over the USB cable"""
        try:
            with open(file, 'rb') as f: b = f.read().replace(b'\r\n', b'\n')
        except OSError: return
        h = hashlib.sha256(b).hexdigest()
        try: i = s.ask('I', 'I')
        except RuntimeError as e:
            if 'Pico: ' not in str(e): raise
            i = None                                           # a program from before this could be done
        if i is None or i and i[0] == h[:12]: return
        s.ask(f'U {len(b)}', 'U')
        for n in range(0, len(b), 120): s.ask(f'W {n // 120} {base64.b64encode(b[n:n + 120]).decode()}', 'W')
        s.ask(f'Y {h}', 'Y'); port = s.p.port; s.p.close(); end = time.time() + 20; import serial
        while True:                                            # it starts again: the USB connection goes away for a moment
            time.sleep(1.)
            try: s.p = serial.Serial((glob.glob('/dev/serial/by-id/*MicroPython*') + glob.glob('/dev/ttyACM*') + [port])[0], 115200, timeout=.5); i = s.ask('I', 'I'); break
            except Exception:
                if time.time() > end: raise RuntimeError('The Pico does not answer after its update. Pull the plug, wait ten seconds, and try again.')
        if i[0] != h[:12]: raise RuntimeError('The Pico went back to its old program. The update of the Pico did not work.')
    def _allowed(s, line):                                     # after halt() only questions and "all off" go through
        if s.locked and line[0] not in 'STXI': raise Stopped()
    def halt(s): s.locked = True; s.tell('X')                  # everything off at once, from any thread
    def close(s): s.alive = False; s.th.join(3); s.p.close()
    def ask(s, line, head):
        with s.lock:
            s._allowed(line); s.p.write((line + '\n').encode()); end = time.time() + 1.5
            while time.time() < end:
                r = s.p.readline().decode(errors='ignore').split()
                if r and r[0] == 'E': raise RuntimeError('Pico: ' + ' '.join(r[1:]))
                if r and r[0] == head: return r[1:]
        raise RuntimeError('The Pico does not answer. Check the USB cable.')
    def tell(s, line):
        with s.lock: s._allowed(line); s.p.write((line + '\n').encode())
    def sync(s, n=15):
        best = (9., 0)
        for i in range(n):
            a = now(); us = int(s.ask(f'T {i}', 'T')[1]); b = now()
            if b - a < best[0]: best = (b - a, us - (a + b) / 2 * 1e6)
        s.off = best[1]
    def us(s, t): return int(t * 1e6 + s.off) & 0x3FFFFFFF     # MicroPython ticks_us wraps at 2^30
    def _beat(s):
        k = 0
        while s.alive:
            time.sleep(.25); k += 1
            try:
                s.status = [float(x) for x in s.ask('S', 'S')]
                if k % 40 == 0: s.sync(5)
            except Exception as e: s.error = str(e)

class Machine:
    def __init__(s, cal, port=None):
        from picamera2 import Picamera2; from libcamera import controls
        s.pico = Pico(port); s.cal = cal; s.q = queue.Queue(8); s.find = {}; s.cams = {}; s.dropped = 0; s.last = {}; s.ring = {n: collections.deque(maxlen=24) for n in 'AB'}; s.on = False; s.th = []
        try: s._open(Picamera2, controls)
        except BaseException: s.stop(); raise
    def _open(s, Picamera2, controls):
        cal = s.cal
        if len(Picamera2.global_camera_info()) < 2: raise RuntimeError('Two cameras are needed. Check both camera cables.')
        for name, i in (('A', 0), ('B', 1)):
            c = Picamera2(i); s.cams[name] = c; c.configure(c.create_video_configuration(main=dict(size=(768, 432), format='RGB888'), sensor=dict(output_size=(1536, 864), bit_depth=10), buffer_count=6, controls=dict(FrameRate=120)))
            g = cal['gains'] or (2., 2.); c.set_controls(dict(AeEnable=False, AwbEnable=False, ExposureTime=int(cal['exposure_us']), AnalogueGain=8., ColourGains=tuple(g), AfMode=controls.AfModeEnum.Manual, LensPosition=float(cal['focus']))); c.start(); s.find[name] = Finder()
        s.pico.tell('L 1'); time.sleep(1.)
        for n, c in s.cams.items(): s.find[n].learn([np.ascontiguousarray(c.capture_array()[:, :, ::-1]) for _ in range(25)])
        s.on = True
        s.th = [threading.Thread(target=s._loop, args=(n,), daemon=True) for n in 'AB']; [t.start() for t in s.th]
    def _loop(s, n):
        c, f = s.cams[n], s.find[n]
        while s.on:
            r = c.capture_request(); t = r.get_metadata()['SensorTimestamp'] / 1e9; a = cv2.cvtColor(r.make_array('main'), cv2.COLOR_BGR2RGB); r.release(); d = f(a); s.last[n] = (a, d); s.ring[n].append((t + .004, a, d))
            try: s.q.put_nowait((n, t + .004, d))
            except queue.Full: s.dropped += 1
    def now(s): return now()
    def snap(s, k):
        r = [(c, find(s.ring[c], t, lab), lab) for c, t, lab in newest(k)]; return [(c, cut(q[0], q[1][0] / 2, q[1][1] / 2), lab) for c, q, lab in r if q]
    def frames(s, seconds):
        end = now() + seconds
        while now() < end:
            if s.pico.locked: raise Stopped()
            if getattr(s.pico, 'error', None): raise RuntimeError(s.pico.error)
            try: yield s.q.get(timeout=.1)
            except queue.Empty: pass
    def trays(s, h1, p1, h2, p2): s.pico.tell(f'V {h1:.1f} {p1:.3f} {h2:.1f} {p2:.3f}')
    def fire(s, v, on, ln):
        if on < now() + .0015: return False
        s.pico.tell(f'F {v} {s.pico.us(on)} {int(ln * 1e6)}'); return True
    def bar(s): return float(s.pico.ask('S', 'S')[0])
    def pump_to(s, bar, wait):
        s.pico.tell(f'P {bar}'); end = time.time() + wait
        while time.time() < end and s.bar() < bar - .1: time.sleep(.2)
        return s.bar()
    def leak(s, sec): p = s.bar(); s.pico.tell('P 0'); a = s.bar(); time.sleep(sec); b = s.bar(); s.pico.tell(f"P {s.cal['pressure']}"); time.sleep(2); return max(0., a - b)
    def dip(s, v, us): time.sleep(.6); return [int(x) for x in s.pico.ask(f'D {v} {us}', 'D')]
    def white(s):
        """white paper in view: set the colour balance and the light level"""
        c = s.cams['B']; g = [2., 2.]
        for _ in range(8):
            a = c.capture_array()[100:330, 150:600, ::-1].reshape(-1, 3).astype(float); m = np.median(a, 0); g = [float(np.clip(g[0] * m[1] / max(m[0], 1), .5, 8)), float(np.clip(g[1] * m[1] / max(m[2], 1), .5, 8))]
            for k in s.cams.values(): k.set_controls(dict(ColourGains=tuple(g)))
            time.sleep(.3)
        s.cal['gains'] = g; return m
    def halt(s): s.pico.halt()
    def stop(s):
        """everything off, and let go of the cameras and the Pico so that the next run can open them again"""
        s.on = False
        try: s.pico.halt()
        finally:
            [t.join(2) for t in s.th]
            for c in s.cams.values():
                for f in (c.stop, c.close):
                    try: f()
                    except Exception: pass
            s.pico.close()
