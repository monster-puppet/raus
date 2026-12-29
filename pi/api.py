#!/usr/bin/env python3
"""The connection program: logins, rights, queue, log, and the connections to other services. Runs next to web.py.

python3 api.py            on the Pi
python3 api.py virtual    with the pretend machine (web.py virtual starts it by itself)

Phones and apps at home: https://<name of the Pi>.local:8643    The touchscreen reaches it through web.py.
All of it is in the folder raus; raus/__init__.py says what is where.
"""
import asyncio
import os
import sys

from raus.program import Program
from where import data_folder


def main():
    virtual = 'virtual' in sys.argv
    folder = data_folder(virtual)
    os.makedirs(folder, exist_ok=True)
    if os.name != 'nt':
        os.chmod(folder, 0o700)                            # the keys are in it: only for the owner of the Pi
    try:
        asyncio.run(Program(folder, virtual).run())
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
