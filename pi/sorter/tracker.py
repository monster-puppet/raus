"""Follows every bean from picture to picture and predicts when it reaches the air jets."""
from typing import NamedTuple

import numpy as np

from .geometry import S_JET


class Fit(NamedTuple):
    """The flight of one bean, with known gravity g:

        s = s0 + v (t - t0) + g/2 (t - t0)^2        z = z0 + vz (t - t0)
    """
    t0: float
    s0: float
    v: float
    z0: float
    vz: float

    def at(self, t, g):
        """Where the bean is at time t: (s, z)."""
        d = t - self.t0
        return self.s0 + self.v * d + g / 2 * d * d, self.z0 + self.vz * d

    def arrival(self, g, s=S_JET):
        """When the bean is s below the look line (normally: at the jets). None if it never gets there."""
        c = self.s0 - s
        disc = self.v ** 2 - 2 * g * c
        return None if disc < 0 else self.t0 + (-self.v + np.sqrt(disc)) / g


class Track:
    """Everything the cameras have seen of one bean.

    Every look adds one entry to each of the lists t, s, z, cam, lab and area: the time, the
    place (in mm), the camera ('A' or 'B'), the colour and the size.
    """
    __slots__ = ('id', 't', 's', 'z', 'cam', 'lab', 'area', 'last_seen', 'decided', 'fired', 'shot',
                 '_fit', '_fit_for')

    def __init__(self, id):
        self.id = id
        self.t, self.s, self.z, self.cam, self.lab, self.area = [], [], [], [], [], []
        self.last_seen = 0.0
        self.decided = False           # good or quaker: the sorter has made up its mind
        self.fired = None              # the flight that a puff was aimed at
        self.shot = None               # that puff: valve, times, and later what it did to the bean
        self._fit = self._fit_for = None

    def add(self, cam, t, s, z, lab, area):
        self.t.append(t)
        self.s.append(s)
        self.z.append(z)
        self.cam.append(cam)
        self.lab.append(lab)
        self.area.append(area)
        self.last_seen = t

    def fit(self, g, upto=None):
        """The flight through all looks, or only through those above s = upto. None if they do not say enough yet.

        The same question is asked several times between two looks, so the last answer is kept.
        """
        if upto is not None:
            return self._solve(g, upto)
        asked = (len(self.t), g)
        if self._fit_for != asked:
            self._fit, self._fit_for = self._solve(g, None), asked
        return self._fit

    def _solve(self, g, upto):
        t, s, z = np.array(self.t), np.array(self.s), np.array(self.z)
        if upto is not None:
            above = s < upto
            t, s, z = t[above], s[above], z[above]
        if len(t) < 2:
            return None
        t0 = t.mean()
        d = t - t0
        y = s - g / 2 * d * d                      # without gravity the bean moves in a straight line
        if np.ptp(d) < 0.004:
            return None
        y0, z0, dd = y.mean(), z.mean(), d @ d
        v = (d @ (y - y0)) / dd
        vz = (d @ (z - z0)) / dd
        if len(t) < 4:
            vz *= 0.6                              # too few looks to trust the sideways speed
        return Fit(t0, y0, v, z0, vz)

    def colour(self, cam):
        """The colour of this bean as one camera saw it: the middle of all its looks."""
        return np.median([lab for lab, c in zip(self.lab, self.cam) if c == cam], 0)

    def newest_looks(self):
        """The last look of each camera at this bean: (camera, time, colour)."""
        looks = []
        for cam in 'AB':
            if cam in self.cam:
                i = len(self.cam) - 1 - self.cam[::-1].index(cam)
                looks.append((cam, self.t[i], self.lab[i]))
        return looks


class Tracker:
    """Decides which bean every new sighting belongs to."""
    NORMAL_SPEED = 1650.0              # at the look line, mm/s
    FIRST_SEEN_ABOVE = 25.0            # mm: a new bean comes into the picture at the top
    LOST_AFTER = 0.035                 # seconds without a look: the bean has left the picture

    def __init__(self, cal):
        self.cal = cal
        self.tracks = []               # the beans that are in the picture now
        self.finished = []             # the beans that have left it, until somebody takes them
        self.count = 0                 # how many beans there were so far

    def frame(self, cam, t, sightings):
        """One picture. sightings: a list of (s, z, colour, size), already in mm. A and B may arrive in any order."""
        g = self.cal['g']
        free = list(range(len(sightings)))
        candidates = []
        for track in self.tracks:
            fit = track.fit(g) or self._guess(track, g)
            expected_s, expected_z = fit.at(t, g)
            tolerance = 5.0 if len(track.t) > 2 else 9.0
            # a bean that was shot runs ahead
            ahead = 16.0 if track.shot and expected_s > S_JET - 4 else 0.0
            for i in free:
                ds, dz = sightings[i][0] - expected_s, sightings[i][1] - expected_z
                if -tolerance * 1.6 < ds < tolerance * 1.6 + ahead and abs(dz) < tolerance + ahead * 0.3:
                    candidates.append((np.hypot(ds, dz), track, i))

        taken = set()
        for _, track, i in sorted(candidates, key=lambda candidate: candidate[0]):       # the nearest pairs first
            if i in free and track.id not in taken:
                taken.add(track.id)
                free.remove(i)
                track.add(cam, t, *sightings[i])

        for i in free:
            if sightings[i][0] < self.FIRST_SEEN_ABOVE:
                track = Track(self.count)
                self.count += 1
                track.add(cam, t, *sightings[i])
                self.tracks.append(track)

        self.finished += [track for track in self.tracks if t - track.last_seen > self.LOST_AFTER]
        self.tracks = [track for track in self.tracks if t - track.last_seen <= self.LOST_AFTER]
        return self.tracks

    def _guess(self, track, g):
        """One or two looks are not enough for a flight: take the normal speed."""
        speed = np.sqrt(max(4e5, self.NORMAL_SPEED ** 2 + 2 * g * track.s[-1]))
        return Fit(track.t[-1], track.s[-1], speed, track.z[-1], 0.0)
