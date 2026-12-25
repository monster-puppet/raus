# RAUS, Raspberry Pi Pico (MicroPython). The starter: save it on the Pico as main.py, and app.py next to it.
# It never changes. A new app.py is on trial until the Pi has talked to it. If it does not work, the old one comes back.
import os, machine
def there(f):
    try: os.stat(f); return True
    except OSError: return False
def back():
    if there('old.py'):
        if there('app.py'): os.remove('app.py')
        os.rename('old.py', 'app.py')
    if there('trial'): os.remove('trial')
if not there('app.py') and there('old.py'): back()          # the power went off while the files were changed
if there('trial'):
    with open('trial') as f: n = len(f.read())
    if n >= 2: back()
    else:
        with open('trial', 'a') as f: f.write('x')
try:
    import app
    app.main()
except Exception as e:
    print('E', repr(e))
    for p in (2, 3, 4, 5, 6, 7, 8, 10): machine.Pin(p, machine.Pin.OUT, value=0)       # valves, trays, light and compressor off
    machine.reset()
