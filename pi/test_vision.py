"""artificial pictures: does the finder see every bean, in the right place and colour?"""
import numpy as np, cv2, time
from sorter.vision import Finder
r = np.random.default_rng(3); W, H = 1536, 864
def base(): b = np.full((H, W, 3), 9, np.float32); b[:, 20:75] = 235; b[:, 1400:1470] = 225; return b
def noise(b): return np.clip(b + r.normal(0, 3.5, b.shape), 0, 255).astype(np.uint8)
half = lambda f: cv2.resize(f, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
F = Finder(); F.learn([half(noise(base())) for _ in range(9)]); bad = n = 0; err = []; dL = []; ms = []; extra = 0
for k in range(150):
    b = base(); P = []
    for i in range(r.integers(1, 6)):
        x, y = r.uniform(140, 1330), r.uniform(70, H - 70)
        if any(abs(x - p[0]) < 130 and abs(y - p[1]) < 130 for p in P): continue
        q = r.random() < .3; c = np.array((196, 150, 92) if q else (96, 62, 40), np.float32) * r.uniform(.88, 1.12); ax = (r.uniform(38, 58), r.uniform(28, 42)); a = r.uniform(0, 180); m = np.zeros((H, W), np.uint8); cv2.ellipse(m, (int(x), int(y)), (int(ax[0]), int(ax[1])), a, 0, 360, 1, -1)
        yy, xx = np.nonzero(m); sh = .75 + .35 * (1 - ((xx - x) ** 2 + (yy - y) ** 2) / ax[0] ** 2).clip(0, 1); b[yy, xx] = c * sh[:, None]; cv2.line(b, (int(x - 25), int(y)), (int(x + 25), int(y)), (c * .5).tolist(), 5); P.append((int(x), int(y), q))
    b = cv2.GaussianBlur(b, (5, 5), 1.2); b = half(noise(b)); t = time.perf_counter(); D = F(b); ms.append(time.perf_counter() - t); used = set()
    for x, y, q in P:
        n += 1; d = [(np.hypot(u - x, v - y), i) for i, (u, v, l, a) in enumerate(D)]
        if not d or min(d)[0] > 12: bad += 1; continue
        e, i = min(d); used.add(i); err.append(e); dL.append((q, D[i][2][0]))
    extra += len(D) - len(used)
g = [l for q, l in dL if not q]; k = [l for q, l in dL if q]; print(f'{n} beans, missed {bad}, false {extra}, place error {np.median(err):.1f} px, brightness good {np.mean(g):.0f}+-{np.std(g):.0f}, quaker {np.mean(k):.0f}+-{np.std(k):.0f}, {1000 * np.median(ms):.1f} ms per picture')
