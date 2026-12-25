"""Follow every bean from picture to picture and predict when it reaches the air jets."""
import numpy as np
from .geometry import S_JET, G

class Track:
    __slots__ = ('t', 's', 'z', 'cam', 'lab', 'area', 'decided', 'fired', 'shot', 'id', 'last')
    def __init__(k, i): k.t, k.s, k.z, k.cam, k.lab, k.area = [], [], [], [], [], []; k.decided = False; k.fired = None; k.shot = None; k.id = i; k.last = 0.
    def add(k, cam, t, s, z, lab, area): k.t.append(t); k.s.append(s); k.z.append(z); k.cam.append(cam); k.lab.append(lab); k.area.append(area); k.last = t
    def fit(k, g, upto=None):
        """start and speed with known gravity: s = s0 + v (t-t0) + g/2 (t-t0)^2"""
        t = np.array(k.t); s = np.array(k.s); z = np.array(k.z)
        if upto is not None: m = s < upto; t, s, z = t[m], s[m], z[m]
        if len(t) < 2: return None
        t0 = t.mean(); d = t - t0; y = s - g / 2 * d * d
        if np.ptp(d) < .004: return None
        v = (d @ (y - y.mean())) / (d @ d); vz = (d @ (z - z.mean())) / (d @ d)
        if len(t) < 4: vz *= .6
        return t0, y.mean(), v, z.mean(), vz
    def at(k, f, t, g): d = t - f[0]; return f[1] + f[2] * d + g / 2 * d * d, f[3] + f[4] * d
    def arrival(k, f, g, s=S_JET):
        c = f[1] - s; disc = f[2] ** 2 - 2 * g * c
        return None if disc < 0 else f[0] + (-f[2] + np.sqrt(disc)) / g

class Tracker:
    V0 = 1650.                        # normal speed at the look line, mm/s
    def __init__(s, cal): s.cal = cal; s.tr = []; s.n = 0; s.count = 0; s.done = []
    def frame(s, cam, t, dets):
        """dets: list of (s, z, lab, area) already in mm. A and B may arrive in any order."""
        g = s.cal['g']; free = list(range(len(dets))); cand = []
        for k in s.tr:
            f = k.fit(g) or (k.t[-1], k.s[-1], np.sqrt(max(4e5, s.V0 ** 2 + 2 * g * k.s[-1])), k.z[-1], 0.); ps, pz = k.at(f, t, g); tol = 5. if len(k.t) > 2 else 9.
            for i in free:
                ds, dz = dets[i][0] - ps, dets[i][1] - pz
                ahead = 16. if k.shot and ps > S_JET - 4 else 0.        # a bean that was shot runs ahead
                if -tol * 1.6 < ds < tol * 1.6 + ahead and abs(dz) < tol + ahead * .3: cand.append((np.hypot(ds, dz), id(k), k, i))
        used = set()
        for _, _, k, i in sorted(cand, key=lambda c: c[0]):
            if i in free and k.id not in used: used.add(k.id); free.remove(i); k.add(cam, t, *dets[i])
        for i in free:
            if dets[i][0] < 25: k = Track(s.n); s.n += 1; s.count += 1; k.add(cam, t, *dets[i]); s.tr.append(k)
        old = [k for k in s.tr if t - k.last > .035]; s.done += old; s.tr = [k for k in s.tr if t - k.last <= .035]
        return s.tr
