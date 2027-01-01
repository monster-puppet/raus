"""Decides for every bean, and fires the right valve at the right time."""
import copy
import json
import os
import threading

import numpy as np

from .geometry import Camera, LANES, S_JET, G
from .timing import Timing
from .tracker import Tracker

# What the calibration finds out about one machine. This is also what calibration.json holds.
DEFAULT = dict(
    g=G,                               # gravity as the cameras measure it
    a_s=[0.0, 1.0], a_z=[0.0, 1.0],    # camera A is lined up with camera B: shift and scale, along and across
    lanes=LANES.tolist(),              # where the four streams of beans really fall
    latency=[0.015] * 4,               # seconds from the command until air comes out, for each valve
    puff=0.012,                        # length of a puff, seconds
    bias=[0.0] * 4,                    # what a bean seems to do behind the jets without being hit
    hz=[36.0, 50.0],                   # shakes per second of tray 1 and tray 2
    power=[1.0, 1.0],                  # and how hard, 1 = all the magnets can do
    target_rate=30.0,                  # beans per second
    pressure=1.5,                      # bar
    colour=None,                       # the line between good and pale: dict(w=, limit=, good=)
    exposure_us=200, gains=None, focus=10.0,
    strict=0.0,                        # moves the colour line: more than 0 blows out more
    stop_after=10.0,                   # seconds without a bean until the batch counts as finished
)


class Stopped(Exception):
    """Somebody pressed stop. A machine raises this from whatever it was doing."""


def load(path):
    """The calibration of this machine. What the file does not say is taken from DEFAULT."""
    cal = copy.deepcopy(DEFAULT)
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            cal.update(json.load(f))
    return cal


def save(cal, path):
    """Writes the file whole or not at all, so that a power cut cannot leave half a calibration."""
    write_json(path, cal, indent=1)


_writing = threading.Lock()            # two wishes of the page may want to save at the same moment


def write_json(path, data, **how):
    """First a new file next to the old one, safely on the disk, then it takes the old one's place."""
    with _writing:
        with open(path + '.new', 'w', encoding='utf-8') as f:
            json.dump(data, f, **how)
            f.flush()
            os.fsync(f.fileno())
        os.replace(path + '.new', path)


class Sorter:
    """Takes what the cameras see, picture by picture.

    mode 'sort' blows out the pale beans. mode 'watch' only follows the beans: the calibration
    uses it, and may set `test` to do something else with every bean.
    """
    MARGIN = 0.004                     # the command must reach the Pico this long before it is needed
    DECIDE_BEFORE = 0.010              # seconds: when so little time is left, decide with what there is
    BOTH_VALVES_WITHIN = 5             # mm: a bean so close to the middle between two lanes gets both valves
    FEW_PICTURES = dict(first=2, enough=4, longer=0.003)      # with 56 pictures per second: decide with fewer looks,
    #                                    and blow a little longer because the moment is less exact
    COMPARE_FIRST = 150                # so many beans at the start are kept, to compare them with the bean profile

    def __init__(self, hardware, cal, mode='sort'):
        self.hardware, self.cal, self.mode = hardware, cal, mode
        self.cameras = {'A': Camera(1), 'B': Camera(-1)}
        self.tracker = Tracker(cal)
        self.stats = dict(good=0, rejected=0, too_late=0, hit=0, miss=0)
        self.timing = Timing(hardware)                     # how tight the timing is: only noted, never used to decide
        self.arrivals = []             # when the last beans reached the jets: shows how many come per second
        self.first_colours = []        # see COMPARE_FIRST
        self.shots = []                # (track, its shot) of every bean that was shot at and has left the picture
        self.few = getattr(hardware, 'rate', 120) < 100    # the cameras see every bean only a few times
        rules = self.FEW_PICTURES if self.few else dict(first=3, enough=5, longer=0.0)
        self.first, self.enough = rules['first'], rules['enough']
        self.puff = cal['puff'] + rules['longer']
        self.test = None               # calibration: test(track, fit) is called for every bean instead of sorting it
        self.on_done = None            # called with every bean that has left the picture
        self.on_reject = None          # called with every bean that was blown out
        self.collect = None            # a Collector, while data is collected: it is told everything and changes nothing
        self.lead = 0.0                # decide this much earlier (the calibration shoots early on purpose)
        self.started = hardware.now()
        self._feed = None              # how hard tray 1 shakes at the moment

    # ---- one picture
    def frame(self, cam, t, beans):
        """beans: what the Finder saw in the picture that camera `cam` took at time t."""
        g = self.cal['g']
        self.tracker.frame(cam, t, self._to_mm(cam, beans))
        now = self.hardware.now()
        self.timing.picture(now - t, bool(beans))
        if self.collect:
            self.collect.picture(cam, t, now, beans)
        for track in self.tracker.tracks:
            if track.decided or len(track.t) < self.first:
                continue
            fit = track.fit(g)
            if fit is None:
                continue
            arrival = fit.arrival(g)
            if arrival is None:
                continue
            time_left = arrival - max(self.cal['latency']) - self.puff / 2 - self.MARGIN - self.lead - now
            if self.mode == 'watch' and not self.test:
                continue
            seen_enough = 'A' in track.cam and 'B' in track.cam and len(track.t) >= self.enough
            if seen_enough or time_left < self.DECIDE_BEFORE:
                track.decided = True
                self.arrivals.append(arrival)
                self.timing.decision(time_left, seen_enough)
                self._decide(track, fit)
                if self.collect:
                    self.collect.decided(track, now, time_left, seen_enough, fit, arrival)

        for track in self.tracker.finished:
            if self.on_done:
                self.on_done(track)
            if track.shot:
                self._check(track)
            if self.collect:
                self.collect.left(track)
        self.tracker.finished = []

    def _to_mm(self, cam, beans):
        """From pixels to mm on the fall path. Camera A is brought in line with camera B."""
        if not beans:
            return []
        x = np.array([bean[0] for bean in beans])
        y = np.array([bean[1] for bean in beans])
        s, z = self.cameras[cam].to_path(x, y)
        if cam == 'A':
            s = self.cal['a_s'][0] + self.cal['a_s'][1] * s
            z = self.cal['a_z'][0] + self.cal['a_z'][1] * z
        return [(s[i], z[i], np.array(bean[2], float), bean[3]) for i, bean in enumerate(beans)]

    def _decide(self, track, fit):
        if self.test:
            self.test(track, fit)
        elif self._remember(track) and self.is_quaker(track):
            if self.fire(track, fit):                      # first the puff, then the picture
                self.stats['rejected'] += 1
                if self.on_reject:
                    self.on_reject(track)
        else:
            self.stats['good'] += 1

    def _remember(self, track):
        """The first beans are kept, to be compared with the bean profile."""
        if len(self.first_colours) < self.COMPARE_FIRST:
            self.first_colours.append(np.mean([track.colour(cam) for cam in 'AB' if cam in track.cam], 0))
        return True

    def is_quaker(self, track):
        colour = self.cal['colour']
        if colour is None:
            return False
        paleness = [np.dot(colour['w'], track.colour(cam)) - colour['limit'] + self.cal.get('strict', 0.0)
                    for cam in 'AB' if cam in track.cam]
        return max(paleness) > 0                           # pale on one side is enough

    # ---- the puff
    def valves_for(self, z):
        """The valve of the nearest lane. A bean between two lanes gets both valves."""
        distance = np.abs(np.array(self.cal['lanes']) - z)
        nearest = np.argsort(distance)
        both = distance[nearest[1]] - distance[nearest[0]] < self.BOTH_VALVES_WITHIN
        return [int(nearest[0])] + ([int(nearest[1])] if both else [])

    def fire(self, track, fit, extra=0.0, puff=None):
        """Blows at a bean. extra moves the puff in time and uses one valve only: that is for the calibration.
        False if it is too late for the puff."""
        g = self.cal['g']
        arrival = fit.arrival(g)
        if arrival is None:
            return False
        z = fit.at(arrival, g)[1]
        puff = puff or self.puff
        valves = self.valves_for(z)
        if not (extra == 0.0 and self.mode == 'sort'):
            valves = valves[:1]
        in_time = True
        for valve in valves:
            on = arrival - self.cal['latency'][valve] - puff / 2 + extra
            in_time = self.hardware.fire(valve, on, puff) and in_time
            track.shot = dict(v=valve, on=on, puff=puff, ta=arrival, extra=extra)
        track.shot['valves'] = valves                      # v is only the last one of them
        if in_time:
            track.fired = fit
        else:
            self.stats['too_late'] += 1
        return in_time

    # ---- did the puff hit?
    def deflection(self, track):
        """After the jet a hit bean comes towards camera B and seems to run ahead of its path.
        For every look of camera B behind the jets: (time, how far ahead, s)."""
        g = self.cal['g']
        fit = track.fit(g, S_JET - 9)
        if fit is None:
            return []
        return [(t, s - fit.at(t, g)[0], s) for t, s, cam in zip(track.t, track.s, track.cam)
                if cam == 'B' and s > S_JET + 6]

    def where(self, track, look):
        """What makes a bean seem to run ahead although nothing hit it: how far behind the jets the look was,
        how fast the bean is, and how far it flies beside the normal path."""
        g = self.cal['g']
        fit = track.fit(g, S_JET - 9)
        speed = np.sqrt(max(0.0, fit.v ** 2 - 2 * g * fit.s0)) / 1633.0 - 1
        behind = (look[2] - S_JET) / 20.0
        beside = 0.0
        before_jets = [i for i, s in enumerate(track.s) if s < S_JET - 9]
        a = [i for i in before_jets if track.cam[i] == 'A']
        b = [i for i in before_jets if track.cam[i] == 'B']
        if a and b:
            off_path = lambda i: track.s[i] - fit.at(track.t[i], g)[0]
            beside = np.mean([off_path(i) for i in b]) - np.mean([off_path(i) for i in a])
        return 1.0, behind, speed * 10, beside

    def push_seen(self, track, look):
        """How far the puff has moved the bean at this look, in mm."""
        return look[1] - float(np.dot(self.cal['bias'], self.where(track, look)))

    def _check(self, track):
        looks = self.deflection(track)
        track.shot['defl'] = looks
        self.shots.append((track, track.shot))
        if looks and self.mode == 'sort':
            track.shot['push'] = push = self.push_seen(track, looks[-1])
            self.stats['hit' if push > 1.2 else 'miss'] += 1

    def timing_report(self):
        """How tight the timing of this run was, see Timing.report. None if no bean was decided."""
        return self.timing.report(self.stats['too_late'])

    # ---- the stream of beans
    def rate(self, now, window=1.0):
        """Beans per second at the jets. Also forgets the beans of more than five seconds ago."""
        self.arrivals = [t for t in self.arrivals if t > now - 5] or self.arrivals[-1:]
        return self.beans_per_second(now, window)

    def beans_per_second(self, now, window):
        """The same number without forgetting anything: the control page may ask this at any moment."""
        return sum(t > now - window for t in list(self.arrivals)) / window

    def note_bean(self, t):
        """For jobs that only watch: a bean came past at time t, so the batch is not finished yet."""
        self.arrivals.append(t)

    def finished(self, now):
        """No bean for some seconds: the batch is done."""
        last_bean = self.arrivals[-1] if self.arrivals else 0.0
        return now - max(last_bean, self.started) > self.cal.get('stop_after', 10.0)

    def flow(self, now):
        """Tray 1 follows the number of beans that the cameras count. Returns that number, per second."""
        rate = self.rate(now)
        error = self.cal['target_rate'] - rate
        feed = self.cal['power'][0] if self._feed is None else self._feed
        self._feed = np.clip(feed + error * 0.0012, 0.08, 1.0)
        self.hardware.trays(self.cal['hz'][0], float(np.clip(self._feed + error * 0.004, 0.05, 1.0)),
                            self.cal['hz'][1], self.cal['power'][1])
        return rate
