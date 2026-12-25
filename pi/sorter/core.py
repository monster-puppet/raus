"""Decide per bean and fire the right valve at the right time."""
import numpy as np, json, os
from .geometry import Camera, LANES, S_JET, G
from .tracker import Tracker

DEFAULT = dict(g=G, a_s=[0., 1.], a_z=[0., 1.], lanes=LANES.tolist(), latency=[.015] * 4, puff=.012, bias=[0.] * 4,
               hz=[50., 50.], power=[.35, .6], target_rate=30., pressure=1.5, colour=None, exposure_us=200, gains=None, focus=10., strict=0., stop_after=10.)

def load(path): 
    c = dict(DEFAULT)
    if os.path.exists(path): c.update(json.load(open(path)))
    return c
def save(cal, path): json.dump(cal, open(path + '.new', 'w'), indent=1); os.replace(path + '.new', path)

class Sorter:
    MARGIN = .004                      # the command must reach the Pico this long before it is needed
    def __init__(s, hw, cal, mode='sort'):
        s.hw, s.cal, s.mode = hw, cal, mode; s.cam = {'A': Camera(1), 'B': Camera(-1)}; s.tk = Tracker(cal); s.test = None
        s.stat = dict(good=0, rejected=0, too_late=0, hit=0, miss=0); s.times = []; s.seen = []; s.shots = []; s.I = None; s.on_done = None; s.on_reject = None; s.lead = 0.; s.t_start = hw.now()
    def to_mm(s, cam, dets):
        if not dets: return []
        px = np.array([d[0] for d in dets]); py = np.array([d[1] for d in dets]); a, z = s.cam[cam].to_path(px, py)
        if cam == 'A': a = s.cal['a_s'][0] + s.cal['a_s'][1] * a; z = s.cal['a_z'][0] + s.cal['a_z'][1] * z
        return [(a[i], z[i], np.array(d[2], float), d[3]) for i, d in enumerate(dets)]
    def is_quaker(s, k):
        c = s.cal['colour']
        if c is None: return False
        v = [np.dot(c['w'], np.median([l for l, q in zip(k.lab, k.cam) if q == cam], 0)) - c['limit'] + s.cal.get('strict', 0.) for cam in 'AB' if cam in k.cam]
        return max(v) > 0              # pale on one side is enough
    def look(s, k):                    # the first beans are compared with the bean profile
        if len(s.seen) < 150: s.seen.append(np.mean([np.median([l for l, q in zip(k.lab, k.cam) if q == c], 0) for c in 'AB' if c in k.cam], 0))
        return True
    def valves_for(s, z, f):
        """a bean between two lanes gets both valves"""
        d = np.abs(np.array(s.cal['lanes']) - z); o = np.argsort(d); return [int(o[0])] + ([int(o[1])] if d[o[1]] - d[o[0]] < 5 else [])
    def fire(s, k, f, extra=0., puff=None):
        ta = k.arrival(f, s.cal['g'])
        if ta is None: return False
        z = k.at(f, ta, s.cal['g'])[1]; puff = puff or s.cal['puff']; ok = True
        for v in s.valves_for(z, f) if extra == 0. and s.mode == 'sort' else s.valves_for(z, f)[:1]:
            on = ta - s.cal['latency'][v] - puff / 2 + extra; ok = s.hw.fire(v, on, puff) and ok
            k.shot = dict(v=v, on=on, puff=puff, ta=ta, extra=extra)
        if ok: k.fired = f
        else: s.stat['too_late'] += 1
        return ok
    def frame(s, cam, t, dets):
        g = s.cal['g']; s.tk.frame(cam, t, s.to_mm(cam, dets)); now = s.hw.now()
        for k in s.tk.tr:
            if k.decided or len(k.t) < 3: continue
            f = k.fit(g)
            if f is None: continue
            ta = k.arrival(f, g)
            if ta is None: continue
            left = ta - max(s.cal['latency']) - s.cal['puff'] / 2 - s.MARGIN - s.lead - now
            if s.mode == 'watch' and not s.test: continue
            if ('A' in k.cam and 'B' in k.cam and len(k.t) >= 5) or left < .010:
                k.decided = True; s.times.append(ta)
                if s.test: s.test(s, k, f)
                elif s.look(k) and s.is_quaker(k):
                    if s.fire(k, f):                                      # first the puff, then the picture
                        s.stat['rejected'] += 1
                        if s.on_reject: s.on_reject(k)
                else: s.stat['good'] += 1
        for k in s.tk.done:
            if s.on_done: s.on_done(k)
            if k.shot: s.check(k)
        s.tk.done = []
    def deflection(s, k):
        """after the jet a hit bean comes towards camera B and seems to run ahead of its path"""
        g = s.cal['g']; f = k.fit(g, S_JET - 9); 
        if f is None: return []
        return [(t, a - k.at(f, t, g)[0], a) for t, a, c in zip(k.t, k.s, k.cam) if c == 'B' and a > S_JET + 6]
    def where(s, k, q):
        f = k.fit(s.cal['g'], S_JET - 9); v = np.sqrt(max(0., f[2] ** 2 - 2 * s.cal['g'] * f[1])) / 1633. - 1; a = (q[2] - S_JET) / 20.; r = 0.
        A = [i for i, c in enumerate(k.cam) if c == 'A' and k.s[i] < S_JET - 9]; B = [i for i, c in enumerate(k.cam) if c == 'B' and k.s[i] < S_JET - 9]
        if A and B: r = np.mean([k.s[i] - k.at(f, k.t[i], s.cal['g'])[0] for i in B]) - np.mean([k.s[i] - k.at(f, k.t[i], s.cal['g'])[0] for i in A])   # bean flies beside the normal path
        return 1., a, v * 10, r
    def push_seen(s, k, q): return q[1] - float(np.dot(s.cal['bias'], s.where(k, q)))
    def check(s, k):
        d = s.deflection(k); k.shot['defl'] = d; s.shots.append((k, k.shot))
        if d and s.mode == 'sort': s.stat['hit' if s.push_seen(k, d[-1]) > 1.2 else 'miss'] += 1
    def rate(s, now, win=1.):
        s.times = [t for t in s.times if t > now - 5] or s.times[-1:]; return sum(t > now - win for t in s.times) / win
    def finished(s, now): return now - max(s.times[-1] if s.times else 0., s.t_start) > s.cal.get('stop_after', 10.)    # seconds without a single bean: the batch is done
    def flow(s, now):
        """tray 1 follows the number of beans the cameras count"""
        r = s.rate(now); e = s.cal['target_rate'] - r; s.I = np.clip((s.cal['power'][0] if s.I is None else s.I) + e * .0012, .08, .9)
        s.hw.trays(s.cal['hz'][0], float(np.clip(s.I + e * .004, .05, 1.)), s.cal['hz'][1], s.cal['power'][1]); return r
