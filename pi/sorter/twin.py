"""A virtual machine with hidden errors, to test the calibration without hardware.

It answers the same calls as the real machine in machine.py. Every twin is different, but the
same seed always gives the same twin, bean for bean: the tests rely on that. So the order in
which random numbers are drawn must not change.
"""
import heapq

import numpy as np

from .geometry import Camera, LANES, JET, WIDTH, HEIGHT

JET_DIRECTION = np.array([-0.87, -0.5]) / np.hypot(0.87, 0.5)        # the air blows this way
ACROSS_JET = np.array([-JET_DIRECTION[1], JET_DIRECTION[0]])
STEP = 0.00025                         # seconds between two moments of the simulation


class Twin:
    def __init__(self, seed=0, dead=(), leak=0.0, clump=0.04, beans=1e9, rate=120):
        """dead: valves that do not open. leak: bar lost through a bad hose. clump: how often two beans
        come together. beans: how many are in the hopper. rate: pictures per second of each camera."""
        self.rng = rng = np.random.default_rng(seed)
        self.clock = 0.0

        # the valves: how long they really take to open and to close, and how hard they push (m/s2)
        self.opens_after = rng.uniform(0.006, 0.022, 4)
        self.closes_after = self.opens_after * rng.uniform(0.6, 1.2, 4)
        self.jitter = 0.0006
        self.push = rng.uniform(130, 260, 4)
        self.dead = set(dead)

        # the cameras: a little tilted, turned, shifted and scaled
        wrong = lambda by: rng.uniform(-by, by)
        camera = lambda side: Camera(side, np.radians(wrong(1.0)), np.radians(wrong(1.0)), wrong(12), wrong(12), 1 + wrong(0.02))
        self.cameras = {'A': camera(1), 'B': camera(-1)}
        self.next_picture = {'A': 0.001, 'B': 0.0052}
        self.picture_every = {'A': 1 / 120.1, 'B': 1 / 119.9}
        self.rate = rate
        self.picture_delay = 0.012     # from the picture to the program
        if rate < 100:                 # the cameras take turns, and the full picture takes longer to arrive: measured on the machine
            self.picture_every = {'A': 1 / rate, 'B': 1 / rate}
            self.next_picture = {'A': 0.001, 'B': 0.001 + 0.5 / rate}
            self.picture_delay = 0.0195
        self.pixel_noise = 0.9
        self.missed = 0.01             # how often a camera does not see a bean

        # the trays: at which speed each one shakes best, and how many beans tray 1 moves
        self.resonance = [rng.uniform(34, 50), rng.uniform(50, 66)]
        self.feed = rng.uniform(0.8, 1.25)
        self.tray_command = (50, 0, 50, 0)

        # the beans: L, a, b and how much they vary, for good ones (0) and quakers (1)
        self.colours = {0: (np.array([38.0, 11.0, 17.0]), np.array([4.0, 2.0, 3.0])),
                        1: (np.array([57.0, 10.0, 30.0]), np.array([5.0, 2.5, 4.0]))}
        self.quakers = 0.1             # their share in mixed beans
        self.kind = None               # None: mixed. 0 or 1: only this kind is in the hopper
        self.empty = False
        self.beans_left = beans
        self.clump = clump
        self.beans = []                # in the air now
        self.out = []                  # landed: (time, kind, in the box for pale beans, was hit, number)
        self._due = 0.0
        self._made = 0

        self.pressure = 0.0
        self.leak_rate = leak
        self.puffs = []                # (valve, air from, air until)

    def now(self):
        return self.clock

    # ---- what the Pico does
    def trays(self, hz1, power1, hz2, power2):
        self.tray_command = (hz1, power1, hz2, power2)

    def fire(self, valve, on, length):
        if on < self.clock + 0.0015:
            return False
        if valve not in self.dead:
            opens = on + self.opens_after[valve] + self.rng.normal(0, self.jitter)
            closes = on + length + self.closes_after[valve] + self.rng.normal(0, self.jitter)
            self.puffs.append((valve, opens, closes))
        return True

    def pump_to(self, bar, wait):
        self.pressure = min(bar, 2.05 - self.leak_rate * 3)
        return self.pressure

    def leak(self, seconds):
        return 0.03 + self.leak_rate

    def dip(self, valve, microseconds):
        """the pressure sensor while one valve opens: 120 readings, one every 0.5 ms"""
        t = np.arange(120) * 0.5
        opens = 5 + self.opens_after[valve] * 1000
        drop = np.zeros(120)
        if valve not in self.dead:
            drop = 900 * np.clip((t - opens) / 12, 0, 1) * np.exp(-np.clip(t - opens - 20, 0, None) / 15)
        return 20000 - drop + self.rng.normal(0, 25, 120)

    # ---- the world
    def _beans_per_second(self):
        shakes = lambda hz, power, best: power / np.hypot(1, (hz - best) / 4.0)
        hz1, power1, hz2, power2 = self.tray_command
        tray1 = self.feed * 95 * shakes(hz1, power1, self.resonance[0])
        tray2 = 260 * shakes(hz2, power2, self.resonance[1])
        fade = min(1.0, self.beans_left / 150 + 0.15) if self.beans_left > 0 else 0.0     # the hopper runs empty
        tray1 *= fade
        return 0.0 if self.empty else min(tray1, tray2) * (tray2 > 4)

    def _spawn(self, dt):
        """new beans leave the slide"""
        rng = self.rng
        self._due += self._beans_per_second() * dt * rng.uniform(0.6, 1.4)
        while self._due > 1:
            self._due -= 1
            self.beans_left -= 1
            if self.beans_left < 0:
                self._due = 0
                break
            lane = rng.integers(4)
            together = 2 if rng.random() < self.clump else 1
            t = self.clock + rng.uniform(0, dt)
            for i in range(together):
                kind = int(rng.random() < self.quakers) if self.kind is None else self.kind
                colour, varies = self.colours[kind]
                faster = rng.normal(1, 0.045)
                self.beans.append(dict(
                    id=self._made, kind=kind,
                    start=t + i * rng.uniform(0.006, 0.014),
                    position=np.array([93 + rng.normal(0, 1.5), -172 + rng.normal(0, 1.0), LANES[lane] + 1.2 + rng.normal(0, 2.4)]),
                    speed=np.array([780 * faster + rng.normal(0, 25), -1350 * faster + rng.normal(0, 30), rng.normal(0, 25)]),
                    lab=colour + rng.normal(0, 1, 3) * varies,
                    hit=False,
                    size=rng.uniform(4, 6)))               # nothing uses the size so far
                self._made += 1

    def _step(self, dt):
        """everything moves on by dt"""
        now = self.clock
        for bean in self.beans:
            if now < bean['start']:
                continue
            force = np.array([0, -9810.0, 0.0])
            for valve, opens, closes in self.puffs:
                from_jet = bean['position'][:2] - JET
                if (opens <= now < closes and abs(bean['position'][2] - LANES[valve]) < 11
                        and abs(from_jet @ ACROSS_JET) < 9 and abs(from_jet @ JET_DIRECTION) < 30):
                    force[:2] += JET_DIRECTION * self.push[valve] * 1000 * (self.pressure / 2.0)
                    bean['hit'] = True
                    break
            bean['speed'] += force * dt
            bean['position'] += bean['speed'] * dt

        flying = []
        for bean in self.beans:
            if now >= bean['start'] and bean['position'][1] < -372:
                self.out.append((now, bean['kind'], bool(bean['position'][0] < 166), bean['hit'], bean['id']))
            else:
                flying.append(bean)
        self.beans = flying
        self.puffs = [puff for puff in self.puffs if puff[2] > now - 0.01]
        self.clock += dt

    def shot(self, cam):
        """what one camera sees now: a list of (x, y, [L, a, b], size)"""
        camera, rng = self.cameras[cam], self.rng
        seen = []
        for bean in self.beans:
            if self.clock < bean['start'] or rng.random() < self.missed:
                continue
            x, y, distance = camera.project(*bean['position'])
            if 12 < x < WIDTH - 12 and 12 < y < HEIGHT - 12:
                seen.append((float(x) + rng.normal(0, self.pixel_noise * 1.4), float(y) + rng.normal(0, self.pixel_noise),
                             (bean['lab'] + rng.normal(0, 1.6, 3)).tolist(), 60.0 * 100 / float(distance)))
        return seen

    def frames(self, seconds):
        """The pictures of both cameras for so many seconds, as (camera, time, beans). They arrive a little late."""
        end = self.clock + seconds
        waiting = []
        steps = 0
        while self.clock < end:
            if steps % 40 == 0:
                self._spawn(0.01)
            steps += 1
            self._step(STEP)
            for cam in 'AB':
                if self.clock >= self.next_picture[cam]:
                    heapq.heappush(waiting, (self.clock + self.picture_delay, cam, self.clock, self.shot(cam)))
                    self.next_picture[cam] += self.picture_every[cam]
            while waiting and waiting[0][0] <= self.clock:
                _, cam, t, beans = heapq.heappop(waiting)
                yield cam, t, beans
