"""The cameras for whoever looks at the Cameras page, and the air pressure for whoever looks at the page Debug.

They go on with the first picture that is asked for, and off when nobody looks any more.
This is no job: sorting, updates and standby never wait for it.
"""
import copy
import threading
import time


class Eye:
    LOOKS_AWAY_AFTER = 5               # seconds without a picture being asked for
    BRIGHT_AFTER = 1.5                 # seconds without a normal picture being asked for before the cameras change to bright ones
    WAIT_AFTER_ERROR = 4               # seconds before the cameras are tried again

    def __init__(self, control):
        self.control = control
        self.machine = None
        self.error = None
        self._thread = None
        self.asked = 0.0               # when a picture was last asked for
        self._asked_air = 0.0          # when the air pressure was last asked for. The Pico alone is enough for that
        self._asked_normal = 0.0       # when a normal one was last asked for
        self._failed = 0.0
        self._quit = False

    def want(self, bright=False):
        """Somebody wants a picture: switch the cameras on, unless a job has them or is about to.
        bright: with a long exposure, for the page Debug. Whoever wants the normal pictures comes first."""
        self.asked = time.time()
        if not bright:
            self._asked_normal = self.asked
        self._open()

    def want_air(self):
        """Somebody wants to know the air pressure. It is then in what the machine shows."""
        self._asked_air = time.time()
        self._open()

    def _wants_pictures(self):
        return time.time() - self.asked < self.LOOKS_AWAY_AFTER

    def _open(self):
        control = self.control
        with control.lock:                                 # never while a job runs or begins
            running = self._thread and self._thread.is_alive()
            if control.busy() or control.leaving or running or time.time() - self._failed < self.WAIT_AFTER_ERROR:
                return
            self._quit = False
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def _run(self):
        self.error = None                                  # what went wrong last time may be right by now
        try:
            if not self._wants_pictures():
                self.machine = self.control.make_pico()
                while not self._quit and time.time() - self._asked_air < self.LOOKS_AWAY_AFTER and not self._wants_pictures():
                    if self.machine.pico.error:
                        raise RuntimeError(self.machine.pico.error)
                    time.sleep(0.1)
                return                                     # who wants pictures asks again in a moment
            machine = self.machine = self.control.make_machine(copy.deepcopy(self.control.cal))
            while not self._quit and self._wants_pictures():
                bright = time.time() - self._asked_normal > self.BRIGHT_AFTER
                if bright != machine.bright:
                    machine.show_bright(bright)
                for _ in machine.frames(0.2):
                    pass
        except Exception as error:
            if not self._quit:
                self.error = str(error) or type(error).__name__
                self._failed = time.time()
        finally:
            machine, self.machine = self.machine, None
            try:
                if machine:
                    machine.stop()
            except Exception as error:
                self.error = str(error)
                self._failed = time.time()

    def close(self):
        """Lets go of the cameras, and waits until that is done."""
        self._quit = True
        if self._thread:
            self._thread.join(10)
