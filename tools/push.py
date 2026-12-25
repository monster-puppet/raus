#!/usr/bin/env python3
"""Puts the software of this folder directly on a machine, without GitHub. For trying things out.
python3 tools/push.py pi@raspberrypi.local     over SSH. The folder raus must be in the home folder there
python3 tools/push.py here                     to the pretend machine on this PC (started with launch.py virtual)
Only who can log in over SSH can do this. The machine tests the new version and goes back if it does not work."""
import os, re, subprocess, sys, time
from package import pack, version, TOP
if len(sys.argv) != 2: sys.exit(__doc__)
to = sys.argv[1]; a, b, c = map(int, version().split('.')); v = f'{a}.{b}.{c + 1}-dev{int(time.time())}'            # between this version and the next release
z = pack(v); print('Sending', v, f'{len(z) / 1000:.0f} kB')
if to == 'here': cmd = [sys.executable, os.path.join(TOP, 'launch.py'), 'virtual', 'take']
elif re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.@-]*', to): cmd = ['ssh', '-o', 'BatchMode=yes', to, 'python3 raus/launch.py take']
else: sys.exit('This is not the name of a machine.')
sys.exit(subprocess.run(cmd, input=z).returncode)
