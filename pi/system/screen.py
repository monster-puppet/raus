"""Turns the touchscreen really off.

The page is black anyway; this also switches off the light behind it, where the Pi can do that.
It only does so if it can feel a touch by itself: a screen that nobody can wake up would be
worse than one that glows.
"""
import glob
import os
import select
import subprocess
import threading
import time


class Screen:
    # two ways to switch a screen off and on again: under Wayland and under X
    WAYS = ((('wlopm', '--off', '*'), ('wlopm', '--on', '*')),
            (('xset', 'dpms', 'force', 'off'), ('xset', 'dpms', 'force', 'on')))

    def __init__(self, virtual=False):
        self.virtual = virtual
        self.dark = False
        self.inputs = '/dev/input/event*'      # where Linux reports touches
        self._way = None                       # the way that worked for switching off
        self._lock = threading.Lock()

    @staticmethod
    def _run(command):
        try:
            return subprocess.run(list(command), capture_output=True, timeout=5).returncode == 0
        except Exception:
            return False

    def off(self):
        with self._lock:
            if self.dark:
                return
            self.dark = True
        if self.virtual:
            return
        touches = []
        for path in glob.glob(self.inputs):
            try:
                touches.append(os.open(path, os.O_RDONLY | os.O_NONBLOCK))
            except OSError:
                pass
        if not touches:
            return
        way = next((way for way in self.WAYS if self._run(way[0])), None)
        with self._lock:
            still_dark = self.dark
            if still_dark:
                self._way = way
        if still_dark:
            threading.Thread(target=self._feel, args=(touches,), daemon=True).start()
            return
        if way:                                            # somebody wanted it on while it was going off
            self._run(way[1])
        for touch in touches:
            os.close(touch)

    def _feel(self, touches):
        """Waits for a touch, then switches the screen on again."""
        time.sleep(0.5)                                    # the touch that switched it off does not count
        for touch in touches:
            try:
                while os.read(touch, 4096):
                    pass
            except OSError:
                pass
        while self.dark and not select.select(touches, [], [], 0.5)[0]:
            pass
        self.on()
        for touch in touches:
            os.close(touch)

    def on(self):
        with self._lock:
            if not self.dark:
                return
            self.dark = False
        if self._way:
            self._run(self._way[1])
            self._way = None
