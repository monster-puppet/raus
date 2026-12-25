"""Self-calibration. Every step measures, stores the result and says in plain words what it found."""
import numpy as np
from .core import Sorter
from .geometry import S_JET, G

class Problem(Exception): pass

def run(src, sorter, seconds, tick=None):
    t0 = src.now(); nxt = t0
    for cam, t, d in src.frames(seconds):
        sorter.frame(cam, t, d)
        if tick and src.now() >= nxt: tick(src.now()); nxt += .1

def air(src, cal, say):
    p = src.pump_to(cal['pressure'], 20.)
    if p < cal['pressure'] - .2: raise Problem(f'Only {p:.1f} bar after 20 s. Look for a leak, or check the compressor.')
    loss = src.leak(3.); say(f'Air: {p:.1f} bar, loses {loss:.2f} bar in 3 s' + (' (too much: check the hoses)' if loss > .4 else ', good'))
    for v in range(4):
        tr = src.dip(v, 20000)                       # pressure every 0.5 ms, valve is told to open at 5 ms
        if tr is None: continue
        tr = np.array(tr, float); base = tr[:9].mean(); noise = max(tr[:9].std(), 1e-6); low = tr[10:80].min(); drop = base - low
        if drop < 6 * noise: raise Problem(f'Valve {v + 1} does not open (no pressure drop). Check its wire and hose.')
        i = 10 + int(np.argmax(tr[10:] < base - .25 * drop)); cal['latency'][v] = float(np.clip((i * .5 - 5) / 1000, .002, .04))
    say('Valves: all four open. First guess of the delay: ' + ', '.join(f'{1000 * x:.0f}' for x in cal['latency']) + ' ms')

def trays(src, cal, say):
    """look for the speed where each tray moves the most beans with the same small pulse"""
    s = Sorter(src, cal, 'watch'); cnt = lambda: s.tk.count
    src.trays(50, .30, 50, .6); run(src, s, 4.)
    if s.tk.count < 5:
        src.trays(50, .7, 50, .8); run(src, s, 5.)
        if s.tk.count < 5: raise Problem('No beans arrive. Is the hopper filled and the gate open?')
    out = []
    for k in (1, 0):                                 # tray 2 first: it must always be the faster one
        res = []
        for hz in range(42, 71, 3):
            hzs = [50. if k else 50., cal['hz'][1]]; hzs[k] = hz; pw = [.30, .45] if k else [.22, .7]
            src.trays(hzs[0], pw[0], hzs[1], pw[1]); run(src, s, .8); a = cnt(); run(src, s, 2.); res.append((hz, (cnt() - a) / 2.))
        h, r = np.array(res).T; w = np.clip(r - r.max() * .5, 0, None); peak = float((h * w).sum() / w.sum()) if w.sum() > 0 else 50.
        cal['hz'][k] = round(peak - 2., 1); out.append(f'tray {k + 1} shakes best at {peak:.0f} per second')
    say('Trays: ' + ', '.join(out)); cal['power'] = [.3, .6]

def view(src, cal, say, seconds=14.):
    """free fall is a perfect ruler: beans must speed up by gravity. This lines up both cameras and finds the lanes."""
    for step in range(3):
        s = Sorter(src, cal, 'watch'); done = []; s.on_done = done.append; run(src, s, seconds if step else 6., s.flow)
        D = [k for k in done if k.cam.count('B') >= 4]
        if len(D) < 25: raise Problem('Too few beans seen by both cameras. Clean the lenses and check the light.')
        G = [];
        for k in D:
            m = np.array(k.cam) == 'B'; t = np.array(k.t)[m]; a = np.array(k.s)[m]; q = a < S_JET + 25
            if q.sum() >= 4: c, e = np.polyfit(t[q] - t[q].mean(), a[q], 2, cov='unscaled'); G.append((2 * c[0], 1 / (4 * e[0, 0])))
        g, w = np.array(G).T; med = np.median(g); ok = np.abs(g - med) < 4 * np.median(np.abs(g - med)) + 1; cal['g'] = float((g[ok] * w[ok]).sum() / w[ok].sum())
        X, Y, ZX, ZY = [], [], [], []
        for k in D:
            m = np.array(k.cam) == 'B'; b = type(k)(0); [b.add('B', k.t[i], k.s[i], k.z[i], None, 0) for i in np.flatnonzero(m) if k.s[i] < S_JET - 5]; f = b.fit(cal['g'])
            if f is None or len(b.t) < 3: continue
            for i in np.flatnonzero(~m):
                if abs(k.t[i] - f[0]) < .045: p = b.at(f, k.t[i], cal['g']); X.append(k.s[i]); Y.append(p[0]); ZX.append(k.z[i]); ZY.append(p[1])
        if len(X) > 40:
            for key, x, y in (('a_s', X, Y), ('a_z', ZX, ZY)):
                x, y = np.array(x), np.array(y); m = np.ones(len(x), bool)
                for _ in range(4): c = np.polyfit(x[m], y[m], 1); r = y - np.polyval(c, x); m = np.abs(r) < 3 * np.median(np.abs(r[m])) + .1
                o = cal[key]; cal[key] = [float(c[1] + c[0] * o[0]), float(c[0] * o[1])]
    z = np.array([np.median(k.z) for k in D]); c = np.array(cal['lanes'])
    for _ in range(20): l = np.argmin(np.abs(z[:, None] - c), 1); c = np.array([np.median(z[l == i]) if (l == i).sum() > 3 else c[i] for i in range(4)])
    cal['lanes'] = c.tolist(); say(f'Cameras: lined up to {np.median(np.abs(r)):.1f} mm, lanes at ' + ', '.join(f'{x:.0f}' for x in c) + ' mm')

def timing(src, cal, say, need=70):
    """shoot at single beans, a bit too early and a bit too late on purpose, and watch what happens"""
    s = Sorter(src, cal, 'watch'); n = [0] * 4; off = np.linspace(-.012, .012, 9); free = []; s.lead = .012
    s.on_done = lambda k: free.append(k) if not k.shot else None
    def test(so, k, f):
        near = [q for q in so.tk.tr if q is not k and abs(q.last - k.last) < .02 and abs(q.s[-1] - k.s[-1]) < 45]
        v = so.valves_for(f[3], f)[0]
        if near or n[v] >= need: return
        n[v] += so.fire(k, f, extra=float(off[so.stat['tried'] % 9]) + 1e-9, puff=.012); so.stat['tried'] += 4
    s.test = test; s.stat['tried'] = 0
    for _ in range(12):
        run(src, s, 5., s.flow)
        if min(n) >= need: break
    g = cal['g']; L0 = np.array(cal['latency']); best = []
    obs = [[(k, h) for k, h in s.shots if h['v'] == v and h.get('defl')] for v in range(4)]
    tt = np.arange(-.03, .05, .0005); cal['bias'] = [0.] * 4; fr = [(q[1], *s.where(k, q)) for k in free for q in s.deflection(k)]
    if len(fr) > 60:                                 # what beans do that were NOT hit: the zero line
        fr = np.array(fr); m = np.ones(len(fr), bool)
        for _ in range(4): b = np.linalg.lstsq(fr[m, 1:], fr[m, 0], rcond=None)[0]; e = fr[:, 0] - fr[:, 1:] @ b; m = np.abs(e) < 3.5 * np.median(np.abs(e[m])) + .05
        cal['bias'] = [float(x) for x in b]
    def model(k, h, lat, r=8.):
        f = k.fit(g, S_JET - 9); t = h['ta'] + tt; a = k.at(f, t, g)[0]; on = h['on'] + lat; act = ((t > on) & (t < on + h['puff'] + .003) & (np.abs(a - S_JET) < r)).astype(float)
        x = np.cumsum(np.cumsum(act)) * .0005 ** 2 * 1e6; return [np.interp(q[0], t, x) for q in h['defl']]
    for v in range(4):
        if len(obs[v]) < 12: raise Problem(f'Nozzle {v + 1}: too few test shots seen ({len(obs[v])}).')
        y = np.concatenate([[s.push_seen(k, q) for q in h['defl']] for k, h in obs[v]]); E = []
        for lat in np.arange(.0, .0365, .001):
            m = np.concatenate([model(k, h, lat) for k, h in obs[v]]); a = max(0., (m @ y) / (m @ m + 1e-9)); E.append((np.sum(np.minimum((y - a * m) ** 2, 49.)), lat, a))
        e, lat, a = min(E); e0 = np.sum(np.minimum(y ** 2, 49.)); best.append((lat, a, 1 - e / e0))
        if a * 1000 < 20 or 1 - e / e0 < .2: raise Problem(f'Nozzle {v + 1} does not move the beans enough. More pressure, or move the nozzle bar closer.')
    fit = np.array([b[0] for b in best]); step = float(np.median(fit - L0))    # pressure and camera must agree on the differences between the valves
    lat = .4 * np.where(np.abs(fit - L0 - step) < .003, fit, L0 + step) + .6 * (L0 + step); cal['latency'] = [float(np.clip(x, .001, .04)) for x in lat]
    say('Puffs: real delay ' + ', '.join(f'{1000 * x:.0f}' for x in lat) + ' ms, push ' + ', '.join(f'{b[1] * 1000:.0f}' for b in best) + ' m/s2')

def colour(src, cal, say, ask):
    """one cup of good beans, one cup of quakers. The machine finds the line between them."""
    C = []
    for name in ('GOOD beans', 'QUAKERS'):
        ask(f'Put about 50 {name} in the empty hopper'); s = Sorter(src, cal, 'watch'); done = []; s.on_done = done.append; run(src, s, 6., s.flow)
        for _ in range(8):
            if len(done) >= 40: break
            run(src, s, 3., s.flow)
        L = [np.median([l for l, q in zip(k.lab, k.cam) if q == c], 0) for k in done for c in 'AB' if k.cam.count(c) >= 2]
        if len(L) < 40: raise Problem(f'Only {len(L)} looks at the {name}. Run this step again with more beans.')
        C.append(np.array(L))
    a, b = C; sw = np.cov(a.T) + np.cov(b.T) + np.eye(3) * .5; w = np.linalg.solve(sw, b.mean(0) - a.mean(0)); w /= np.linalg.norm(w); pa, pb = a @ w, b @ w
    ma, mb, sa, sb = np.median(pa), np.median(pb), pa.std(), pb.std(); lim = ma + (mb - ma) * (sa * 1.3) / (sa * 1.3 + sb); cal['colour'] = dict(w=w.tolist(), limit=float(lim), good=np.median(a, 0).tolist()); gap = (mb - ma) / (sa + sb)
    say(f'Colour: line found. {np.mean(pa < lim) * 100:.0f} % of the good looks and {np.mean(pb > lim) * 100:.0f} % of the quaker looks are on the right side' + ('' if gap > 2 else '. The two are close together: check the light'))

def everything(src, cal, say, ask, with_colour=True):
    ask('Fill the hopper with about 300 g of normal beans, and put a box under both chutes')
    for f in (air, trays, view, timing): f(src, cal, say)
    cal['machine'] = cal['pressure']                       # the puffs are timed for this air pressure
    if with_colour: ask('Empty the hopper and let the trays run empty'); colour(src, cal, say, ask)
    return cal
