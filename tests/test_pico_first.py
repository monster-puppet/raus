"""Loads the program onto a pretend Pico that understands MicroPython's raw REPL. python tests/test_pico_first.py"""
import builtins
import contextlib
import io
import os
import shutil
import sys
import tempfile
import types

from helper import TOP, Checks

sys.path.insert(0, TOP)
import pico_first

ok = Checks()
FOLDER = tempfile.mkdtemp()            # the files on the pretend Pico
restarts = []


class Pico:
    """Runs what it is sent, in its own folder."""
    spoil = False                      # it forgets to write: a Pico with a damaged memory

    def __init__(self, *args, **more):
        self.out = b''
        self.typed = b''
        self.raw = False
        self.names = {'open': lambda name, mode='r': builtins.open(os.path.join(FOLDER, name), mode)}

    def write(self, data):
        for byte in data:
            byte = bytes([byte])
            if byte == b'\x03':
                self.out += b'\r\n>>> '
            elif byte == b'\x01':
                self.raw = True
                self.typed = b''
                self.out += b'raw REPL; CTRL-B to exit\r\n>'
            elif byte == b'\x04' and self.raw:
                self.run(self.typed.decode())
                self.typed = b''
            else:
                self.typed += byte

    def run(self, code):
        if 'machine.reset' in code:
            restarts.append(1)
            return
        printed = io.StringIO()
        error = b''
        files = types.SimpleNamespace(remove=lambda name: os.remove(os.path.join(FOLDER, name)),
                                      rename=lambda old, new: os.replace(os.path.join(FOLDER, old), os.path.join(FOLDER, new)))
        if self.spoil and 'f.write' in code:
            code = 'pass'
        try:
            with contextlib.redirect_stdout(printed):
                exec(code.replace(',os', ''), dict(self.names, os=files) if 'os' not in self.names else self.names, self.names)
                self.names['os'] = files
        except Exception as problem:
            error = f'Traceback\r\n{type(problem).__name__}: {problem}\r\n'.encode()
        self.out += b'OK' + printed.getvalue().encode() + b'\x04' + error + b'\x04>'

    def read(self, count):
        answer, self.out = self.out[:count], self.out[count:]
        return answer

    def close(self):
        pass


def same(name):
    """Is this file on the Pico what the software holds?"""
    with open(os.path.join(FOLDER, name), 'rb') as f:
        there = f.read()
    with open(os.path.join(pico_first.HERE, 'pico', name), 'rb') as f:
        return there == f.read().replace(b'\r\n', b'\n')


serial = types.SimpleNamespace(Serial=Pico)
pico_first.program('x', serial)
ok('both files arrive complete', same('app.py') and same('main.py'), os.listdir(FOLDER))
ok('nothing half-finished stays', sorted(os.listdir(FOLDER)) == ['app.py', 'main.py'], os.listdir(FOLDER))
ok('Pico starts again', restarts == [1])
pico_first.program('x', serial)
ok('can be done twice', same('app.py'))
Pico.spoil = True
try:
    pico_first.program('x', serial)
    ok('badly stored program is noticed', False)
except pico_first.Trouble as trouble:
    ok('badly stored program is noticed', 'correctly' in str(trouble), trouble)
ok('and the good one stays', same('app.py') and same('main.py'))


def says(line):
    """A serial port on which this line comes back."""
    return types.SimpleNamespace(Serial=lambda *args, **more: types.SimpleNamespace(write=lambda data: None, readline=lambda: line, close=lambda: None))


ok('knows its own program', pico_first.ours('x', says(b'I abcdef\r\n')))
ok('and a foreign one', not pico_first.ours('x', says(b'hello\r\n')))
pico_first.ports = lambda: ['/dev/first', '/dev/second']
ok('takes the first port', pico_first.port() == '/dev/first')
pico_first.ports = lambda: []
try:
    pico_first.port()
    ok('a Pico that is gone is said plainly', False)
except pico_first.Trouble as trouble:
    ok('a Pico that is gone is said plainly', 'gone' in str(trouble), trouble)
shutil.rmtree(FOLDER, ignore_errors=True)
ok.end()
