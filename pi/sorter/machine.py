"""The real machine: a Pico on USB and two Camera Module 3.

It answers the same calls as the virtual machine in twin.py, so the same calibration and the
same sorting run on both.
"""
import base64
import collections
import concurrent.futures
import glob
import hashlib
import os
import queue
import threading
import time

import cv2
import numpy as np

from .core import Stopped
from .pictures import cut, find
from .timing import TURN_EVERY, missing, turn
from .vision import FRAME_RATES, SIZES, Finder

SLOW_TURN = 17900                      # microseconds from picture to picture when the cameras take turns (56 per second)
CAMERA_SILENT = 3.0                    # seconds without a picture: then the camera does not answer
STAMP_TO_PICTURE = 0.004               # seconds from the time stamp that a camera gives a picture to the picture itself
FIRMWARE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'pico', 'app.py')

now = lambda: time.clock_gettime(time.CLOCK_BOOTTIME)      # the clock that the cameras use

VOLT_OK = (0.3, 4.7)               # what the pressure sensor can give, as in pico/app.py


class Pico:
    """The Pico does everything that has to happen at an exact moment: valves, trays, pump and light.

    One line of text per command. The commands themselves are explained in pico/app.py.
    """

    def __init__(self, port=None):
        import serial
        ports = [port] if port else self._ports()
        if not ports:
            raise RuntimeError('The Pico was not found. Check its USB cable.')
        self.serial = serial.Serial(ports[0], 115200, timeout=0.5)
        self.lock = threading.Lock()
        self.offset = 0.0              # the clock of the Pico minus our clock, in microseconds
        self.locked = False
        self.status = [0.0] * 5        # bar, pump on, seconds the pump has run, puffs that came too late, volts of the pressure sensor
        self.air = False               # was the compressor asked for?
        self.error = None
        self.check()
        self.sync()
        self.alive = True
        self._thread = threading.Thread(target=self._beat, daemon=True)
        self._thread.start()

    @staticmethod
    def _ports():
        return glob.glob('/dev/serial/by-id/*MicroPython*') + glob.glob('/dev/ttyACM*')

    def check(self, file=FIRMWARE):
        """The Pico must run the program that belongs to this version. If it does not, it gets it now, over the USB cable."""
        try:
            with open(file, 'rb') as f:
                program = f.read().replace(b'\r\n', b'\n')
        except OSError:
            return
        wanted = hashlib.sha256(program).hexdigest()
        try:
            running = self.ask('I', 'I')
        except RuntimeError as e:
            if 'Pico: ' not in str(e):
                raise
            return                                         # a program from before the Pico could do this
        if running and running[0] == wanted[:12]:
            return
        self.ask(f'U {len(program)}', 'U')
        for start in range(0, len(program), 120):
            self.ask(f'W {start // 120} {base64.b64encode(program[start:start + 120]).decode()}', 'W')
        self.ask(f'Y {wanted}', 'Y')
        running = self._wait_for_restart()
        if running[0] != wanted[:12]:
            raise RuntimeError('The Pico went back to its old program. The update of the Pico did not work.')

    def _wait_for_restart(self):
        """The Pico starts again: its USB connection goes away for a moment. Returns what it then says it runs."""
        import serial
        port = self.serial.port
        self.serial.close()
        end = time.time() + 20
        while True:
            time.sleep(1.0)
            try:
                self.serial = serial.Serial((self._ports() + [port])[0], 115200, timeout=0.5)
                return self.ask('I', 'I')
            except Exception:
                if time.time() > end:
                    raise RuntimeError('The Pico does not answer after its update. Pull the plug, wait ten seconds, and try again.')

    def _allowed(self, line):
        """After halt() only questions and "all off" go through."""
        if self.locked and line[0] not in 'STXI':
            raise Stopped()

    def halt(self):
        """Everything off at once. Any thread may call this."""
        self.locked = True
        self.tell('X')

    def close(self):
        self.alive = False
        self._thread.join(3)
        self.serial.close()

    def ask(self, line, head):
        """Sends one line and waits for the answer that begins with `head`. Returns the words after it."""
        with self.lock:
            self._allowed(line)
            self.serial.write((line + '\n').encode())
            end = time.time() + 1.5
            while time.time() < end:
                words = self.serial.readline().decode(errors='ignore').split()
                if words and words[0] == 'E':
                    raise RuntimeError('Pico: ' + ' '.join(words[1:]))
                if words and words[0] == head:
                    return words[1:]
        raise RuntimeError('The Pico does not answer. Check the USB cable.')

    def tell(self, line):
        """Sends one line that needs no answer."""
        with self.lock:
            self._allowed(line)
            self.serial.write((line + '\n').encode())
        if line[0] == 'P':
            self.air = float(line[1:]) > 0

    def sync(self, tries=15):
        """Compares the two clocks. The quickest of the answers tells it best."""
        best = (9.0, 0)
        for i in range(tries):
            before = now()
            pico_us = int(self.ask(f'T {i}', 'T')[1])
            after = now()
            if after - before < best[0]:
                best = (after - before, pico_us - (before + after) / 2 * 1e6)
        self.offset = best[1]

    def us(self, t):
        """A time of our clock, as the Pico counts it. MicroPython's ticks_us starts again at 2^30."""
        return int(t * 1e6 + self.offset) & 0x3FFFFFFF

    def _beat(self):
        """Four times a second: how is the air? Every ten seconds the clocks are compared again."""
        beats = deaf = 0
        while self.alive:
            time.sleep(0.25)
            beats += 1
            try:
                self.status = [float(x) for x in self.ask('S', 'S')]
                bad = self.air and len(self.status) > 4 and not VOLT_OK[0] <= self.status[4] <= VOLT_OK[1]
                deaf = deaf + 1 if bad else 0
                if deaf >= 3:
                    self.error = 'The pressure sensor gives no proper signal, so the compressor stays off. Check its wires.'
                if beats % 40 == 0:
                    self.sync(5)
            except Exception as e:
                self.error = str(e)


class Machine:
    def __init__(self, cal, port=None, size=SIZES[0], exact=True, rate=120):
        from picamera2 import Picamera2
        from libcamera import controls
        self.pico = Pico(port)
        self.cal = cal
        self.exact = exact             # the colour of a bean from all its pixels, or faster
        self.rate = rate               # pictures per second of each camera
        self.newest_a = None           # when camera A took its newest picture
        self.size = size               # of the pictures that the program looks at. The camera makes them small by itself
        self.cameras = {}
        self.finders = {}
        self.bright = False            # long exposure, only for looking: see show_bright
        self.last = {}                 # for each camera its newest picture and the beans in it: the control page shows them
        self.taken = {}                # for each camera how its newest picture was taken: what the camera says, and the pictures per second
        self.ring = {cam: collections.deque(maxlen=24) for cam in 'AB'}     # the last pictures: photos of single beans are cut from them
        self.dropped = 0               # pictures that the program had no time for
        self.skipped = {'A': 0, 'B': 0}                    # pictures that a camera left out, or that were gone before the program came for them
        self._waiting = queue.Queue(8)
        self.silent = None             # the camera that does not answer
        self._running = False
        self._threads = []
        try:
            self._open(Picamera2, controls)
        except BaseException:
            self.stop()
            raise

    def _open(self, Picamera2, controls):
        cal = self.cal
        if len(Picamera2.global_camera_info()) < 2:
            raise RuntimeError('Two cameras are needed. Check both camera cables.')
        for cam, number in (('A', 0), ('B', 1)):
            camera = Picamera2(number)
            self.cameras[cam] = camera
            camera.configure(camera.create_video_configuration(
                main=dict(size=self.size, format='RGB888'), sensor=dict(output_size=FRAME_RATES[self.rate], bit_depth=10),
                buffer_count=6, controls=dict(FrameRate=self.rate)))
            gains = cal['gains'] or (2.0, 2.0)
            camera.set_controls(dict(
                **self._short_exposure(), AwbEnable=False,
                ColourGains=tuple(gains), AfMode=controls.AfModeEnum.Manual, LensPosition=float(cal['focus'])))
            try:
                camera.start()
            except Exception as error:
                raise RuntimeError(self._no_answer(cam)) from error
            self.finders[cam] = Finder(self.size, self.exact)
            if self.rate < 100:
                camera.set_controls(dict(FrameDurationLimits=(SLOW_TURN, SLOW_TURN)))
        self.pico.tell('L 1')                              # light on
        time.sleep(1.0)
        for cam, camera in self.cameras.items():           # nothing falls yet: this is what the empty machine looks like
            self.finders[cam].learn([np.ascontiguousarray(self._take(cam)[:, :, ::-1]) for _ in range(25)])
        self._running = True
        self._threads = [threading.Thread(target=self._watch, args=(cam,), daemon=True) for cam in 'AB']
        for thread in self._threads:
            thread.start()

    def _take(self, cam, how='capture_array'):
        """The next picture of a camera. A camera with a bad cable is found and started, but never gives one."""
        try:
            return getattr(self.cameras[cam], how)(wait=CAMERA_SILENT)
        except (TimeoutError, concurrent.futures.TimeoutError) as error:
            raise RuntimeError(self._no_answer(cam)) from error

    def _no_answer(self, cam):
        self.silent = cam
        return f'Camera {cam} does not answer. Check both ends of its flat cable, with the power off.'

    def _short_exposure(self):
        """What sorting needs: falling beans must be sharp, so the pictures are dark."""
        return dict(AeEnable=False, ExposureTime=int(self.cal['exposure_us']), AnalogueGain=8.0)

    def show_bright(self, bright):
        """For looking and aiming only: the cameras choose the exposure themselves, up to a whole picture time.
        Beans are not looked for in such pictures. No job ever uses this."""
        self.bright = bright
        for camera in self.cameras.values():
            camera.set_controls(dict(AeEnable=True) if bright else self._short_exposure())

    def _watch(self, cam):
        """One thread per camera: takes each picture as it comes and finds the beans in it."""
        finder = self.finders[cam]
        lasts, count = SLOW_TURN, 0
        before = None                                      # the time of the picture before this one
        apart = 1 / self.rate                              # seconds from one picture to the next
        while self._running:
            try:
                request = self._take(cam, 'capture_request')
            except RuntimeError:
                return                                     # frames() says it
            told = request.get_metadata()
            t = told['SensorTimestamp'] / 1e9 + STAMP_TO_PICTURE
            if before is not None:
                apart += ((t - before) - apart) * 0.05     # smoothed over about 20 pictures
                self.skipped[cam] += missing(t - before, 1 / self.rate)
            before = t
            self.taken[cam] = (told, 1 / max(apart, 1e-4))
            count += 1
            if cam == 'A':
                self.newest_a = t
            elif self.rate < 100 and self.newest_a and count % TURN_EVERY == 0:
                new = turn((t - self.newest_a) * 1e6, SLOW_TURN)
                if new != lasts:
                    self.cameras[cam].set_controls(dict(FrameDurationLimits=(new, new)))
                    lasts = new
            picture = cv2.cvtColor(request.make_array('main'), cv2.COLOR_BGR2RGB)
            request.release()
            beans = [] if self.bright else finder(picture)
            self.last[cam] = (picture, beans)
            self.ring[cam].append((t, picture, beans))
            try:
                self._waiting.put_nowait((cam, t, beans))
            except queue.Full:
                self.dropped += 1

    def now(self):
        return now()

    def frames(self, seconds):
        """What both cameras see for so many seconds, as (camera, time, beans)."""
        end = now() + seconds
        while now() < end:
            if self.pico.locked:
                raise Stopped()
            if self.pico.error:
                raise RuntimeError(self.pico.error)
            if self.silent:
                raise RuntimeError(self._no_answer(self.silent))
            try:
                yield self._waiting.get(timeout=0.1)
            except queue.Empty:
                pass

    def lost(self):
        """What did not come in time since the machine was switched on: pictures that the sorter never got,
        and puffs that reached the Pico too late."""
        return sum(self.skipped.values()) + self.dropped, int(self.pico.status[3])

    def how(self):
        """How each camera takes its pictures right now: for the line on the live pictures."""
        return {cam: dict(iso=round(told.get('AnalogueGain', 0) * 100), exposure_us=round(told.get('ExposureTime', 0)),
                          fps=round(fps), focus=round(told.get('LensPosition') or 0, 1)) for cam, (told, fps) in list(self.taken.items())}

    def look(self, cam):
        """The newest picture of one camera and the beans in it, or None before the first picture."""
        return self.last.get(cam)

    def snap(self, track):
        """Photos of one bean, cut from the newest picture of each camera that saw it: (camera, photo, [L, a, b])."""
        photos = []
        for cam, t, lab in track.newest_looks():
            found = find(self.ring[cam], t, lab)
            if found:
                picture, bean = found
                photos.append((cam, cut(picture, bean[0], bean[1]), lab))
        return photos

    def burst(self):
        """The last pictures of both cameras, about a fifth of a second: (camera, time, picture, beans in it)."""
        return [(cam, t, picture, beans) for cam in 'AB' for t, picture, beans in list(self.ring[cam])]

    # ---- what the Pico does
    def trays(self, hz1, power1, hz2, power2):
        self.pico.tell(f'V {hz1:.1f} {power1:.3f} {hz2:.1f} {power2:.3f}')

    def fire(self, valve, on, length):
        """A puff of this valve at the time `on`. False if that is too soon to still reach the Pico."""
        if on < now() + 0.0015:
            return False
        self.pico.tell(f'F {valve} {self.pico.us(on)} {int(length * 1e6)}')
        return True

    def bar(self):
        return float(self.pico.ask('S', 'S')[0])

    def pump_to(self, bar, wait):
        """Fills the tank. Returns the pressure that was reached within `wait` seconds."""
        self.pico.tell(f'P {bar}')
        end = time.time() + wait
        while time.time() < end and self.bar() < bar - 0.1:
            if self.pico.error:
                raise RuntimeError(self.pico.error)
            time.sleep(0.2)
        return self.bar()

    def leak(self, seconds):
        """How much pressure is lost in so many seconds, with the pump off."""
        self.bar()                     # a Pico that does not answer is noticed here, before anything is changed
        self.pico.tell('P 0')
        before = self.bar()
        time.sleep(seconds)
        after = self.bar()
        self.pico.tell(f"P {self.cal['pressure']}")
        time.sleep(2)
        return max(0.0, before - after)

    def dip(self, valve, microseconds):
        """Opens one valve and returns what the pressure sensor read meanwhile, every half millisecond."""
        time.sleep(0.6)
        return [int(x) for x in self.pico.ask(f'D {valve} {microseconds}', 'D')]

    def white(self):
        """White paper is in front of camera B: sets the colour balance of both cameras. Returns the colour of the paper."""
        gains = [2.0, 2.0]
        for _ in range(8):
            paper = self._take('B')[100:330, 150:600, ::-1].reshape(-1, 3).astype(float)
            colour = np.median(paper, 0)
            gains = [float(np.clip(gains[0] * colour[1] / max(colour[0], 1), 0.5, 8)),
                     float(np.clip(gains[1] * colour[1] / max(colour[2], 1), 0.5, 8))]
            for each in self.cameras.values():
                each.set_controls(dict(ColourGains=tuple(gains)))
            time.sleep(0.3)
        self.cal['gains'] = gains
        return colour

    def halt(self):
        self.pico.halt()

    def stop(self):
        """Everything off, and lets go of the cameras and the Pico so that the next run can open them again."""
        self._running = False
        try:
            self.pico.halt()
        finally:
            for thread in self._threads:
                thread.join(2)
            for cam, camera in self.cameras.items():
                if cam == self.silent:                     # it still waits for a picture, and would wait with closing too
                    try:
                        camera.cancel_all_and_flush()
                    except Exception:
                        pass
                for close in (camera.stop, camera.close):
                    try:
                        close()
                    except Exception:
                        pass
            self.pico.close()
