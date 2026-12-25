#!/usr/bin/env python3
"""Puts MicroPython and the RAUS program on a new Pico, over the USB cable. install.sh uses it.
python3 pico_first.py <address of the MicroPython file> <its sha256>"""
import base64, glob, hashlib, os, shutil, subprocess, sys, tempfile, time, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); LABEL = '/dev/disk/by-label/RPI-RP2'
class Trouble(Exception): pass
def ports(): return glob.glob('/dev/serial/by-id/*MicroPython*') + glob.glob('/dev/ttyACM*')
class Repl:
    """talks to MicroPython directly, before there is any program on the Pico"""
    def __init__(s, port, serial=None):
        if serial is None: import serial
        s.p = serial.Serial(port, 115200, timeout=1); s.p.write(b'\r\x03\x03'); time.sleep(.5); s.p.read(4096); s.p.write(b'\r\x01'); s.until(b'raw REPL; CTRL-B to exit\r\n>')
    def until(s, end, sec=10):
        b = b''; t = time.time() + sec
        while not b.endswith(end):
            c = s.p.read(1); b += c
            if not c and time.time() > t: raise Trouble('The Pico does not answer.')
        return b
    def do(s, code):
        s.p.write(code.encode() + b'\x04'); s.until(b'OK'); out = s.until(b'\x04')[:-1]; err = s.until(b'\x04')[:-1]; s.until(b'>')
        if err: raise Trouble('The Pico says: ' + err.decode(errors='replace').strip().splitlines()[-1])
        return out.decode(errors='replace').strip()
    def put(s, name, data):
        s.do(f"import binascii,hashlib,os\nf=open('{name}.new','wb')")
        for i in range(0, len(data), 384): s.do(f"f.write(binascii.a2b_base64('{base64.b64encode(data[i:i + 384]).decode()}'))")
        s.do('f.close()'); got = s.do(f"h=hashlib.sha256()\nf=open('{name}.new','rb')\nwhile True:\n b=f.read(512)\n if not b:break\n h.update(b)\nf.close()\nprint(binascii.hexlify(h.digest()).decode())")
        if got != hashlib.sha256(data).hexdigest(): raise Trouble('The Pico did not store the program correctly.')
        s.do(f"try:\n os.remove('{name}')\nexcept OSError:\n pass\nos.rename('{name}.new','{name}')")
    def restart(s): s.p.write(b'import machine\nmachine.reset()\x04'); time.sleep(.3); s.p.close()
def ours(port, serial=None):
    """is the RAUS program already running there? Then the machine keeps it up to date by itself"""
    if serial is None: import serial
    p = serial.Serial(port, 115200, timeout=1)
    try:
        p.write(b'\nI\n'); t = time.time() + 3
        while time.time() < t:
            if p.readline().startswith(b'I '): return True
    finally: p.close()
    return False
def program(port, serial=None):
    r = Repl(port, serial)
    for n in ('app.py', 'main.py'):                        # main.py last: only then it starts by itself
        with open(os.path.join(HERE, 'pico', n), 'rb') as f: r.put(n, f.read().replace(b'\r\n', b'\n'))
    r.restart()
def micropython(url, sha):
    print('  Loading MicroPython', flush=True); b = urllib.request.urlopen(url, timeout=60).read()
    if hashlib.sha256(b).hexdigest() != sha: raise Trouble('The MicroPython file is not the expected one. Nothing was written.')
    d = tempfile.mkdtemp(); subprocess.run(['sudo', 'mount', '-o', f'uid={os.getuid()}', LABEL, d], check=True)
    try:
        with open(os.path.join(d, 'raus.uf2'), 'wb') as f: f.write(b)
        os.sync()
    finally: subprocess.run(['sudo', 'umount', d], stderr=subprocess.DEVNULL); shutil.rmtree(d, ignore_errors=True)
def wait(f, sec):
    t = time.time() + sec
    while time.time() < t:
        x = f()
        if x: return x
        time.sleep(.5)
def main(url, sha):
    if ports():
        time.sleep(1)
        if ours(ports()[0]): print('  The Pico already has the RAUS program.'); return
    elif not os.path.exists(LABEL):
        print('  1. Pull the USB cable of the Pico out of the Pi.\n  2. Hold the white BOOTSEL button on the Pico, plug the cable in again, then let go.\n  Waiting for the Pico. Press Ctrl and C to do this later.', flush=True)
        if not wait(lambda: os.path.exists(LABEL) or ports(), 300): raise Trouble('No Pico was found.')
    if os.path.exists(LABEL):
        micropython(url, sha); print('  The Pico starts again', flush=True)
        if not wait(ports, 40): raise Trouble('The Pico did not come back. Pull its cable, plug it in again, and start once more.')
        time.sleep(2)
    print('  Loading the RAUS program', flush=True); program(ports()[0])
    if not wait(ports, 30): raise Trouble('The Pico did not come back.')
    time.sleep(3)
    if not ours(ports()[0]): raise Trouble('The program on the Pico does not answer.')
    print('  The Pico is ready.')
if __name__ == '__main__':
    try: main(*sys.argv[1:3])
    except KeyboardInterrupt: sys.exit('\n  Skipped.')
    except (Trouble, OSError, subprocess.CalledProcessError) as e: sys.exit(f'  {e}')
