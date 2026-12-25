#!/usr/bin/env python3
"""python3 run.py calibrate | sort | trays | virtual"""
import sys, time, os
from sorter import calibrate as C
from sorter.core import load, save, Sorter
FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'calibration.json')
def ask(m): input('\n>>> ' + m + ', then press Enter ')
def main(what):
    if what == 'virtual':
        import test_twin; test_twin.one(int(sys.argv[2]) if len(sys.argv) > 2 else 1); return
    cal = load(FILE)
    if what == 'trays':                          # first test: only the two trays, no cameras, no air
        from sorter.machine import Pico
        p = Pico(); print('Type: speed1 power1 speed2 power2   for example  50 0.3 50 0.6   (empty line stops)')
        while True:
            l = input('> ').strip()
            if not l: p.tell('X'); return
            p.tell('V ' + l)
    from sorter.machine import Machine
    m = Machine(cal)
    try:
        if what == 'calibrate':
            ask('Hold a sheet of white paper between the cameras'); m.white(); ask('Take the paper out')
            C.everything(m, cal, print, ask); save(cal, FILE); print('\nReady. Saved in', FILE)
        elif what == 'sort':
            if cal['colour'] is None: print('Calibrate first: python3 run.py calibrate'); return
            m.pump_to(cal['pressure'], 20); s = Sorter(m, cal); shown = [0.]; begin = time.time(); done = [False]
            def tick(now):
                s.flow(now); done[0] = done[0] or s.finished(now)
                if time.time() - shown[0] > 1:
                    shown[0] = time.time(); q = s.stat; print(f"\r{q['good']} good, {q['rejected']} quakers, {s.rate(now):.0f} beans/s, {m.pico.status[0]:.1f} bar   ", end='', flush=True)
                    if q['miss'] > 5 and q['miss'] > .3 * (q['hit'] + q['miss']): print('\nMany puffs miss. Please run: python3 run.py calibrate'); q['miss'] = q['hit'] = 0
            while not done[0]: C.run(m, s, .5, tick)
            m.pico.tell('X'); q = s.stat; n = q['good'] + q['rejected']; sec = time.time() - begin       # trays, light and compressor off
            print(f"\n\nDONE. No beans for 10 seconds.\n{n} beans, about {n * .13:.0f} g, in {sec // 60:.0f} min {sec % 60:.0f} s\n{q['rejected']} quakers taken out ({100 * q['rejected'] / max(1, n):.1f} %)")
    except C.Problem as e: print('\nSTOPPED:', e)
    finally: m.stop()
if __name__ == '__main__': main(sys.argv[1] if len(sys.argv) > 1 else 'virtual')
