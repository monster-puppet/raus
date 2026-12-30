#!/usr/bin/env python3
"""The sorting program with its control page.

python3 web.py            on the Pi, together with api.py
python3 web.py virtual    a pretend machine, to try everything on any PC: http://localhost:8642

Normally launch.py, one folder up, starts both programs.
"""
import os
import signal
import subprocess
import sys

from where import HERE, PORT


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else ''
    if what == 'install':
        sys.exit('Use launch.py install, one folder up.')
    virtual = what == 'virtual'
    sys.setswitchinterval(0.001)                           # the page must never make a puff late
    from control.control import Control
    from control.server import serve
    from system.screen import real_touch
    control = Control(virtual)
    server = serve(control)
    control.screen.resume()
    if not virtual:
        real_touch()
    print(f'Open http://localhost:{PORT}' + (' (pretend machine)' if virtual else ' on this screen'), flush=True)
    api = None
    if virtual and '--alone' not in sys.argv:              # without the launcher: the connection program comes along
        api = subprocess.Popen([sys.executable, os.path.join(HERE, 'api.py'), 'virtual'])

    def end(*_):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)      # asked once is enough: the tidying up is not broken off
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, end)                     # when the program is ended, everything that moves stops first
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if api:
            api.terminate()
        control.stop()
        control.eye.close()
        if control.thread:
            control.thread.join(6)


if __name__ == '__main__':
    main()
