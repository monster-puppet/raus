"""Find the beans in one camera picture: beans are lit in front of a black background."""
import numpy as np, cv2
SCALE = 2                                  # the camera chip delivers half size pictures (768 x 432); positions are given in full pixels
cv2.setNumThreads(1)
class Finder:
    def __init__(s): s.bg = s.keep = None; s.k = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    def learn(s, frames):                  # empty machine: LED strips and reflections are masked out
        b = np.median(np.stack(frames), 0).astype(np.uint8); s.bg = cv2.add(b, 14); s.keep = np.where(cv2.dilate((b.max(2) > 90).astype(np.uint8), np.ones((9, 9))) == 0, 255, 0).astype(np.uint8)
    def __call__(s, f):
        d = cv2.subtract(f, s.bg); r, g, b = cv2.split(d); m = cv2.max(cv2.max(r, g), b); m = cv2.bitwise_and(cv2.threshold(m, 0, 255, cv2.THRESH_BINARY)[1], s.keep); m = cv2.erode(m, s.k); out = []
        n, lab, st, ce = cv2.connectedComponentsWithStats(m, connectivity=8, ltype=cv2.CV_16U)
        for i in range(1, n):
            x, y, w, h, a = st[i]
            if a < 100 or a > 6000: continue
            sub = (lab[y:y + h, x:x + w] == i).astype(np.uint8); core = cv2.erode(sub, s.k, iterations=2); core = core if cv2.countNonZero(core) > 30 else sub
            p = f[y:y + h, x:x + w][core > 0]; c = cv2.cvtColor(np.median(p, 0).astype(np.uint8)[None, None], cv2.COLOR_RGB2LAB)[0, 0].astype(float); parts = [(ce[i], a)]
            if max(w, h) > 1.6 * min(w, h) or a < .62 * w * h:                          # perhaps two beans that touch: split them
                dt = cv2.distanceTransform(sub, cv2.DIST_L2, 3); k2, _, s2, c2 = cv2.connectedComponentsWithStats((dt > .7 * dt.max()).astype(np.uint8))
                if k2 == 3 and min(s2[1:, 4]) > 6: parts = [(c2[j] + (x, y), a / 2) for j in (1, 2)]
            for q, z in parts: out.append((float(q[0] * SCALE + .5), float(q[1] * SCALE + .5), [c[0] / 2.55, c[1] - 128, c[2] - 128], float(z)))
        return out
