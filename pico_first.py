#!/usr/bin/env python3
"""Puts MicroPython and the RAUS program on a new Pico, over the USB cable. install.sh uses it.

python3 pico_first.py <address of the MicroPython file> <its sha256>

A Pico that already runs the RAUS program is left alone: the machine keeps that one up to date by itself.
"""
import base64
import glob
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DRIVE = '/dev/disk/by-label/RPI-RP2'   # an empty Pico shows up as a USB drive with this name
FILES = ('app.py', 'main.py')          # main.py last: only then the program starts by itself
PIECE = 384                            # bytes of a file that go to the Pico in one command


class Trouble(Exception):
    """Something that the person at the Pi can put right. The text says what."""


def ports():
    """The serial ports that could be a Pico with MicroPython."""
    return glob.glob('/dev/serial/by-id/*MicroPython*') + glob.glob('/dev/ttyACM*')


def port():
    """The serial port of the Pico."""
    found = ports()
    if not found:
        raise Trouble('The Pico is gone. Check its cable, and start once more.')
    return found[0]


class Repl:
    """Talks to MicroPython directly, before there is any program on the Pico."""

    def __init__(self, port, serial=None):
        if serial is None:
            import serial
        self.port = serial.Serial(port, 115200, timeout=1)
        self.port.write(b'\r\x03\x03')                     # stop whatever runs there
        time.sleep(0.5)
        self.port.read(4096)
        self.port.write(b'\r\x01')                         # raw mode: it runs what it is sent, without echo
        self.until(b'raw REPL; CTRL-B to exit\r\n>')

    def until(self, end, seconds=10):
        """Reads until the answer ends like this."""
        answer = b''
        give_up = time.time() + seconds
        while not answer.endswith(end):
            byte = self.port.read(1)
            answer += byte
            if not byte and time.time() > give_up:
                raise Trouble('The Pico does not answer.')
        return answer

    def do(self, code):
        """Runs this on the Pico. Returns what it printed."""
        self.port.write(code.encode() + b'\x04')
        self.until(b'OK')
        printed = self.until(b'\x04')[:-1]
        error = self.until(b'\x04')[:-1]
        self.until(b'>')
        if error:
            raise Trouble('The Pico says: ' + error.decode(errors='replace').strip().splitlines()[-1])
        return printed.decode(errors='replace').strip()

    def put(self, name, data):
        """Writes a file. It first goes under another name, and is only used when it arrived whole."""
        self.do(f"import binascii,hashlib,os\nf=open('{name}.new','wb')")
        for start in range(0, len(data), PIECE):
            self.do(f"f.write(binascii.a2b_base64('{base64.b64encode(data[start:start + PIECE]).decode()}'))")
        self.do('f.close()')
        stored = self.do(f"h=hashlib.sha256()\nf=open('{name}.new','rb')\nwhile True:\n b=f.read(512)\n if not b:break\n h.update(b)\n"
                         "f.close()\nprint(binascii.hexlify(h.digest()).decode())")
        if stored != hashlib.sha256(data).hexdigest():
            raise Trouble('The Pico did not store the program correctly.')
        self.do(f"try:\n os.remove('{name}')\nexcept OSError:\n pass\nos.rename('{name}.new','{name}')")

    def restart(self):
        self.port.write(b'import machine\nmachine.reset()\x04')
        time.sleep(0.3)
        self.port.close()


def ours(port, serial=None):
    """Is the RAUS program already running there?"""
    if serial is None:
        import serial
    line = serial.Serial(port, 115200, timeout=1)
    try:
        line.write(b'\nI\n')
        give_up = time.time() + 3
        while time.time() < give_up:
            if line.readline().startswith(b'I '):
                return True
    finally:
        line.close()
    return False


def program(port, serial=None):
    """Puts the RAUS program on a Pico that has MicroPython."""
    repl = Repl(port, serial)
    for name in FILES:
        with open(os.path.join(HERE, 'pico', name), 'rb') as f:
            repl.put(name, f.read().replace(b'\r\n', b'\n'))
    repl.restart()


def micropython(address, sha256):
    """Loads MicroPython from the internet and copies it onto the empty Pico."""
    print('  Loading MicroPython', flush=True)
    firmware = urllib.request.urlopen(address, timeout=60).read()
    if hashlib.sha256(firmware).hexdigest() != sha256:
        raise Trouble('The MicroPython file is not the expected one. Nothing was written.')
    folder = tempfile.mkdtemp()
    if subprocess.run(['sudo', 'mount', '-o', f'uid={os.getuid()}', DRIVE, folder]).returncode:
        shutil.rmtree(folder, ignore_errors=True)
        raise Trouble('The Pico could not be opened as a USB drive. Pull its cable, hold BOOTSEL, plug it in again, and start once more.')
    try:
        with open(os.path.join(folder, 'raus.uf2'), 'wb') as f:
            f.write(firmware)
        os.sync()
    finally:
        subprocess.run(['sudo', 'umount', folder], stderr=subprocess.DEVNULL)
        shutil.rmtree(folder, ignore_errors=True)


def wait(found, seconds):
    """Waits until found() gives something, and returns it. None after `seconds`."""
    give_up = time.time() + seconds
    while time.time() < give_up:
        answer = found()
        if answer:
            return answer
        time.sleep(0.5)


def main(address, sha256):
    if ports():
        time.sleep(1)
        if ours(port()):
            print('  The Pico already has the RAUS program.')
            return
    elif not os.path.exists(DRIVE):
        print('  1. Pull the USB cable of the Pico out of the Pi.\n'
              '  2. Hold the white BOOTSEL button on the Pico, plug the cable in again, then let go.\n'
              '  Waiting for the Pico. Press Ctrl and C to do this later.', flush=True)
        if not wait(lambda: os.path.exists(DRIVE) or ports(), 300):
            raise Trouble('No Pico was found.')
    if os.path.exists(DRIVE):
        micropython(address, sha256)
        print('  The Pico starts again', flush=True)
        if not wait(ports, 40):
            raise Trouble('The Pico did not come back. Pull its cable, plug it in again, and start once more.')
        time.sleep(2)
    print('  Loading the RAUS program', flush=True)
    program(port())
    if not wait(ports, 30):
        raise Trouble('The Pico did not come back.')
    time.sleep(3)
    if not ours(port()):
        raise Trouble('The program on the Pico does not answer.')
    print('  The Pico is ready.')


if __name__ == '__main__':
    try:
        main(*sys.argv[1:3])
    except KeyboardInterrupt:
        sys.exit('\n  Skipped.')
    except (Trouble, OSError, subprocess.CalledProcessError) as problem:
        sys.exit(f'  {problem}')
