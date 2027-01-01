"""The drop test: one bean falls past the cameras, and the machine says how well it has seen it.

It needs no calibration and no finished machine: only the cameras and their light. So it does not follow
the bean like the sorter does. It collects every picture with a bean in it until no more come.
"""
import json
import os
import shutil
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from .collect import GO_ON_WITH, free_mb, plain
from .geometry import FOCAL

QUIET = 0.08                           # seconds without a bean: then it has fallen past. Not longer: the cameras keep their pictures only a fifth of a second
TOO_LONG = 1.0                         # seconds: what stays in view so long is no falling bean
DISTANCE = 110.0                       # mm from a lens to the middle between the cameras, where the bean should fall
ENOUGH = 5                             # the sorter wants a bean in so many pictures, and in both cameras


class Drop:
    """Gets what the cameras see, and has a result after every bean."""

    def __init__(self):
        self.seen = []                 # (camera, time, bean) of the bean that is falling now
        self.stays = False             # something is in view that does not fall

    def picture(self, cam, t, beans):
        """One picture. Returns what was seen of a bean when it has just fallen past, otherwise None."""
        if beans:
            self.seen.append((cam, t, max(beans, key=lambda bean: bean[3])))
        if not self.seen:
            self.stays = False
            return None
        first, last = self.seen[0][1], max(t for _, t, _ in self.seen)
        if last - first > TOO_LONG:
            self.stays = True
            self.seen = self.seen[-1:]
            return None
        if t - last < QUIET:
            return None
        seen, self.seen = self.seen, []
        if self.stays or len(seen) < 2:                    # a hand that was taken away, or a speck of dust
            self.stays = False
            return None
        return seen


def report(seen):
    """What to tell about one bean: for each camera in how many pictures it was, its colour, and how fast it fell."""
    told = {}
    for cam in 'AB':
        mine = [(t, bean) for c, t, bean in seen if c == cam]
        if not mine:
            told[cam] = None
            continue
        light, a, b = np.median([bean[2] for _, bean in mine], 0)
        told[cam] = dict(pictures=len(mine), light=round(float(light), 1), a=round(float(a), 1), b=round(float(b), 1), speed=None, along=None)
        if len(mine) >= 3:
            t = np.array([t for t, _ in mine]) - mine[0][0]
            across, down = (np.polyfit(t, [bean[i] for _, bean in mine], 1)[0] for i in (0, 1))       # pixels per second
            told[cam]['speed'] = round(float(np.hypot(across, down)) * DISTANCE / FOCAL / 1000, 1)
            told[cam]['along'] = bool(abs(across) > abs(down))         # the long side of the picture must run along the fall
    both = all(told.values())
    return dict(told, good=both and sum(one['pictures'] for one in told.values()) >= ENOUGH)


def whole_fall(pictures):
    """All pictures of one fall in one: the bean is in it as often as the camera saw it."""
    whole = None
    for picture in pictures:
        whole = picture.copy() if whole is None else np.maximum(whole, picture, out=whole)
    return whole


class Recorder:
    """Keeps one drop test on the disk, every picture without any loss, so that the finding of beans can be improved
    without dropping more. DATA.md describes the files. A thread of its own writes: the cameras do not wait for the disk."""

    def __init__(self, folder, about, machine, tell):
        self.folder, self.about, self.machine, self.tell = folder, about, machine, tell
        self.number = 0
        self._writer = ThreadPoolExecutor(1)
        self._jobs = []

    def keep(self, seen):
        """A bean has just fallen past. Its pictures are still there, but not for long."""
        self.number += 1
        self._jobs.append(self._writer.submit(self._keep, self.number, seen, self.machine.burst()))
        self.check()

    def check(self):
        """What went wrong while writing comes out here."""
        while self._jobs and self._jobs[0].done():
            self._jobs.pop(0).result()

    def close(self):
        self._writer.shutdown(wait=True)

    def _begin(self):
        """The test before goes only now, when there is something new to keep."""
        shutil.rmtree(self.folder, ignore_errors=True)
        os.makedirs(self.folder)
        with open(os.path.join(self.folder, 'about.json'), 'w', encoding='utf-8') as f:
            json.dump(plain(self.about), f, indent=1)
        for cam, finder in getattr(self.machine, 'finders', {}).items():
            self._png(f'empty_{cam}.png', finder.background)
            self._png(f'masked_{cam}.png', finder.keep)

    def _keep(self, number, seen, burst):
        if number == 1:
            self._begin()
        if free_mb(self.folder) < GO_ON_WITH:
            raise RuntimeError('The disk is nearly full.')
        first, last = seen[0][1] - 0.001, max(t for _, t, _ in seen) + 0.001
        fall = dict(A=[], B=[])
        files = []
        for i, (cam, t, picture, beans) in enumerate(burst):
            picture = picture() if callable(picture) else picture
            if picture is None:                            # a newer one has taken its place
                continue
            name = f'{number:03d}{cam}{i:02d}.png'
            self._png(name, picture)
            files.append(dict(camera=cam, t=t, file=name, beans=beans))
            if first <= t <= last:
                fall[cam].append(picture)
        told = dict(report(seen), n=number)
        with open(os.path.join(self.folder, 'drops.jsonl'), 'a', encoding='utf-8') as f:
            how = self.machine.how() if hasattr(self.machine, 'how') else {}
            f.write(json.dumps(plain(dict(told, how=how, pictures=files))) + '\n')
        photos = {cam: cv2.imencode('.jpg', cv2.cvtColor(whole_fall(some), cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()
                  for cam, some in fall.items() if some}
        self.tell(told, photos)

    def _png(self, name, picture):
        picture = picture if picture.ndim == 2 else cv2.cvtColor(picture, cv2.COLOR_RGB2BGR)
        _, png = cv2.imencode('.png', picture, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        with open(os.path.join(self.folder, name), 'wb') as f:
            f.write(png.tobytes())
