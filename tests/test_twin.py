"""Whole machines that only exist in the computer: each is calibrated and then sorts. python tests/test_twin.py

Every virtual machine is built a little differently (valves, trays, cameras), like real ones are.
The calibration must find that out by itself, and the sorting must be good afterwards.
"""
import copy
import os
import shutil
import subprocess
import sys
import tempfile

import cv2

from helper import PI, Checks

from sorter import calibrate, collect, replay
from sorter.collect import Collector
from sorter.core import Sorter
from sorter.pretend import Pretend
from sorter.timing import TURN_EVERY, Times, Timing, missing, turn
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

# ---- 56 pictures per second: the cameras take turns, and every bean is seen only a few times
slow = trial(5, lambda line: None, rate=56)
ok('with 56 pictures per second the machine calibrates too', 'problem' not in slow, slow.get('problem'))
if 'problem' not in slow:
    ok('and nearly every quaker is blown out', share(slow['after'], 'quakers') >= 0.95, slow['after'])
    ok('and nearly every good bean is kept', share(slow['after'], 'good') >= 0.98, slow['after'])

for start in range(0, 17900, 300):                          # two cameras that start anyhow, and run a little differently
    a, b, worst = 0.0, float(start), 0.0
    coming = [17900] * 9                                    # a camera follows only 9 pictures later
    wanted = 17900
    for picture in range(1, 1200):
        a, b = a + 17900 * 1.00002, b + coming.pop(0)
        if picture % TURN_EVERY == 0:
            wanted = turn(b - a, 17900)
        coming.append(wanted)
        if picture > 400:
            worst = max(worst, abs((b - a) % 17900 - 8950))
    if worst > 300:
        break
ok('two cameras find their turns, however they start, and keep them', worst <= 300, (start, worst))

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

# ---- data for working on the machine: machine 3 once more, and everything about the batch is written down
work = tempfile.mkdtemp(prefix='raus_twin_')
folder = os.path.join(work, 'batch')
watched = Twin(3)
watched.pressure = 1.5
watched.snap = lambda track: []                            # a virtual machine has no photos and no pictures
watched.burst = lambda: []
watched.kind, watched.empty, watched.out = None, False, []
sorter = Sorter(watched, run['cal'])
collector = Collector(folder, dict(batch='test', name='Test', version='test', calibration=run['cal']), watched)
collector.watch(sorter)
given = []                                                 # every picture that the sorter got


def tick(now):
    sorter.flow(now)
    collector.tick(now)


def noted(frames):
    def all_of_them(seconds):
        for cam, t, beans in frames(seconds):
            given.append([cam, t, watched.now(), beans])
            yield cam, t, beans
    return all_of_them


watched.frames = noted(watched.frames)
calibrate.run(watched, sorter, 10.0, tick)
summary = collector.close(dict(outcome='finished'))
print('    collected:', {key: value for key, value in summary.items() if key != 'outcome'})
ok('collecting data changes nothing: the machine blows at the same beans at the same moments',
   watched.puffs == twin.puffs and [bean[1:] for bean in watched.out] == [bean[1:] for bean in twin.out] and sorter.stats == result['shots'],
   (sorter.stats, result['shots']))
ok('nothing was left out', summary['missed'] == 0 and summary['stopped'] is None and summary['outcome'] == dict(outcome='finished'), summary)
kept_pictures = list(replay.lines(folder, 'pictures.jsonl'))
ok('every picture is kept as the sorter got it, to the last digit, also the empty ones',
   kept_pictures == [[cam, t, now, [list(bean) for bean in beans]] for cam, t, now, beans in given] and summary['pictures'] == len(given)
   and any(not picture[3] for picture in kept_pictures), (len(kept_pictures), len(given)))
beans = list(replay.lines(folder, 'beans.jsonl'))
verdicts = [bean['verdict'] for bean in beans]
ok('every bean has a line, with the verdict about it',
   len(beans) == summary['beans'] == sorter.tracker.count and len({bean['id'] for bean in beans}) == len(beans)
   and (verdicts.count('kept'), verdicts.count('out'), verdicts.count('late')) == tuple(sorter.stats[key] for key in ('good', 'rejected', 'too_late')),
   (len(beans), sorter.tracker.count, sorter.stats))
decided = [bean for bean in beans if bean['verdict']]
ok('and with what the decision was made on: the looks, the time that was left, and how pale each camera saw it',
   all(3 <= bean['decided']['looks'] <= len(bean['t']) == len(bean['s']) == len(bean['z']) == len(bean['lab']) == len(bean['cam'])
       and (max(bean['decided']['pale'].values()) > 0) == (bean['verdict'] != 'kept')
       and bean['decided']['seen_enough'] == ('A' in bean['cam'][:bean['decided']['looks']] and 'B' in bean['cam'][:bean['decided']['looks']]
                                              and bean['decided']['looks'] >= 5)
       for bean in decided)
   and sum(not bean['decided']['seen_enough'] for bean in decided) == sorter.timing_report()['hurried'],
   decided[:1])
shot = [bean for bean in beans if bean['shot']]
ok('a bean that was blown at has its puff, and what the cameras saw of it afterwards',
   len(shot) == verdicts.count('out') + verdicts.count('late')
   and all(set(bean['shot']['valves']) <= {0, 1, 2, 3} and bean['shot']['puff'] == run['cal']['puff'] for bean in shot)
   and sum(bean['shot']['push'] is not None and bean['shot']['push'] > 1.2 for bean in shot) == sorter.stats['hit']
   and sum(bean['shot']['push'] is not None and bean['shot']['push'] <= 1.2 for bean in shot) == sorter.stats['miss'], shot[:1])
readings = list(replay.lines(folder, 'readings.jsonl'))
ok('twice a second the air and the trays are noted',
   18 <= len(readings) <= 21 and readings[-1]['good'] <= sorter.stats['good'] and readings[-1]['beans_per_second'] > 10
   and all(0.05 <= reading['feed'] <= 1.0 for reading in readings[1:]), readings[-1:])

again, new_verdicts = replay.again(folder)
ok('the batch can be sorted again from its pictures alone, and every bean gets the same verdict',
   again.stats == sorter.stats and replay.compare(folder, new_verdicts) == (len(decided), {})
   and len(again.hardware.puffs) >= sorter.stats['rejected'] > 20,
   (again.stats, replay.compare(folder, new_verdicts)))
stricter = replay.compare(folder, replay.again(folder, dict(strict=3.0))[1])
ok('and with a stricter colour line it shows which of these beans would have gone out as well',
   set(stricter[1]) == {('kept', 'out')} and 0 < stricter[1]['kept', 'out'] < 60, stricter)
told = subprocess.run([sys.executable, os.path.join(PI, '..', 'tools', 'replay.py'), folder, 'strict=3.0'], capture_output=True, text=True, timeout=300)
ok('python tools/replay.py says the same', told.returncode == 0 and f"{stricter[1]['kept', 'out']} of {len(decided)} beans: then kept, now out" in told.stdout,
   told.stdout[-300:] + told.stderr[-300:])

few = Twin(5, rate=56)                                     # with 56 pictures per second the sorter has other rules: also when it sorts again
few.pressure = 1.5
few.kind, few.empty, few.out = None, False, []
sorter = Sorter(few, slow['cal'])
slow_folder = os.path.join(work, 'slow')
collector = Collector(slow_folder, dict(calibration=slow['cal'], pictures_per_second=56), few)
collector.watch(sorter)
calibrate.run(few, sorter, 10.0, tick)
collector.close()
again, new_verdicts = replay.again(slow_folder)
ok('a batch with 56 pictures per second is sorted again with the same verdicts', again.stats == sorter.stats and again.few
   and not replay.compare(slow_folder, new_verdicts)[1], (again.stats, sorter.stats))

# the pretend machine also has photos and whole pictures
pretend = Pretend(copy.deepcopy(run['cal']), seed=3)
pretend._fast = True                                       # do not wait for the clock
pretend.pressure = 1.5
pretend.kind, pretend.empty = None, False
folder = os.path.join(work, 'pretend')
sorter = Sorter(pretend, pretend.cal)
collector = Collector(folder, dict(calibration=pretend.cal), pretend)
collector.watch(sorter)
calibrate.run(pretend, sorter, 8.0, tick)
summary = collector.close()
decided = [bean for bean in replay.lines(folder, 'beans.jsonl') if bean['verdict']]
photos = list(replay.lines(os.path.join(folder, 'photos'), 'list.jsonl'))
ok('there is a photo of every bean that was decided, kept or blown out, from each camera that had seen it',
   summary['missed'] == 0 and summary['photos'] == len(photos) > len(decided)
   and {photo['bean'] for photo in photos} == {bean['id'] for bean in decided}
   and all(os.path.getsize(os.path.join(folder, 'photos', photo['id'] + '.jpg')) > 300 for photo in photos)
   and any(bean['verdict'] == 'kept' for bean in decided), (summary, len(photos), len(decided)))
bursts = list(replay.lines(folder, 'bursts.jsonl'))
picture = cv2.imread(os.path.join(folder, 'bursts', bursts[0]['file'])) if bursts else None
ok('and a burst of whole pictures of both cameras, each with the beans that were found in it',
   summary['bursts'] == 1 and len(bursts) == 48 and {burst['camera'] for burst in bursts} == {'A', 'B'}
   and picture is not None and picture.shape == (432, 768, 3) and any(burst['beans'] for burst in bursts)
   and len({burst['file'] for burst in bursts}) == 48, (summary, len(bursts)))

# a disk that is nearly full, and a collector that breaks
free_mb = collect.free_mb
collect.free_mb = lambda folder: 100.0
pretend = Pretend(copy.deepcopy(run['cal']), seed=3)
pretend._fast = True
pretend.pressure = 1.5
pretend.kind, pretend.empty = None, False
folder = os.path.join(work, 'full')
sorter = Sorter(pretend, pretend.cal)
collector = Collector(folder, dict(calibration=pretend.cal), pretend)
collector.watch(sorter)
calibrate.run(pretend, sorter, 3.0, tick)
summary = collector.close()
collect.free_mb = free_mb
ok('when the disk is nearly full the collecting stops, and the sorting goes on',
   summary['stopped'] and summary['pictures'] < 100 and summary['bytes'] < 200000 and sorter.stats['good'] > 30, (summary, sorter.stats))

broken = Twin(3)                                           # this one has no photos and no pictures to give: every such wish fails
broken.pressure = 1.5
broken.kind, broken.empty, broken.out = None, False, []
sorter = Sorter(broken, run['cal'])
collector = Collector(os.path.join(work, 'broken'), dict(calibration=run['cal']), broken)
collector.watch(sorter)
collector._write_bean = lambda *said: 1 / 0
calibrate.run(broken, sorter, 10.0, tick)
summary = collector.close()
ok('a collector that fails at every turn only counts what it missed: the sorting is the same',
   summary['missed'] > 300 and summary['beans'] == 0 and sorter.stats == result['shots'] and broken.puffs == twin.puffs, (summary, sorter.stats))
shutil.rmtree(work, ignore_errors=True)

# the same from the terminal, as the owner can run it
shown = subprocess.run([sys.executable, os.path.join(PI, 'run.py'), 'virtual', '2'], capture_output=True, text=True, timeout=600)
ok('python run.py virtual 2 shows the same', shown.returncode == 0 and 'after calibration:  quakers removed 140/140, good kept 1011/1020' in shown.stdout,
   shown.stdout[-400:] + shown.stderr[-400:])
ok.end()
