"""Sorts a collected batch once more, on any computer: the same pictures at the same moments, with a sorter of today.

With the calibration of the batch it must decide exactly as the machine did. With another one it
shows what a change would have done to these very beans. tools/replay.py is the command for it.
"""
import copy
import json
import os

from .core import DEFAULT, Sorter


class Recorded:
    """Stands in for the machine: the clock shows what it showed then, and the puffs are only noted."""

    def __init__(self, rate=120):
        self.clock = 0.0
        self.rate = rate               # pictures per second: the sorter has other rules when there are few
        self.puffs = []                # (valve, on, length) of every puff that would have been in time

    def now(self):
        return self.clock

    def fire(self, valve, on, length):
        if on < self.clock + 0.0015:
            return False
        self.puffs.append((valve, on, length))
        return True

    def trays(self, *settings):
        pass


class Verdicts:
    """Takes the place of the Collector in the sorter, and only remembers the verdict about every bean."""

    def __init__(self):
        self.of = {}                   # 'kept', 'out' or 'late' for the number of every bean that was decided

    def picture(self, *said):
        pass

    def decided(self, track, *said):
        self.of[track.id] = 'kept' if track.shot is None else 'out' if track.fired is not None else 'late'

    def left(self, track):
        pass


def read_json(folder, name):
    with open(os.path.join(folder, name), encoding='utf-8') as f:
        return json.load(f)


def lines(folder, name):
    """The lines of one of the files, one after the other. A last line cut short by a power cut is left out."""
    try:
        with open(os.path.join(folder, name), encoding='utf-8') as f:
            for line in f:
                try:
                    yield json.loads(line)
                except ValueError:
                    pass
    except OSError:
        pass


def again(folder, change=None, sorter_class=Sorter):
    """Sorts the batch in this folder again. change: entries of the calibration to use instead, for example
    dict(strict=1.0). Returns the sorter, and for every bean that was decided its verdict."""
    about = read_json(folder, 'about.json')
    cal = copy.deepcopy(DEFAULT)
    cal.update(about['calibration'])
    cal.update(change or {})
    machine = Recorded(about.get('pictures_per_second', 120))
    sorter = sorter_class(machine, cal)
    sorter.collect = verdicts = Verdicts()
    for cam, t, now, beans in lines(folder, 'pictures.jsonl'):
        machine.clock = now
        sorter.frame(cam, t, beans)
    return sorter, verdicts.of


def compare(folder, verdicts):
    """How the new verdicts differ from what the machine did: (beans in both, {(then, now): how many})."""
    then = {bean['id']: bean['verdict'] for bean in lines(folder, 'beans.jsonl') if bean['verdict']}
    changed = {}
    for id in sorted(set(then) & set(verdicts)):
        if then[id] != verdicts[id]:
            changed[then[id], verdicts[id]] = changed.get((then[id], verdicts[id]), 0) + 1
    return len(set(then) & set(verdicts)), changed
