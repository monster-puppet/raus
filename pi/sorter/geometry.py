"""Where a bean is, from a camera picture. All lengths in mm, times in seconds.
s = height below the look line (down is positive), z = across (back negative)."""
import numpy as np
N = np.array([.87, .49]) / np.hypot(.87, .49); T = np.array([-N[1], N[0]])
CST = np.array([122., -215.]); TILT = np.radians(24.); SEAT = (118., -7.); LENS = 7.4
JET = np.array([155., -298.]); LANES = np.array([-30., -10., 10., 30.])
W, H, FX = 1536, 864, 1536 / 2 / np.tan(np.radians(33.))
G = 9810.                             # gravity, mm/s2

class Camera:
    """side +1 = A (right, looks up), -1 = B (left, looks down). Small errors are found by calibration."""
    def __init__(s, side, tilt=0., roll=0., du=0., dv=0., scale=1.):
        s.side = side; n, t = N * side, T * side; a = TILT + tilt
        s.ax = -n * np.cos(a) + t * np.sin(a); s.up = n * np.sin(a) + t * np.cos(a)
        s.pos = CST + n * SEAT[0] + t * SEAT[1] + s.ax * LENS; s.roll, s.du, s.dv, s.scale = roll, du, dv, scale
    def project(s, x, y, z):          # world to pixel (long side of the picture runs along the fall)
        d = np.stack([np.asarray(x) - s.pos[0], np.asarray(y) - s.pos[1]], -1); dep = d @ s.ax; u = d @ s.up / dep; v = np.asarray(z) / dep
        c, k = np.cos(s.roll), np.sin(s.roll); f = FX * s.scale
        return W / 2 + s.du + f * (c * u - k * v), H / 2 + s.dv + f * (k * u + c * v), dep
    def to_path(s, px, py):           # pixel to (s, z): which point of the normal fall path is seen there
        f = FX * s.scale; a, b = (np.asarray(px) - W / 2 - s.du) / f, (np.asarray(py) - H / 2 - s.dv) / f; c, k = np.cos(s.roll), np.sin(s.roll)
        u, v = c * a + k * b, -k * a + c * b; d = PATH - s.pos; dep = d @ s.ax; pu = d @ s.up / dep; o = np.argsort(pu)
        return np.interp(u, pu[o], -PATH[o, 1] + CST[1]), v * np.interp(u, pu[o], dep[o])
# normal fall path after the slide, from the simulation: start point and speed (mm, mm/s)
START, SPEED = np.array([93., -172.]), np.array([780., -1350.]); _t = np.linspace(-.004, .1, 300)[:, None]
PATH = START + SPEED * _t + np.array([0., -4905.]) * _t ** 2
S_JET = float(CST[1] - JET[1])        # the jets are 83 mm below the look line
