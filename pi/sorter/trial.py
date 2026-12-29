"""A whole calibration on a virtual machine, and how well that machine sorts before and after it.

`python3 run.py virtual 3` shows it for machine number 3. The tests use it too.
"""
import copy

import numpy as np

from . import calibrate, questions
from .core import DEFAULT, Sorter
from .twin import Twin


def owner_of(twin):
    """Does with a virtual machine what the calibration asks the owner to do. Use it as `ask`."""
    def ask(question):
        if question == questions.GOOD_BEANS:
            twin.kind, twin.empty = 0, False
        elif question == questions.QUAKERS:
            twin.kind, twin.empty = 1, False
        elif question == questions.RUN_EMPTY:
            twin.empty = True
            for _ in twin.frames(0.6):
                pass
    return ask


def sort(twin, cal, seconds=40.0):
    """Sorts mixed beans on a virtual machine. Returns what happened to them, and the sorter itself."""
    twin.kind, twin.empty, twin.out = None, False, []
    sorter = Sorter(twin, cal)
    calibrate.run(twin, sorter, seconds, sorter.flow)
    landed = np.array([bean[:3] for bean in twin.out[60:]], float)      # without the first beans: the stream was not steady yet
    quaker = landed[:, 1] == 1
    blown_out = landed[:, 2]
    result = dict(quakers=int(quaker.sum()), quakers_removed=int(blown_out[quaker].sum()),
                  good=int((~quaker).sum()), good_kept=int((~quaker).sum() - blown_out[~quaker].sum()),
                  per_second=len(landed) / (landed[-1, 0] - landed[0, 0]), shots=dict(sorter.stats))
    return result, sorter


def describe(result):
    return (f"quakers removed {result['quakers_removed']}/{result['quakers']}, "
            f"good kept {result['good_kept']}/{result['good']}, {result['per_second']:.0f} beans/s, shots {result['shots']}")


def trial(seed, say=print, seconds=40.0, **faults):
    """Calibrates virtual machine number `seed` and sorts with it, before and after.

    faults: what is wrong with this machine, see Twin. Returns dict(cal=, before=, after=),
    or dict(problem=text) when the calibration found something that the owner must put right.
    """
    twin = Twin(seed, **faults)
    cal = copy.deepcopy(DEFAULT)
    say(f'machine {seed} true delays {np.round(twin.opens_after * 1000, 1)} tray resonance {np.round(twin.resonance, 1)}')
    uncalibrated = copy.deepcopy(cal)
    try:
        calibrate.everything(twin, cal, lambda line: say('    ' + line), owner_of(twin))
    except calibrate.Problem as problem:
        say(f'    STOPPED: {problem}')
        return dict(problem=str(problem))
    uncalibrated['colour'] = cal['colour']                 # the comparison is about the machine, not about the colour
    twin.pressure = 1.5
    before = sort(twin, uncalibrated, seconds)[0]
    say('    before calibration: ' + describe(before))
    after = sort(twin, cal, seconds)[0]
    say('    after calibration:  ' + describe(after))
    return dict(cal=cal, before=before, after=after)
