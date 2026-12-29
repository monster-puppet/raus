#!/usr/bin/env python3
"""The sorter in a terminal, without the control page.

python3 run.py trays        only the two trays: the first test, before the rest is built
python3 run.py calibrate    calibrates the machine and the colour in one go
python3 run.py sort         sorts, and stops when no bean has come for some seconds
python3 run.py virtual 3    shows a calibration on virtual machine number 3 (also works on a PC)
"""
import os
import sys
import time

from sorter import calibrate
from sorter.core import load, save, Sorter

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'calibration.json')
GRAM = 0.13                            # what one roasted bean weighs, about


def ask(question):
    input('\n>>> ' + question + ', then press Enter ')


def trays():
    """The first test: only the two trays, no cameras and no air."""
    from sorter.machine import Pico
    pico = Pico()
    print('Type: speed1 power1 speed2 power2   for example  50 0.3 50 0.6   (empty line stops)')
    while True:
        line = input('> ').strip()
        if not line:
            pico.tell('X')
            return
        pico.tell('V ' + line)


def calibrate_all(machine, cal):
    ask('Hold a sheet of white paper between the cameras')
    machine.white()
    ask('Take the paper out')
    calibrate.everything(machine, cal, print, ask)
    save(cal, FILE)
    print('\nReady. Saved in', FILE)


def sort(machine, cal):
    if cal['colour'] is None:
        print('Calibrate first: python3 run.py calibrate')
        return
    machine.pump_to(cal['pressure'], 20)
    sorter = Sorter(machine, cal)
    stats = sorter.stats
    began = time.time()
    shown = 0.0
    done = False

    def tick(now):
        nonlocal shown, done
        sorter.flow(now)
        done = done or sorter.finished(now)
        if time.time() - shown > 1:
            shown = time.time()
            print(f"\r{stats['good']} good, {stats['rejected']} quakers, {sorter.rate(now):.0f} beans/s, "
                  f"{machine.pico.status[0]:.1f} bar   ", end='', flush=True)
            if stats['miss'] > 5 and stats['miss'] > 0.3 * (stats['hit'] + stats['miss']):
                print('\nMany puffs miss. Please run: python3 run.py calibrate')
                stats['miss'] = stats['hit'] = 0

    while not done:
        calibrate.run(machine, sorter, 0.5, tick)
    machine.pico.tell('X')                                 # trays, light and compressor off
    beans = stats['good'] + stats['rejected']
    seconds = time.time() - began
    print(f"\n\nDONE. No beans for {cal['stop_after']:g} seconds.\n{beans} beans, about {beans * GRAM:.0f} g, "
          f"in {seconds // 60:.0f} min {seconds % 60:.0f} s\n"
          f"{stats['rejected']} quakers taken out ({100 * stats['rejected'] / max(1, beans):.1f} %)")


def main(what):
    if what == 'virtual':
        from sorter.trial import trial
        trial(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
        return
    if what == 'trays':
        trays()
        return
    cal = load(FILE)
    from sorter.machine import Machine
    machine = Machine(cal)
    try:
        if what == 'calibrate':
            calibrate_all(machine, cal)
        elif what == 'sort':
            sort(machine, cal)
    except calibrate.Problem as problem:
        print('\nSTOPPED:', problem)
    finally:
        machine.stop()


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'virtual')
