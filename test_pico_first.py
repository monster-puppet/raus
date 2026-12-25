"""Loads the program onto a pretend Pico that understands MicroPython's raw REPL. python test_pico_first.py"""
import builtins, contextlib, hashlib, io, os, shutil, sys, tempfile, types
import pico_first as F
bad = []; n = 0
def ok(what, x, more=''):
    global n; n += 1; print('ok ' if x else 'BAD', what, more if not x else '')
    if not x: bad.append(what)
D = tempfile.mkdtemp(); RESET = []
class Pico:
    """runs what it is sent, in its own folder"""
    spoil = False
    def __init__(s, *a, **k): s.out = b''; s.buf = b''; s.raw = False; s.g = {'open': lambda f, m='r': builtins.open(os.path.join(D, f), m)}
    def write(s, b):
        for c in b:
            c = bytes([c])
            if c == b'\x03': s.out += b'\r\n>>> '
            elif c == b'\x01': s.raw = True; s.buf = b''; s.out += b'raw REPL; CTRL-B to exit\r\n>'
            elif c == b'\x04' and s.raw: s.run(s.buf.decode()); s.buf = b''
            else: s.buf += c
    def run(s, code):
        if 'machine.reset' in code: RESET.append(1); return
        o = io.StringIO(); e = b''; fake = types.SimpleNamespace(remove=lambda f: os.remove(os.path.join(D, f)), rename=lambda a, b: os.replace(os.path.join(D, a), os.path.join(D, b)))
        if s.spoil and 'f.write' in code: code = 'pass'
        try:
            with contextlib.redirect_stdout(o): exec(code.replace(',os', ''), dict(s.g, os=fake) if 'os' not in s.g else s.g, s.g); s.g['os'] = fake
        except Exception as x: e = f'Traceback\r\n{type(x).__name__}: {x}\r\n'.encode()
        s.out += b'OK' + o.getvalue().encode() + b'\x04' + e + b'\x04>'
    def read(s, k): r, s.out = s.out[:k], s.out[k:]; return r
    def close(s): pass
ser = types.SimpleNamespace(Serial=Pico); F.program('x', ser); same = lambda n: open(os.path.join(D, n), 'rb').read() == open(os.path.join(F.HERE, 'pico', n), 'rb').read().replace(b'\r\n', b'\n')
ok('both files arrive complete', same('app.py') and same('main.py'), os.listdir(D)); ok('nothing half-finished stays', sorted(os.listdir(D)) == ['app.py', 'main.py'], os.listdir(D)); ok('Pico starts again', RESET == [1])
F.program('x', ser); ok('can be done twice', same('app.py')); Pico.spoil = True
try: F.program('x', ser); ok('badly stored program is noticed', False)
except F.Trouble as e: ok('badly stored program is noticed', 'correctly' in str(e), e)
ok('and the good one stays', same('app.py') and same('main.py'))
class Says:
    def __init__(s, l): s.l = l
    def __call__(s, *a, **k): return types.SimpleNamespace(write=lambda b: None, readline=lambda: s.l, close=lambda: None)
ok('knows its own program', F.ours('x', types.SimpleNamespace(Serial=Says(b'I abcdef\r\n')))); ok('and a foreign one', not F.ours('x', types.SimpleNamespace(Serial=Says(b'hello\r\n'))))
shutil.rmtree(D, ignore_errors=True); print(f'\n{n - len(bad)} of {n} right'); sys.exit(bool(bad))
