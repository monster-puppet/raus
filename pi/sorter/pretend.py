"""The pretend machine of twin.py, in real time and with pictures: lets the control page run on any PC."""
import time, threading, types, collections, numpy as np
from .pictures import cut, find, newest
from .twin import Twin, W, H
class Stopped(Exception): pass
ROAST = dict(light=((46., 12., 22.), (62., 10., 32.)), medium=((38., 11., 17.), (57., 10., 30.)), dark=((27., 7., 9.), (47., 10., 24.)))      # guesses, only for trying things out
class Pretend(Twin):
    roast = 'medium'
    def __init__(s, cal, seed=4):
        super().__init__(seed, beans=900); s.cal = cal; s.col = {i: (np.array(ROAST[s.roast][i]), s.col[i][1]) for i in (0, 1)}; s.last = {}; s.ring = {n: collections.deque(maxlen=24) for n in 'AB'}; s.on = True; s.pico = types.SimpleNamespace(status=[0., 0, 0, 0], tell=lambda l: None); s.fast = False; s.w0 = None
    def _check(s):
        if not s.on: raise Stopped()
    paper = False
    def white(s): return [200.] * 3
    def asked(s, m):
        s.paper = 'Push' in m; s.last = {'A': [], 'B': []}
        s.fast = True
        if '300 beans' in m: s.kind = None; s.empty = False; s.left = 320; s.fast = False
        elif 'GOOD' in m: s.kind = 0; s.empty = False; s.left = 1e9
        elif 'QUAKERS' in m: s.kind = 1; s.empty = False; s.left = 1e9
        elif 'Empty' in m: s.empty = True; s.beans = []
        else: s.kind = None; s.empty = False; s.left = 1e9
    def pump_to(s, bar, wait):
        for p in np.linspace(0, bar, 15): s._check(); s.pico.status[0] = float(p); time.sleep(.02 if s.fast else .12)
        return super().pump_to(bar, wait)
    def trays(s, *a): s._check(); super().trays(*a)
    def fire(s, *a): s._check(); return super().fire(*a)
    def shot(s, cam):
        D = super().shot(cam); s.last[cam] = D; s.ring[cam].append((s.t, None, D)); return D
    def snap(s, k):
        r = [(c, find(s.ring[c], t, lab), lab) for c, t, lab in newest(k)]; return [(c, (lambda d=q[1]: cut(s.draw([d])[0], d[0] / 2, d[1] / 2)), lab) for c, q, lab in r if q]
    def frames(s, seconds):
        a, t0 = time.time(), s.t
        for f in super().frames(seconds):
            s._check(); s.pico.status[0] = s.p + float(np.sin(s.t * 3)) * .06
            if not s.fast:
                d = (s.t - t0) - (time.time() - a)
                if d > .004: time.sleep(d)
            yield f
    def halt(s): s.on = False; s.tr = (50, 0, 50, 0); s.pico.status[0] = 0.
    def stop(s): s.halt()
    def draw(s, D):                                       # a camera picture for the page
        import cv2
        a = np.full((H // 2, W // 2, 3), 14, np.uint8); a[:26] = a[-26:] = (225, 225, 215); r = np.random.default_rng(1)
        for x, y, lab, z in D:
            c = cv2.cvtColor(np.array([[[lab[0] * 2.55, lab[1] + 128, lab[2] + 128]]]).clip(0, 255).astype(np.uint8), cv2.COLOR_LAB2RGB)[0, 0].tolist(); q = 17; o = (int(x / 2), int(y / 2))
            cv2.ellipse(a, o, (int(q * 1.25), int(q * .9)), x * 7 % 180, 0, 360, c, -1, cv2.LINE_AA); cv2.ellipse(a, o, (int(q * 1.1), 1), x * 7 % 180, 0, 360, [int(v * .6) for v in c], 1, cv2.LINE_AA)
        if s.paper: a[26:-26, 90:-90] = (232, 230, 224)
        return a, [(x, y, l, 1100.) for x, y, l, z in D]
