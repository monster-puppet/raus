"""Where a bean is, worked out from a camera picture.

All lengths are in mm and all times in seconds. The machine is seen from the side: x runs to
the right and y runs up. A falling bean is described by two numbers:

    s   how far it is below the look line (down is positive)
    z   where it is across the machine (the back is negative)
"""
import numpy as np

G = 9810.0                                               # gravity, mm/s2

# The camera picture in full sensor pixels. Its long side runs along the fall.
WIDTH, HEIGHT = 1536, 864
FOCAL = WIDTH / 2 / np.tan(np.radians(33.0))             # focal length in pixels

# The two cameras face each other. ACROSS points from the middle between them to camera A,
# ALONG stands at a right angle to it.
ACROSS = np.array([0.87, 0.49]) / np.hypot(0.87, 0.49)
ALONG = np.array([-ACROSS[1], ACROSS[0]])
CENTRE = np.array([122.0, -215.0])                       # the middle between the cameras. Its height is the look line: s = 0
TILT = np.radians(24.0)                                  # how far a camera is turned away from looking straight across
SEAT = (118.0, -7.0)                                     # where a camera is mounted, from CENTRE: across and along
LENS = 7.4                                               # from the mount to the lens, in viewing direction

JET = np.array([155.0, -298.0])                          # where the air jets blow
LANES = np.array([-30.0, -10.0, 10.0, 30.0])             # z of the four lanes, one valve for each
S_JET = float(CENTRE[1] - JET[1])                        # the jets are 83 mm below the look line

# The normal path of a bean after the slide, from the simulation: start point (mm) and speed (mm/s).
START, SPEED = np.array([93.0, -172.0]), np.array([780.0, -1350.0])
_t = np.linspace(-0.004, 0.1, 300)[:, None]
PATH = START + SPEED * _t + np.array([0.0, -4905.0]) * _t ** 2


class Camera:
    """One of the two cameras. side +1 = A (right, looks up), -1 = B (left, looks down).

    A real camera never sits exactly where the drawing puts it. These small errors (tilt,
    roll, a shifted or scaled picture) are found by the calibration; the pretend machine
    uses them to be imperfect on purpose.
    """

    def __init__(self, side, tilt=0.0, roll=0.0, du=0.0, dv=0.0, scale=1.0):
        self.side = side
        across, along = ACROSS * side, ALONG * side
        angle = TILT + tilt
        self.axis = -across * np.cos(angle) + along * np.sin(angle)      # viewing direction
        self.up = across * np.sin(angle) + along * np.cos(angle)         # the long side of the picture
        self.position = CENTRE + across * SEAT[0] + along * SEAT[1] + self.axis * LENS
        self.roll, self.du, self.dv, self.scale = roll, du, dv, scale

        # Which point of the normal fall path is seen where in the picture. It never
        # changes, so it is worked out once and not for every picture.
        offset = PATH - self.position
        depth = offset @ self.axis
        seen_at = offset @ self.up / depth
        order = np.argsort(seen_at)
        self._path_seen_at = seen_at[order]
        self._path_s = -PATH[order, 1] + CENTRE[1]
        self._path_depth = depth[order]

    def project(self, x, y, z):
        """From a place in the machine to a pixel: (pixel x, pixel y, distance from the camera)."""
        offset = np.stack([np.asarray(x) - self.position[0], np.asarray(y) - self.position[1]], -1)
        depth = offset @ self.axis
        u = offset @ self.up / depth
        v = np.asarray(z) / depth
        cos, sin = np.cos(self.roll), np.sin(self.roll)
        focal = FOCAL * self.scale
        return (WIDTH / 2 + self.du + focal * (cos * u - sin * v),
                HEIGHT / 2 + self.dv + focal * (sin * u + cos * v),
                depth)

    def to_path(self, pixel_x, pixel_y):
        """From a pixel to (s, z): the point of the normal fall path that is seen there."""
        focal = FOCAL * self.scale
        a = (np.asarray(pixel_x) - WIDTH / 2 - self.du) / focal
        b = (np.asarray(pixel_y) - HEIGHT / 2 - self.dv) / focal
        cos, sin = np.cos(self.roll), np.sin(self.roll)
        u, v = cos * a + sin * b, -sin * a + cos * b
        return (np.interp(u, self._path_seen_at, self._path_s),
                v * np.interp(u, self._path_seen_at, self._path_depth))
