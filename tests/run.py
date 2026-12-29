#!/usr/bin/env python3
"""Runs the tests, one after the other, and says at the end which of them did not pass.

python tests/run.py                 all of them, about ten minutes
python tests/run.py vision web      only these

Every test is also a program of its own, for example: python tests/test_web.py
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(HERE)

# name -> what it tests
TESTS = dict(
    pico='the program of the Pico, on a pretend Pico',
    pico_first='putting the program on a new Pico',
    vision='finding beans in pictures',
    twin='calibrating and sorting, on machines that only exist in the computer',
    system='Wi-Fi, switching off and the screen',
    web='the control program, with stand-ins for the Pico and the cameras',
    page='the files of the control page: do they fit together',
    api='connections to phones, apps and services',
    update='updating, with a pretend GitHub',
)


def cannot_run(name):
    """Why this test cannot run here, or None. A test that is missing does not count as that: it fails."""
    if name == 'update' and not os.path.exists(os.path.join(TOP, 'tools', 'package.py')):
        return 'it needs the tools folder, which is not part of an installed machine'
    if name == 'api' and not os.path.exists(os.path.join(TOP, 'example_service', 'service.py')):
        return 'it needs the example service, which is not part of an installed machine'
    return None


def main():
    wanted = sys.argv[1:] or list(TESTS)
    unknown = [name for name in wanted if name not in TESTS]
    if unknown:
        sys.exit(f"No such test: {', '.join(unknown)}. There are: {', '.join(TESTS)}")
    failed, skipped = [], []
    for name in wanted:
        why_not = cannot_run(name)
        if why_not:
            skipped.append(name)
            print(f'\n==== {name}: left out, {why_not}', flush=True)
            continue
        print(f'\n==== {name}: {TESTS[name]}', flush=True)
        started = time.time()
        code = subprocess.run([sys.executable, os.path.join(HERE, f'test_{name}.py')], cwd=TOP).returncode
        how = {0: 'passed', 3: 'cannot run on this computer'}.get(code, 'FAILED')      # 3: the test says so itself
        print(f'==== {name}: {how} after {time.time() - started:.0f} s', flush=True)
        if code == 3:
            skipped.append(name)
        elif code:
            failed.append(name)
    print()
    if skipped:
        print('left out:', ', '.join(skipped))
    if failed:
        print('FAILED:', ', '.join(failed))
        sys.exit(1)
    print('all tests passed')


if __name__ == '__main__':
    main()
