"""The virtual machine of twin.py in real time and with pictures: lets the control page run on any PC."""
import collections
import time
import types

import numpy as np

from . import questions
from .core import Stopped
from .geometry import WIDTH, HEIGHT
from .pictures import cut, find
from .twin import Twin
from .vision import SIZES

# L, a, b of good beans and of quakers for three roasts. Guesses, only for trying things out.
ROAST = dict(light=((46.0, 12.0, 22.0), (62.0, 10.0, 32.0)),
             medium=((38.0, 11.0, 17.0), (57.0, 10.0, 30.0)),
             dark=((27.0, 7.0, 9.0), (47.0, 10.0, 24.0)))


class Pretend(Twin):
    roast = 'medium'                   # the control page of the pretend machine can change what is in the hopper

    def __init__(self, cal, seed=4, size=SIZES[-1], rate=120):
        super().__init__(seed, beans=900)
        self.cal = cal
        self.size = size
        self.rate = rate
        self.picture_every = {cam: every * 120 / rate for cam, every in self.picture_every.items()}
        self.colours = {kind: (np.array(ROAST[self.roast][kind]), self.colours[kind][1]) for kind in (0, 1)}
        self.last = {}
        self.bright = False
        self.ring = {cam: collections.deque(maxlen=24) for cam in 'AB'}
        self.pico = types.SimpleNamespace(status=[0.0, 0, 0, 0, 0.5], tell=lambda line: None, error=None)
        self.paper = False             # the strip of white paper is in front of camera B
        self._running = True
        self._fast = False             # no need to wait for the clock when the owner is not watching beans

    def _check(self):
        if not self._running:
            raise Stopped()

    def asked(self, question):
        """The owner was asked to do something. Here it happens by itself."""
        self.paper = question in (questions.PAPER_IN, questions.PAPER_NOT_SEEN)
        self.last = {'A': [], 'B': []}
        self._fast = True
        if question == questions.POUR_BEANS:
            self.kind, self.empty, self.beans_left, self._fast = None, False, 320, False
        elif question == questions.GOOD_BEANS:
            self.kind, self.empty, self.beans_left = 0, False, 1e9
        elif question == questions.QUAKERS:
            self.kind, self.empty, self.beans_left = 1, False, 1e9
        elif question == questions.RUN_EMPTY:
            self.empty, self.beans = True, []
        else:
            self.kind, self.empty, self.beans_left = None, False, 1e9

    def let_fall(self):
        """One single bean, for the drop test."""
        self._due, self.clump = 1.5, 0
        self._spawn(0.0)

    def white(self):
        return [200.0] * 3

    def pump_to(self, bar, wait):
        for pressure in np.linspace(0, bar, 15):
            self._check()
            self.pico.status[0] = float(pressure)
            time.sleep(0.02 if self._fast else 0.12)
        return super().pump_to(bar, wait)

    def trays(self, *settings):
        self._check()
        super().trays(*settings)

    def fire(self, *puff):
        self._check()
        return super().fire(*puff)

    def shot(self, cam):
        beans = super().shot(cam)
        self.last[cam] = beans
        self.ring[cam].append((self.clock, None, beans))
        return beans

    def look(self, cam):
        """The newest picture of one camera and the beans in it. It is only drawn now, when somebody wants to see it."""
        beans = self.last.get(cam)
        if beans is None:
            return None
        picture, found = self.draw(beans)
        return (np.minimum(picture.astype(np.uint16) * 2 + 60, 255).astype(np.uint8), []) if self.bright else (picture, found)

    def show_bright(self, bright):
        self.bright = bright

    def how(self):
        taken = dict(iso=300, exposure_us=8000) if self.bright else dict(iso=800, exposure_us=round(self.cal['exposure_us']))
        return {cam: dict(taken, fps=self.rate, focus=float(self.cal['focus'])) for cam in self.last}

    def snap(self, track):
        """Photos of one bean, like the real machine gives them. They are only drawn when somebody needs them."""
        photos = []
        for cam, t, lab in track.newest_looks():
            found = find(self.ring[cam], t, lab)
            if found:
                bean = found[1]
                photos.append((cam, lambda bean=bean: cut(self.draw([bean])[0], bean[0], bean[1]), lab))
        return photos

    def burst(self):
        """The last pictures of both cameras, like the real machine gives them. They are only drawn when somebody needs them."""
        return [(cam, t, lambda beans=beans: self.draw(beans)[0], beans) for cam in 'AB' for t, _, beans in list(self.ring[cam])]

    def frames(self, seconds):
        started, clock_then = time.time(), self.clock
        for frame in super().frames(seconds):
            self._check()
            self.pico.status[0] = self.pressure + float(np.sin(self.clock * 3)) * 0.06
            if not self._fast:
                ahead = (self.clock - clock_then) - (time.time() - started)
                if ahead > 0.004:
                    time.sleep(ahead)
            yield frame

    def halt(self):
        self._running = False
        self.tray_command = (50, 0, 50, 0)
        self.pico.status[0] = 0.0

    def stop(self):
        self.halt()

    def draw(self, beans):
        """A camera picture for the control page: (the picture, the beans in it)."""
        import cv2
        picture = np.full((HEIGHT // 2, WIDTH // 2, 3), 14, np.uint8)
        picture[:26] = picture[-26:] = (225, 225, 215)
        for x, y, lab, _ in beans:
            pixel = np.array([[[lab[0] * 2.55, lab[1] + 128, lab[2] + 128]]]).clip(0, 255).astype(np.uint8)
            colour = cv2.cvtColor(pixel, cv2.COLOR_LAB2RGB)[0, 0].tolist()
            middle, turned = (int(x / 2), int(y / 2)), x * 7 % 180
            cv2.ellipse(picture, middle, (21, 15), turned, 0, 360, colour, -1, cv2.LINE_AA)
            cv2.ellipse(picture, middle, (18, 1), turned, 0, 360, [int(v * 0.6) for v in colour], 1, cv2.LINE_AA)
        if self.paper:
            picture[26:-26, 90:-90] = (232, 230, 224)
        if picture.shape[1] != self.size[0]:
            picture = cv2.resize(picture, self.size, interpolation=cv2.INTER_AREA)
        return picture, [(x, y, lab, 1100.0) for x, y, lab, _ in beans]
