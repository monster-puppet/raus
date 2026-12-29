#!/usr/bin/env python3
"""Sorts a collected batch once more on this computer, and says what would have been different.

python3 tools/replay.py folder_of_the_batch                 exactly as then: must give the same verdicts
python3 tools/replay.py folder_of_the_batch strict=1.5      with another setting of the calibration

The folder is one batch from the collected data of a machine (see DATA.md), unpacked.
Numbers and lists are given as in JSON: puff=0.010 or latency=[0.012,0.012,0.012,0.012].
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'pi'))

from sorter import replay


def main(folder, *changes):
    change = {}
    for entry in changes:
        key, _, value = entry.partition('=')
        change[key] = json.loads(value)
    about = replay.read_json(folder, 'about.json')
    print(f"Batch {about['batch']} \"{about['name']}\", sorted with version {about['version']}")
    sorter, verdicts = replay.again(folder, change)
    beans, changed = replay.compare(folder, verdicts)
    counts = {key: sorter.stats[key] for key in ('good', 'rejected', 'too_late')}
    print('Sorted again' + (f' with {change}' if change else '') + f': {counts}')
    if not changed:
        print(f'All {beans} beans get the same verdict as then.')
    for (then, now), count in sorted(changed.items()):
        print(f'{count} of {beans} beans: then {then}, now {now}')


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(*sys.argv[1:])
