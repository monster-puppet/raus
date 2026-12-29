"""Whole machines that only exist in the computer: each is calibrated and then sorts. python tests/test_twin.py

Every virtual machine is built a little differently (valves, trays, cameras), like real ones are.
The calibration must find that out by itself, and the sorting must be good afterwards.
"""
import os
import subprocess
import sys

from helper import PI, Checks

from sorter.timing import Times, Timing, missing
from sorter.trial import sort, trial
from sorter.twin import Twin

ok = Checks()


def share(result, what):
    return result[what + '_removed' if what == 'quakers' else what + '_kept'] / result[what]


for seed in (1, 2, 3):
    lines = []
    run = trial(seed, lines.append)
    print('\n'.join(lines))
    before, after = run['before'], run['after']
    ok(f'machine {seed}: after the calibration nearly every quaker is blown out', share(after, 'quakers') >= 0.95,
       share(after, 'quakers'))
    ok(f'machine {seed}: and nearly every good bean is kept', share(after, 'good') >= 0.985, share(after, 'good'))
    ok(f'machine {seed}: no puff misses its bean', after['shots']['miss'] <= 2 and after['shots']['too_late'] <= 2, after['shots'])
    ok(f'machine {seed}: it sorts at the speed that was asked for', 24 <= after['per_second'] <= 34, after['per_second'])
    ok(f'machine {seed}: the calibration made it better',
       share(after, 'quakers') > share(before, 'quakers') and after['shots']['miss'] < before['shots']['miss'],
       (share(before, 'quakers'), share(after, 'quakers'), before['shots'], after['shots']))
    if seed == 1:
        again = trial(seed, lambda line: None)
        ok('the same machine gives the same numbers every time', again == run)

# ---- how tight the timing was: machine 3 once more, with what its calibration found
twin = Twin(3)
twin.pressure = 1.5
result, sorter = sort(twin, run['cal'], 10.0)
timing = sorter.timing_report()
print('    timing:', timing)
ok('the timing readout: every picture with beans was 12 ms old, as a virtual machine delivers them',
   timing and timing['pictures'] > 1500 and 12.0 <= timing['age_ms'][0] <= timing['age_ms'][1] <= timing['age_ms'][2] <= 12.3, timing)
ok('it counts every decision, with the time that was left for it',
   timing and timing['decisions'] == sum(result['shots'][kind] for kind in ('good', 'rejected', 'too_late'))
   and timing['left_ms'][2] <= timing['left_ms'][1] <= timing['left_ms'][0] < 60 and 0 < timing['hurried'] < timing['decisions'], timing)
ok('a virtual machine loses no picture and no puff',
   timing and (timing['skipped'], timing['late_at_pico'], timing['too_late']) == (0, 0, result['shots']['too_late']), timing)

quiet = Twin(3)
quiet.pressure = 1.5
notes = Timing.picture, Timing.decision
Timing.picture = Timing.decision = lambda *said: None
same = sort(quiet, run['cal'], 10.0)[0]
Timing.picture, Timing.decision = notes
ok('noting the timing changes nothing: without it the machine sorts exactly the same', same == result and quiet.out == twin.out,
   (same, result))

times = Times()
for seconds in (0.010, 0.012, 0.030, float('nan'), float('inf')):
    times.add(seconds)
ok('times are kept as counts, and what is not a number is left out',
   times.number == 3 and [round(times.below(share), 4) for share in (0.01, 0.5, 0.99)] == [0.010, 0.012, 0.030],
   (times.number, [times.below(share) for share in (0.01, 0.5, 0.99)]))


class Lossy:
    """A machine that says what it has lost so far: pictures, and puffs at the Pico."""
    said = (3, 1)

    def lost(self):
        return self.said


lossy = Lossy()
timing = Timing(lossy)
timing.picture(5.0, False)                                 # an empty picture: nothing in it can be late
lossy.said = (10, 2)
for age in (0.010, 0.012, 0.030):
    timing.picture(age, True)
timing.decision(0.025, True)
timing.decision(0.004, False)
ok('the readout of a batch: pictures, decisions, and what the machine lost since the first picture',
   timing.report(too_late=1) == dict(pictures=3, age_ms=[12.0, 30.0, 30.0], decisions=2, left_ms=[4.0, 4.0, 4.0], hurried=1,
                                     skipped=7, too_late=1, late_at_pico=1), timing.report(too_late=1))
ok('no readout for a batch without a decision', Timing(lossy).report(too_late=0) is None)
ok('pictures that a camera left out are counted from the gap between two pictures',
   [missing(gap, 1 / 120) for gap in (1 / 120, 0.0086, 2 / 120, 0.017, 5 / 120, 0.0, -1.0)] == [0, 0, 1, 1, 4, 0, 0])

lines = []
dead = trial(50, lines.append, dead=(1,))                  # the second valve
print('\n'.join(lines))
ok('a valve that does not open is found and named', dead == dict(problem='Valve 2 does not open (no pressure drop). Check its wire and hose.'),
   dead)

lines = []
leaky = trial(51, lines.append, leak=0.2)
print('\n'.join(lines))
ok('a small leak is measured, and the machine still sorts well',
   any('loses 0.23 bar in 3 s' in line for line in lines) and share(leaky['after'], 'quakers') >= 0.95, lines[1:2])

# the same from the terminal, as the owner can run it
shown = subprocess.run([sys.executable, os.path.join(PI, 'run.py'), 'virtual', '2'], capture_output=True, text=True, timeout=600)
ok('python run.py virtual 2 shows the same', shown.returncode == 0 and 'after calibration:  quakers removed 86/86, good kept 1019/1024' in shown.stdout,
   shown.stdout[-400:] + shown.stderr[-400:])
ok.end()
