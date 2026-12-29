"""Keeps everything about a batch that can help to improve the machine later. DATA.md describes the files.

Never in the way of the sorting: the sorter only hands things over, a thread of its own writes
them down, and what that thread cannot keep up with is left out and counted.
"""
import json
import os
import queue
import shutil
import threading
import time

import cv2
import numpy as np

from .pictures import Pictures

GO_ON_WITH = 400                       # MB free on the disk: with less, a running batch stops collecting
READING_EVERY = 0.5                    # seconds between two readings of air and trays
BURST_EVERY = 30.0                     # seconds between two bursts of whole pictures
FIRST_BURST = 4.0                      # seconds after the start: the beans are flowing by then


def free_mb(folder):
    """How much room is left on the disk of this folder."""
    return shutil.disk_usage(folder).free / 1e6


def plain(value):
    """The same value with nothing in it that JSON does not know."""
    if isinstance(value, dict):
        return {str(key): plain(entry) for key, entry in value.items()}
    if isinstance(value, (list, tuple, np.ndarray)):
        return [plain(entry) for entry in value]
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    return value


def paleness(colour, strict, labs, cams):
    """How far each camera sees a bean on the pale side of the limit: {'A': ..., 'B': ...}. Above 0 is pale.

    The same sum as Sorter.is_quaker, for the looks that are given here.
    """
    if not colour:
        return {}
    pale = {}
    for cam in 'AB':
        seen = [lab for lab, c in zip(labs, cams) if c == cam]
        if seen:
            pale[cam] = float(np.dot(colour['w'], np.median(seen, 0)) - colour['limit'] + strict)
    return pale


class Collector:
    """Writes down one batch, into its own folder.

    The sorter calls picture, decided and left, the job calls tick. None of them waits for the disk.
    """

    def __init__(self, folder, about, machine):
        self.folder = folder
        self.machine = machine
        self.counts = dict(pictures=0, beans=0, readings=0, bursts=0, missed=0)
        self.stopped = None            # why nothing more is collected, if so
        self.sorter = None             # set by watch()
        self._decisions = {}           # for every bean that is decided and still in the picture: what was known then
        self._next_reading = self._next_burst = None
        os.makedirs(os.path.join(folder, 'bursts'))
        self._write_json('about.json', about)
        self.photos = Pictures(os.path.join(folder, 'photos'), most=10 ** 9, waiting=2000)
        self._waiting = queue.Queue(4000)
        self._thread = threading.Thread(target=self._work, daemon=True)
        self._thread.start()
        self._hand('empty', getattr(machine, 'finders', None))

    def watch(self, sorter):
        """From now on this sorter tells what it sees and does."""
        self.sorter = sorter
        self._next_reading = sorter.started
        self._next_burst = sorter.started + FIRST_BURST
        self._colour = sorter.cal.get('colour')
        self._strict = sorter.cal.get('strict', 0.0)
        sorter.collect = self

    def _hand(self, kind, what):
        if self.stopped:
            return
        try:
            self._waiting.put_nowait((kind, what))
        except queue.Full:
            self.counts['missed'] += 1

    # ---- what the sorter tells, picture by picture. Nothing in here may stop the sorting.
    def picture(self, cam, t, now, beans):
        """One picture, as the sorter got it: with these lines the whole batch can be sorted again later."""
        self._hand('picture', (cam, t, now, beans))

    def decided(self, track, now, time_left, seen_enough, fit, arrival):
        """The sorter has made up its mind about this bean. The photo is taken now, from the looks it decided on."""
        if self.stopped:
            return
        try:
            self._decisions[track.id] = (now, time_left, seen_enough, len(track.t), tuple(fit), arrival,
                                         track.shot is not None, track.fired is not None)
            self.photos.put(self.machine.snap(track), now - self.sorter.started, bean=track.id)
        except Exception:
            self.counts['missed'] += 1

    def left(self, track):
        """This bean has left the picture: everything that was seen of it."""
        self._hand('bean', (track, self._decisions.pop(track.id, None)))

    def tick(self, now):
        """Called by the job, some times a second: the readings of the machine, and now and then a burst of whole pictures."""
        if self.stopped:
            return
        try:
            if now >= self._next_reading:
                self._next_reading = now + READING_EVERY
                self._hand('reading', self._reading(now))
                if free_mb(self.folder) < GO_ON_WITH:
                    self.stopped = 'The disk is nearly full.'
            if now >= self._next_burst:
                self._next_burst = now + BURST_EVERY
                self.counts['bursts'] += 1
                self._hand('burst', (self.counts['bursts'], self.machine.burst()))
        except Exception:
            self.counts['missed'] += 1

    def _reading(self, now):
        sorter, machine = self.sorter, self.machine
        status = getattr(getattr(machine, 'pico', None), 'status', None)
        lost = getattr(machine, 'lost', None)              # only a real machine counts what it loses
        return dict(at=round(now - sorter.started, 3), pico=plain(list(status)) if status is not None else None,
                    beans_per_second=sorter.beans_per_second(now, 1.0), feed=plain(sorter._feed),
                    lost=plain(list(lost())) if lost else None, **sorter.stats)

    # ---- the thread that writes
    def _work(self):
        try:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 15)      # Linux: this thread only gets what is left over
        except Exception:
            pass
        names = dict(picture='pictures.jsonl', bean='beans.jsonl', reading='readings.jsonl', burst='bursts.jsonl')
        self._files = files = {kind: open(os.path.join(self.folder, name), 'a', encoding='utf-8') for kind, name in names.items()}
        try:
            while True:
                item = self._waiting.get()
                if item is None:
                    return
                kind, what = item
                try:
                    getattr(self, '_write_' + kind)(files.get(kind), what)
                except Exception:
                    self.counts['missed'] += 1
        finally:
            for f in files.values():
                f.close()

    @staticmethod
    def _line(f, value):
        f.write(json.dumps(value, separators=(',', ':')) + '\n')

    def _write_picture(self, f, what):
        cam, t, now, beans = what
        self._line(f, [cam, t, now, plain(beans)])
        self.counts['pictures'] += 1

    def _write_bean(self, f, what):
        track, decision = what
        start = self.sorter.started
        near = lambda times: [round(float(t) - start, 5) for t in times]
        mm = lambda values: [round(float(v), 2) for v in values]
        bean = dict(id=track.id, cam=''.join(track.cam), t=near(track.t), s=mm(track.s), z=mm(track.z),
                    lab=[mm(lab) for lab in track.lab], area=[round(float(a)) for a in track.area],
                    verdict=None, decided=None, shot=None)
        if decision:
            now, time_left, seen_enough, looks, fit, arrival, shot_at, in_time = decision
            pale = paleness(self._colour, self._strict, track.lab[:looks], track.cam[:looks])
            bean['verdict'] = 'kept' if not shot_at else 'out' if in_time else 'late'
            bean['decided'] = dict(at=round(now - start, 5), left_ms=round(time_left * 1000, 2), seen_enough=bool(seen_enough),
                                   looks=looks, arrival=round(float(arrival) - start, 5),
                                   fit=[round(float(fit[0]) - start, 6)] + [round(float(v), 3) for v in fit[1:]],
                                   pale={cam: round(value, 2) for cam, value in pale.items()})
        shot = track.shot
        if shot:
            bean['shot'] = dict(valves=plain(shot.get('valves', [shot['v']])), on=round(float(shot['on']) - start, 5),
                                puff=shot['puff'], push=None if shot.get('push') is None else round(float(shot['push']), 2),
                                seen_after=[[round(float(t) - start, 5), round(float(ahead), 2), round(float(s), 2)]
                                            for t, ahead, s in shot.get('defl', [])])
        self._line(f, bean)
        self.counts['beans'] += 1

    def _write_reading(self, f, reading):
        self._line(f, reading)
        self.counts['readings'] += 1
        for other in self._files.values():                 # twice a second everything is on its way to the disk
            other.flush()

    def _write_burst(self, f, what):
        """Whole pictures of both cameras, without any loss, each with the beans that were found in it."""
        number, pictures = what
        for i, (cam, t, picture, beans) in enumerate(pictures):
            picture = picture() if callable(picture) else picture
            name = f'{number:03d}{cam}{i:02d}.png'
            self._png(os.path.join('bursts', name), picture)
            self._line(f, dict(burst=number, camera=cam, t=t, file=name, beans=plain(beans)))
        f.flush()

    def _write_empty(self, f, finders):
        """What each camera took for the empty machine when it was switched on. The pretend machine has none."""
        for cam, finder in (finders or {}).items():
            self._png(f'empty_{cam}.png', finder.background)
            self._png(f'masked_{cam}.png', finder.keep, grey=True)

    def _png(self, name, picture, grey=False):
        picture = picture if grey else cv2.cvtColor(picture, cv2.COLOR_RGB2BGR)
        _, png = cv2.imencode('.png', picture, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        with open(os.path.join(self.folder, name), 'wb') as f:
            f.write(png.tobytes())

    def _write_json(self, name, value):
        with open(os.path.join(self.folder, name), 'w', encoding='utf-8') as f:
            json.dump(plain(value), f, indent=1)

    # ---- the end
    def close(self, outcome=None):
        """Writes what is still waiting, and a summary of what there is. Returns that summary."""
        if self.sorter:
            self.sorter.collect = None
            for track in self.sorter.tracker.tracks:       # the beans that were still in the picture
                self.left(track)
        try:
            self._waiting.put(None, timeout=5)
        except queue.Full:
            pass
        self._thread.join(30)
        self.photos.close()
        size = 0
        for path, _, names in os.walk(self.folder):
            size += sum(os.path.getsize(os.path.join(path, name)) for name in names)
        summary = dict(self.counts, photos=self.photos.saved, missed=self.counts['missed'] + self.photos.missing,
                       stopped=self.stopped, bytes=size, ended=time.time(), outcome=outcome)
        self._write_json('summary.json', summary)
        return summary
