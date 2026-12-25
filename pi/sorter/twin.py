"""A virtual machine with hidden errors, to test the calibration without hardware."""
import numpy as np, heapq
from .geometry import Camera, LANES, JET, N, W, H

class Twin:
    def __init__(s, seed=0, **k):
        s.r = r = np.random.default_rng(seed); s.t = 0.
        s.lat = r.uniform(.006, .022, 4); s.off_lat = s.lat * r.uniform(.6, 1.2, 4); s.jit = .0006; s.push = r.uniform(130, 260, 4)   # m/s2
        e = lambda a: r.uniform(-a, a); mk = lambda side: Camera(side, np.radians(e(1.)), np.radians(e(1.)), e(12), e(12), 1 + e(.02)); s.cams = {'A': mk(1), 'B': mk(-1)}
        s.res = [r.uniform(48, 64), r.uniform(50, 66)]; s.gain = r.uniform(.8, 1.25); s.noise = .9; s.miss = .01; s.delay = .012
        s.quaker = .1; s.kind = None; s.tr = (50, 0, 50, 0); s.beans = []; s.nb = 0.; s.fires = []; s.out = []; s.n = 0; s.dead = set(k.get('dead', ())); s.p = 0.; s.leaky = k.get('leak', 0.); s.empty = False
        s.fr = {'A': 0.001, 'B': .0052}; s.per = {'A': 1 / 120.1, 'B': 1 / 119.9}; s.clump = k.get('clump', .04); s.left = k.get('beans', 1e9)
        s.col = {0: (np.array([38., 11., 17.]), np.array([4., 2., 3.])), 1: (np.array([57., 10., 30.]), np.array([5., 2.5, 4.]))}
    def now(s): return s.t
    # ---- things the Pico does
    def trays(s, h1, p1, h2, p2): s.tr = (h1, p1, h2, p2)
    def fire(s, v, on, ln):
        if on < s.t + .0015: return False
        if v not in s.dead: s.fires.append((v, on + s.lat[v] + s.r.normal(0, s.jit), on + ln + s.off_lat[v] + s.r.normal(0, s.jit)))
        return True
    def pump_to(s, bar, wait): s.p = min(bar, 2.05 - s.leaky * 3); return s.p
    def leak(s, sec): return .03 + s.leaky
    def dip(s, v, us):
        t = np.arange(120) * .5; o = 5 + s.lat[v] * 1000; d = np.zeros(120)
        if v not in s.dead: d = 900 * np.clip((t - o) / 12, 0, 1) * np.exp(-np.clip(t - o - 20, 0, None) / 15)
        return 20000 - d + s.r.normal(0, 25, 120)
    # ---- the world
    def rate_now(s):
        a = lambda hz, p, f: p / np.hypot(1, (hz - f) / 4.); q = s.gain * 95 * a(s.tr[0], s.tr[1], s.res[0]); two = 260 * a(s.tr[2], s.tr[3], s.res[1])
        fade = min(1., s.left / 150 + .15) if s.left > 0 else 0.; q *= fade; return 0. if s.empty else min(q, two) * (two > 4)
    def spawn(s, dt):
        s.nb += s.rate_now() * dt * s.r.uniform(.6, 1.4)
        while s.nb > 1:
            s.nb -= 1; s.left -= 1
            if s.left < 0: s.nb = 0; break
            lane = s.r.integers(4); m = 2 if s.r.random() < s.clump else 1; t = s.t + s.r.uniform(0, dt)
            for i in range(m):
                q = int(s.r.random() < s.quaker) if s.kind is None else s.kind; mu, sd = s.col[q]; sc = s.r.normal(1, .045)
                s.beans.append(dict(id=s.n, q=q, t=t + i * s.r.uniform(.006, .014), p=np.array([93 + s.r.normal(0, 1.5), -172 + s.r.normal(0, 1.), LANES[lane] + 1.2 + s.r.normal(0, 2.4)]), v=np.array([780 * sc + s.r.normal(0, 25), -1350 * sc + s.r.normal(0, 30), s.r.normal(0, 25)]), lab=mu + s.r.normal(0, 1, 3) * sd, hit=False, r=s.r.uniform(4, 6))); s.n += 1
    def step(s, dt):
        J = np.array([-.87, -.5]) / np.hypot(.87, .5)
        for b in s.beans:
            if s.t < b['t']: continue
            a = np.array([0, -9810., 0.])
            for v, on, off in s.fires:
                if on <= s.t < off and abs(b['p'][2] - LANES[v]) < 11 and abs((b['p'][:2] - JET) @ np.array([-J[1], J[0]])) < 9 and abs((b['p'][:2] - JET) @ J) < 30:
                    a[:2] += J * s.push[v] * 1000 * (s.p / 2.); b['hit'] = True; break
            b['v'] += a * dt; b['p'] += b['v'] * dt
        keep = []
        for b in s.beans:
            if s.t >= b['t'] and b['p'][1] < -372: s.out.append((s.t, b['q'], bool(b['p'][0] < 166), b['hit'], b['id'])); continue
            keep.append(b)
        s.beans = keep; s.fires = [f for f in s.fires if f[2] > s.t - .01]; s.t += dt
    def shot(s, cam):
        c = s.cams[cam]; D = []
        for b in s.beans:
            if s.t < b['t'] or s.r.random() < s.miss: continue
            u, v, d = c.project(*b['p']); vy = 1
            if 12 < u < W - 12 and 12 < v < H - 12: D.append((float(u) + s.r.normal(0, s.noise * 1.4), float(v) + s.r.normal(0, s.noise), (b['lab'] + s.r.normal(0, 1.6, 3)).tolist(), 60. * 100 / float(d)))
        return D
    def frames(s, seconds):
        end = s.t + seconds; ev = []; dt = .00025; k = 0
        while s.t < end:
            if k % 40 == 0: s.spawn(.01)
            k += 1; s.step(dt)
            for c in 'AB':
                if s.t >= s.fr[c]: heapq.heappush(ev, (s.t + s.delay, c, s.t, s.shot(c))); s.fr[c] += s.per[c]
            while ev and ev[0][0] <= s.t: _, c, t, d = heapq.heappop(ev); yield c, t, d
