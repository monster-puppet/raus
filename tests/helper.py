"""What all tests share: counting what is right, waiting for something, and finding the software.

Every test is a program of its own: python tests/test_web.py. It prints one line per check,
"ok" or "BAD", then how many were right, and ends with an error if one was not.
"""
import os
import sys
import time

TOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))      # the folder of the whole software
PI = os.path.join(TOP, 'pi')                                             # the programs of the Raspberry Pi
if PI not in sys.path:
    sys.path.insert(0, PI)


class Checks:
    """ok = Checks(); ok('what should be true', is_it, 'shown if it is not'); at the very end ok.end()."""

    def __init__(self):
        self.count = 0
        self.bad = []

    def __call__(self, what, right, more=''):
        self.count += 1
        print('ok ' if right else 'BAD', what, '' if right else more, flush=True)
        if not right:
            self.bad.append(what)
        return bool(right)

    def end(self, at_once=False):
        """at_once: for a test that leaves threads behind which cannot be stopped."""
        print(f'\n{self.count - len(self.bad)} of {self.count} right', flush=True)
        for what in self.bad:
            print('BAD:', what, flush=True)
        if at_once:
            os._exit(bool(self.bad))
        sys.exit(bool(self.bad))


def until(condition, seconds=8.0, pause=0.02):
    """Waits until condition() gives something true, and returns it. After `seconds` it gives up and returns the last answer."""
    end = time.time() + seconds
    while time.time() < end:
        answer = condition()
        if answer:
            return answer
        time.sleep(pause)
    return condition()
