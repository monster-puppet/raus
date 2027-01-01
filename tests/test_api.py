"""Tests the whole chain on this PC: pretend machine + connection program + example service, each as its own program.

python tests/test_api.py

It works on a copy of the folder pi, with ports and data of its own, so it can run next to a
pretend machine that is in use and next to the other tests.
"""
import asyncio
import base64
import concurrent.futures
import datetime
import io
import json
import os
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import zipfile

import aiohttp
import cv2
import numpy as np
from cryptography import x509

from helper import PI, TOP, Checks

import system
from raus.keys import Code, pin, proof
from raus.link import address, read_json
from raus.rules import No
from raus.watch import sweep

PORTS = (19642, 19643, 19644)                              # control page, door at home, inner door
SERVICE_PORT = 19700
FOLDER = tempfile.mkdtemp(prefix='raus_test_')
COPY = os.path.join(FOLDER, 'pi')
DATA = os.path.join(FOLDER, 'data')
shutil.copytree(PI, COPY, ignore=shutil.ignore_patterns('__pycache__'))

ENV = dict(os.environ, RAUS_DATA=DATA, RAUS_PORTS=','.join(map(str, PORTS)), RAUS_NET_PORT='19645', RAUS_SIGN_PORT='19080')
for name in ('RAUS_LAUNCH', 'RAUS_UPDATE_URL', 'RAUS_UPDATE_KEY', 'RAUS_ADDRESS'):
    ENV.pop(name, None)                                    # the programs must not look at the settings of a real machine

LOCAL = f'http://127.0.0.1:{PORTS[0]}'                     # the control page, as the touchscreen sees it
HOME = f'https://127.0.0.1:{PORTS[1]}'                     # the door for phones and apps at home
INNER = f'http://127.0.0.1:{PORTS[2]}'                     # the inner door of the connection program
SERVICE = f'http://localhost:{SERVICE_PORT}'               # the example service, as if it were on the internet
ALL = ['status.read', 'results.read', 'pictures.read', 'health.read', 'run.start', 'run.stop', 'queue.write', 'profiles.write']

ANY_CERTIFICATE = ssl.create_default_context()             # the machine makes its own certificate
ANY_CERTIFICATE.check_hostname = False
ANY_CERTIFICATE.verify_mode = ssl.CERT_NONE

# The files for browsers are marked in the copy, to see that they are handed out from the folder page.
MARK = b'\n<!-- from the folder page -->\n'
for name in ('index.html', 'connect.html'):
    with open(os.path.join(COPY, 'page', name), 'ab') as f:
        f.write(MARK)
STYLE = b'body { color: #111 }\n'
SCRIPT = b'const answer = 42\n'
with open(os.path.join(COPY, 'page', 'test_style.css'), 'wb') as f:
    f.write(STYLE)
with open(os.path.join(COPY, 'page', 'test-script.js'), 'wb') as f:
    f.write(SCRIPT)

ok = Checks()
running = {}


# ---- small parts by themselves
class Pieces:
    """An answer that arrives in pieces. None as a piece: from here on nothing comes any more, and it does not end either."""

    def __init__(self, *pieces):
        self.pieces = list(pieces)

    async def read(self, most):
        piece = self.pieces.pop(0)
        if piece is None:
            await asyncio.sleep(3600)
        return piece[:most]


async def said(*pieces, most=100):
    try:
        return await asyncio.wait_for(read_json(Pieces(*pieces), most), 2)
    except ValueError:
        return 'no sense'
    except asyncio.TimeoutError:
        return 'no end'


ok('an answer in one piece', asyncio.run(said(b'{"a": 1}', b'')) == dict(a=1))
ok('an answer in pieces', asyncio.run(said(b'{"a":', b' [1, ', b'2]}', b'')) == dict(a=[1, 2]))
ok('an answer that is whole but never ends', asyncio.run(said(b'{"a": 1}', None)) == dict(a=1))
ok('an answer that is cut off', asyncio.run(said(b'{"a": ', b'')) == 'no sense')
ok('an answer that is too long', asyncio.run(said(b'[' + b'1, ' * 60, b'1]', b'')) == 'no sense')

code = Code()
alive = code.alive


def alive_slowly():
    """Many attempts get to this point before the first one is counted."""
    answer = alive()
    time.sleep(0.05)
    return answer


code.alive = alive_slowly
with concurrent.futures.ThreadPoolExecutor(20) as pool:
    guesses = list(pool.map(lambda _: code.right('WRONG-CODE'), range(20)))
ok('a code has five attempts, also when twenty come at the same moment', code.tries == 0 and not any(guesses), code.tries)

there = os.path.join(FOLDER, 'sweep')
os.makedirs(os.path.join(there, 'pictures', 'old'))
os.makedirs(os.path.join(there, 'pictures', 'new'))
os.utime(os.path.join(there, 'pictures', 'old'), (time.time() - 40 * 86400,) * 2)
listed = os.listdir
os.listdir = lambda folder: listed(folder) + ['gone']      # a folder that somebody else deletes in this moment
try:
    sweep(there, None, 30, 0)
    ok('old pictures go, also when a folder disappears meanwhile', listed(os.path.join(there, 'pictures')) == ['new'])
except OSError as problem:
    ok('old pictures go, also when a folder disappears meanwhile', False, problem)
finally:
    os.listdir = listed


def start(name):
    command = dict(
        sorter=['web.py', 'virtual', '--alone'],
        api=['api.py', 'virtual'],
        service=[os.path.join(TOP, 'example_service', 'service.py'), str(SERVICE_PORT), os.path.join(FOLDER, 'service.json')],
    )[name]
    running[name] = subprocess.Popen([sys.executable, *command], cwd=COPY, env=ENV)


def cut(name):
    """Like pulling the plug."""
    running[name].kill()
    running[name].wait()


def command_id():
    return secrets.token_hex(10)


def soon(seconds=30):
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=seconds)).isoformat()


def page_file(name):
    with open(os.path.join(COPY, 'page', name), 'rb') as f:
        return f.read()


async def eventually(condition, seconds=15):
    """Waits until the coroutine condition() gives something true, and returns it. None if it never does."""
    end = time.time() + seconds
    while time.time() < end:
        try:
            answer = await condition()
            if answer:
                return answer
        except (aiohttp.ClientError, KeyError, TypeError):
            pass
        await asyncio.sleep(0.1)
    return None


async def main():
    async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as http:
        async def ask(method, url, body=None, **more):
            """Returns (status, answer): the answer as an object if it is JSON, else as bytes."""
            async with http.request(method, url, json=body, ssl=ANY_CERTIFICATE if url.startswith('https') else None, **more) as answer:
                content = await answer.read()
                try:
                    return answer.status, json.loads(content)
                except ValueError:
                    return answer.status, content

        async def fetch(url, **headers):
            """Returns (status, headers, bytes)."""
            async with http.get(url, headers=headers, ssl=ANY_CERTIFICATE if url.startswith('https') else None) as answer:
                return answer.status, answer.headers, await answer.read()

        def link(what, body=None):
            """The Connections part of the page, as the touchscreen reaches it."""
            return ask('POST' if body is not None else 'GET', f'{LOCAL}/link/{what}', body)

        async def gate():
            return (await link('state'))[1]['gate']

        async def want():
            async def asked():
                return (await gate())['want']
            return await eventually(asked)

        async def up():
            return (await ask('GET', LOCAL + '/state'))[1]['state'] == 'idle' and 'gate' in (await link('state'))[1]

        def state():
            return ask('GET', LOCAL + '/state')

        async def state_is(word):
            return (await state())[1]['state'] == word

        async def light():
            return 'Light: on' in (await state())[1]['lines']

        async def question():
            return (await state())[1]['question']

        async def lesson():
            return (await state())[1]['lesson']

        start('sorter')
        start('api')
        start('service')
        ok('all three programs start', await eventually(up, 20))

        # ---- home: an app
        info = (await ask('GET', HOME + '/v1/pair'))[1]
        ok('pairing is closed until somebody taps Connect', info['open'] is False)
        ok('no pairing without a code on the screen', (await ask('POST', HOME + '/v1/pair', dict(name='x', rights=[], proof='00')))[0] == 403)

        async def app(name, rights, give=None):
            """Connects an app at home. Returns its Authorization header and its id."""
            given = rights if give is None else give
            await link('open', {})
            code = (await gate())['code']
            info = (await ask('GET', HOME + '/v1/pair'))[1]
            status, answer = await ask('POST', HOME + '/v1/pair', dict(name=name, rights=rights, proof=proof(code, info['salt'], info['fingerprint'])))
            ok(f'{name}: right code', status == 200, (status, answer))
            status, waiting = await ask('POST', HOME + '/v1/pair/wait', dict(ticket=answer['ticket']))
            ok('not in before it is approved', waiting == dict(state='waiting'), waiting)
            await link('approve', dict(id=(await want())['id'], rights=given))
            approved = (await ask('POST', HOME + '/v1/pair/wait', dict(ticket=answer['ticket'])))[1]
            ok('approved', approved['state'] == 'approved' and approved['rights'] == sorted(given), approved)
            ok('the key is handed out once', (await ask('POST', HOME + '/v1/pair/wait', dict(ticket=answer['ticket'])))[1]['state'] == 'declined')
            return {'Authorization': 'Bearer ' + approved['key']}, approved['client']

        certificate = x509.load_pem_x509_certificate(ssl.get_server_certificate(('127.0.0.1', PORTS[1])).encode())
        ok('fingerprint belongs to the certificate', pin(certificate) == info['fingerprint'])
        fingerprint = info['fingerprint']
        await link('open', {})
        code = (await gate())['code']
        info = (await ask('GET', HOME + '/v1/pair'))[1]
        fake = await ask('POST', HOME + '/v1/pair', dict(name='x', rights=[], proof=proof(code, info['salt'], 'f' * 64)))
        ok('code sent through a fake machine is refused', fake[1]['error']['code'] == 'wrong_code')
        for _ in range(4):
            await asyncio.sleep(0.35)
            await ask('POST', HOME + '/v1/pair', dict(name='x', rights=[], proof='0' * 64))
        right = await ask('POST', HOME + '/v1/pair', dict(name='x', rights=[], proof=proof(code, info['salt'], info['fingerprint'])))
        ok('after 5 wrong codes even the right one is refused', right[0] == 403)
        odd = await ask('POST', HOME + '/v1/pair', dict(name='x', rights=[['status.read']], proof='00'))
        ok('rights that are not names of rights are refused', odd[0] == 400 and odd[1]['error']['code'] == 'invalid', odd)
        await asyncio.sleep(3)
        reader, reader_id = await app('Reader', ['status.read', 'run.start', 'profiles.write'], ['status.read'])

        def v1(method, path, body=None, key=reader):
            return ask(method, f'{HOME}/v1/{path}', body, headers=key)

        ok('owner can give fewer rights than asked', (await v1('GET', 'machine'))[1]['rights'] == ['status.read'])
        wrong_key = {'Authorization': 'Bearer ' + reader_id + '.wrong'}
        ok('no key, no entry', (await ask('GET', HOME + '/v1/status'))[0] == 401 and (await v1('GET', 'status', key=wrong_key))[0] == 401)
        for method, path, body in (
                ('POST', 'batches', {}),
                ('POST', 'stop', {}),
                ('POST', 'queue', {}),
                ('PUT', 'profiles/x', dict(name='x', settings={})),
                ('GET', 'batches', None),
                ('GET', 'health', None),
                ('GET', 'batches/x/pictures', None),
                ('POST', 'queue/next', dict(item='x'))):
            answer = await v1(method, path, dict(body, id=command_id()) if body is not None else None)
            ok(f'without the right: {method} {path}', answer[0] == 403 and answer[1]['error']['code'] == 'not_allowed', answer)
        await asyncio.sleep(3)
        full, full_id = await app('Full app', ALL)

        def full_v1(method, path, body=None):
            return v1(method, path, body, full)

        # ---- wrong input
        for what, method, path, body, code in (
                ('no id', 'POST', 'batches', {}, 'invalid'),
                ('unknown field', 'POST', 'batches', dict(id=command_id(), stric=1), 'invalid'),
                ('setting out of range', 'PUT', 'profiles/standard', dict(id=command_id(), settings=dict(strict=9)), 'out_of_range'),
                ('setting is text', 'PUT', 'profiles/standard', dict(id=command_id(), settings=dict(strict='2')), 'invalid'),
                ('setting is true', 'PUT', 'profiles/standard', dict(id=command_id(), settings=dict(strict=True)), 'invalid'),
                ('air pressure from outside', 'PUT', 'profiles/standard', dict(id=command_id(), settings=dict(pressure=2)), 'invalid'),
                ('colour from outside', 'PUT', 'profiles/standard', dict(id=command_id(), colour=dict(limit=1)), 'invalid'),
                ('batch with other beans than exist', 'POST', 'queue', dict(id=command_id(), profile='nope'), 'unknown_profile'),
                ('old address for settings', 'PATCH', 'settings', dict(id=command_id(), pressure=1.6), 'not_found'),
                ('again, only for the owner', 'POST', 'again', dict(id=command_id(), batch='x'), 'not_found'),
                ('unknown profile', 'POST', 'batches', dict(id=command_id(), profile='nope'), 'unknown_profile'),
                ('long name', 'POST', 'queue', dict(id=command_id(), name='x' * 61), 'invalid'),
                ('big metadata', 'POST', 'queue', dict(id=command_id(), metadata=dict(a='x' * 3000)), 'invalid'),
                ('late command', 'POST', 'batches', dict(id=command_id(), expires_at=soon(-2)), 'expired'),
                ('far too early command', 'POST', 'batches', dict(id=command_id(), expires_at=soon(600)), 'out_of_range'),
                ('calibration', 'POST', 'calibrate', dict(id=command_id()), 'not_found'),
                ('odd profile name', 'PUT', 'profiles/..%2f..', dict(id=command_id(), name='x', settings={}), 'invalid')):
            answer = await full_v1(method, path, body)
            expected = (code, 'not_found' if 'odd' in what else code)
            ok('refused: ' + what, answer[0] >= 400 and answer[1]['error']['code'] in expected, answer)
        as_json = {**full, 'Content-Type': 'application/json'}
        async with http.post(HOME + '/v1/queue', data='{"id":"abcdefgh12","settings":{"strict":NaN}}', headers=as_json, ssl=ANY_CERTIFICATE) as answer:
            ok('refused: not a number', answer.status == 400)
        async with http.post(HOME + '/v1/queue', data='x' * 20000, headers=as_json, ssl=ANY_CERTIFICATE) as answer:
            ok('refused: too big', answer.status == 413, answer.status)
        async with http.post(HOME + '/v1/queue', data='[' * 9000, headers=as_json, ssl=ANY_CERTIFICATE) as answer:
            ok('refused: nonsense', answer.status == 400, answer.status)

        # ---- settings and profiles
        answer = await full_v1('PUT', 'profiles/standard', dict(id=command_id(), settings=dict(strict=1, stop_after=5, target_rate=40)))
        ok('change the settings of a profile',
           answer[0] == 200 and answer[1]['settings'] == dict(strict=1, stop_after=5, target_rate=40) and answer[1]['ready'], answer)
        profile_settings = answer[1]['settings']
        answer = await full_v1('PUT', 'profiles/ethiopia', dict(id=command_id(), name='Ethiopia washed'))
        ok('new profile from a service: not ready', answer[0] == 200 and answer[1]['ready'] is False, answer)
        answer = await full_v1('POST', 'batches', dict(id=command_id(), profile='ethiopia'))
        ok('and cannot be sorted before it is taught', answer[1]['error']['code'] == 'profile_not_ready', answer)

        # ---- the guided setup
        ok('a machine that is set up does not start the setup', (await state())[1]['setup'] is None)
        await ask('POST', LOCAL + '/setup', dict(step=2))
        ok('setup can be started again', (await state())[1]['setup'] == 2)
        await ask('POST', LOCAL + '/start', dict(job='check'))
        ok('check finds boards, cameras and light', await eventually(light))
        ok('and shows the cameras', (await ask('GET', LOCAL + '/cam/A'))[1][:2] == b'\xff\xd8')
        await ask('POST', LOCAL + '/stop', {})
        await eventually(lambda: state_is('idle'))
        for door in (LOCAL, HOME):
            async with http.get(door + '/films/paper.mp4', headers={'Range': 'bytes=0-99'}, ssl=ANY_CERTIFICATE if door == HOME else None) as answer:
                piece = await answer.read()
                ok('film in pieces, ' + door[:5], answer.status == 206 and len(piece) == 100 and piece[4:8] == b'ftyp', answer.status)
            ok('no other files as films', (await ask('GET', door + '/films/..%2fweb.py'))[0] in (401, 404))

        # ---- the pages and their files at the door at home
        status, headers, content = await fetch(HOME + '/')
        ok('the page for connecting comes from the folder page', status == 200 and content == page_file('connect.html') and content.endswith(MARK), status)
        ok('and is not kept by the browser', headers.get('Cache-Control') == 'no-store', headers.get('Cache-Control'))
        careful = headers.get('X-Content-Type-Options') == 'nosniff' and headers.get('X-Frame-Options') == 'DENY' \
            and headers.get('Referrer-Policy') == 'no-referrer' and "frame-ancestors 'none'" in headers.get('Content-Security-Policy', '')
        ok('every answer tells the browser to be careful', careful, dict(headers))
        ok('the page for connecting may run the script inside it', "script-src 'self' 'unsafe-inline';" in headers.get('Content-Security-Policy', ''))
        for name in ('inter.woff2', 'wall_bright.jpg', 'wall_dark.jpg', 'ladn.png'):
            status, headers, content = await fetch(f'{HOME}/{name}')
            ok(f'{name} without a login, kept for a week',
               status == 200 and content == page_file(name) and headers.get('Cache-Control') == 'max-age=604800', (status, headers.get('Cache-Control')))
        for name in ('app/raus.png', 'app/ladn.png', 'app/raus.json', 'app/ladn.json'):
            status, headers, content = await fetch(f'{HOME}/{name}')
            ok(f'{name} for the home screen of a phone, without a login', status == 200 and content == page_file(name), status)
        status, headers, content = await fetch(HOME + '/films/paper.mp4')
        ok('a whole film, kept for a day',
           status == 200 and content == page_file('films/paper.mp4') and headers.get('Cache-Control') == 'max-age=86400', (status, headers.get('Cache-Control')))
        for name, content_now, kind in (('test_style.css', STYLE, 'text/css'), ('test-script.js', SCRIPT, 'text/javascript')):
            status, headers, content = await fetch(f'{HOME}/page/{name}')
            ok(f'/page/{name} without a login', status == 200 and content == content_now, (status, content))
            ok('the browser asks every time whether it has changed', headers.get('Cache-Control') == 'no-cache', headers.get('Cache-Control'))
            ok('with the right kind of content', headers.get('Content-Type', '').startswith(kind) and headers.get('X-Content-Type-Options') == 'nosniff',
               headers.get('Content-Type'))
            again = await fetch(f'{HOME}/page/{name}', **{'If-None-Match': headers.get('ETag', '')})
            ok('and is not sent again when it has not', again[0] == 304 and again[2] == b'', again[0])
        missing = await ask('GET', HOME + '/page/nothing.css')
        ok('a file that is not there', missing[0] == 404 and missing[1]['error']['code'] == 'not_found', missing)
        for name in ('index.html', 'connect.html', 'A.js', 'x.css.txt', '..%2fweb.py', '..%2fpage%2ftest_style.css', 'films/paper.mp4'):
            ok(f'/page/{name} is no file for everybody', (await ask('GET', f'{HOME}/page/{name}'))[0] in (401, 404))

        await ask('POST', LOCAL + '/start', dict(job='calibrate'))
        asked = await eventually(question)
        ok('asks for the paper', 'paper' in asked, asked)
        await ask('POST', LOCAL + '/answer', dict(question='something else'))
        ok('an old answer is ignored', (await state())[1]['question'] == asked)
        await ask('POST', LOCAL + '/stop', {})
        await eventually(lambda: state_is('idle'))
        await ask('POST', LOCAL + '/setup', {})
        ok('and left', (await state())[1]['setup'] is None)

        # ---- teaching with photos
        await ask('POST', LOCAL + '/pretend', dict(roast='dark'))
        ok('teach needs a name', (await ask('POST', LOCAL + '/start', dict(job='teach')))[1]['error'] is not None)
        await ask('POST', LOCAL + '/start', dict(job='teach', name='Dark roast'))
        asked = await eventually(question)
        await ask('POST', LOCAL + '/answer', dict(question=asked))
        ok('photos are ready', await eventually(lesson, 60))
        taught = (await ask('GET', LOCAL + '/teach'))[1]
        beans = len(taught['beans'])
        ok('about 300 beans, with pictures', 250 < beans < 400 and sum(taught['pictures']) > 0.9 * beans, (beans, sum(taught['pictures'])))
        ok('sensible suggestion', 0.03 * beans < beans - taught['cut'] < 0.2 * beans, (beans, taught['cut']))
        ok('photo', (await ask('GET', LOCAL + f'/teach/{beans - 1}'))[1][:2] == b'\xff\xd8' and (await ask('GET', LOCAL + '/teach/99999'))[0] == 404)
        ok('a line in the middle is refused', (await ask('POST', LOCAL + '/taught', dict(cut=10)))[1]['error'] is not None)
        ok('save', (await ask('POST', LOCAL + '/taught', dict(cut=taught['cut'])))[1]['error'] is None)
        now = (await state())[1]
        ok('the new profile is chosen', now['profile'] == 'dark-roast' and not now['lesson'], now['profile'])
        ok('saving twice is refused', (await ask('POST', LOCAL + '/taught', dict(cut=taught['cut'])))[1]['error'] is not None)
        await ask('POST', LOCAL + '/profile', dict(id='dark-roast', settings=dict(stop_after=5)))

        # ---- the example service on the internet side
        answer = await link('connect', dict(address='http://example.com'))
        ok('only https outside this PC', answer[0] == 400, answer)
        answer = await link('connect', dict(address=f'http://localhost:{PORTS[0]}'))
        ok('an address that is no service', answer[0] == 502, answer)
        shown = await gate()
        ok('and the screen does not go on waiting for it', shown['kind'] is None and shown['service'] is None and shown['code'] is None, shown)
        for bad in ('https://a@b.com', 'https://b.com/x', 'ftp://b.com', 'https://b.com?x', ''):
            try:
                address(bad, True)
                ok('address refused ' + bad, False)
            except No:
                ok('address refused ' + bad, True)
        await link('connect', dict(address=SERVICE))
        code = (await gate())['code']
        ok('service: wrong code', (await ask('POST', SERVICE + '/code', dict(code='AAAA-AAAA')))[1]['ok'] is False)

        async def typed():
            return (await ask('POST', SERVICE + '/code', dict(code=code)))[1]['ok']

        ok('service: right code', await eventually(typed))
        asking = await want()
        ok('screen shows who asks', asking['name'] == 'Example service' and asking['address'] == SERVICE and asking['account'] == 'Test user', asking)
        ok('service gets nothing before the approval', (await ask('GET', SERVICE + '/overview'))[1]['machines'] == [])
        approval = dict(id=asking['id'], rights=[right for right in ALL if right != 'profiles.write'])
        await link('approve', approval)
        ok('a second tap on Approve is refused', (await link('approve', approval))[0] == 409)

        def overview():
            return ask('GET', SERVICE + '/overview')

        async def online():
            machines = (await overview())[1]['machines']
            return machines and machines[0]['online']

        async def offline():
            return not (await overview())[1]['machines'][0]['online']

        async def progress():
            now = (await overview())[1]['machines'][0]['progress']
            return now and now['beans'] > 0

        async def event(type, fits=lambda data: True):
            """The newest event of this type that the service has got, and that fits."""
            return next((e for e in (await overview())[1]['events'] if e['type'] == type and fits(e['data'])), None)

        ok('service is connected', await eventually(online))
        machine = (await overview())[1]['machines'][0]['id']

        async def service(method, path, body=None):
            """A request of the service to the machine, over the connection that the machine keeps open."""
            return (await ask('POST', SERVICE + '/do', dict(machine=machine, method=method, path=path, body=body)))[1]

        async def first_in_queue(id):
            items = (await service('GET', 'queue'))['answer']['items']
            return items and items[0]['id'] == id

        async def has_result(name):
            return any(batch['name'] == name and batch['outcome'] for batch in (await full_v1('GET', 'batches'))[1]['items'])

        answer = await service('PUT', 'profiles/standard', dict(settings=dict(strict=1)))
        ok('service: right that was not ticked', answer['answer']['error']['code'] == 'not_allowed')
        answer = await service('POST', 'batches', dict(expires_at=None))
        ok('service: start without an expiry time', answer['answer']['error']['code'] == 'invalid')

        # ---- countdown, and stopping during it
        answer = await service('POST', 'batches', dict(name='Never', external_ref='roast:1'))
        ok('remote start: countdown', answer['status'] == 202 and answer['answer']['countdown'] == 5, answer)
        now = (await state())[1]
        ok('screen counts down and shows who', now['state'] == 'countdown' and now['by'] == 'Example service' and 'bar' not in now, now)
        second = await full_v1('POST', 'batches', dict(id=command_id()))
        ok('second start: busy', second[1]['error']['code'] == 'busy', second)
        await asyncio.sleep(1)
        await ask('POST', LOCAL + '/stop', {})
        cancelled = await eventually(lambda: event('batch.cancelled', lambda data: data['external_ref'] == 'roast:1'))
        ok('stopped in the countdown: cancelled', cancelled, (await overview())[1]['events'][:3])
        ok('no result for it', (await full_v1('GET', 'batches'))[1]['items'] == [])

        # ---- wrong beans: dark beans, sorted with the profile for medium ones
        await service('POST', 'queue', dict(name='Mixed up', profile='standard', external_ref='roast:9', metadata=dict(b=2)))
        item = (await service('GET', 'queue'))['answer']['items'][0]
        await link('next', dict(item=item['id']))
        finished = await eventually(lambda: event('batch.finished', lambda data: data['name'] == 'Mixed up'), 25)
        result = finished and finished['data']
        ok('wrong beans: stops after the first ones and says why',
           result and result['outcome'] == 'failed' and result['reason'] == 'wrong_profile' and result['beans'] < 250, result)
        now = (await state())[1]
        ok('screen suggests the right profile', now['wrong'] == dict(looks='darker', suggest='dark-roast'), now['wrong'])
        await link('again', dict(batch=result['batch'], profile='dark-roast'))
        await eventually(lambda: state_is('running'))
        await asyncio.sleep(6)
        now = (await state())[1]
        ok('same batch again with the right profile',
           now['state'] == 'running' and now['using']['id'] == 'dark-roast' and now['batch'] == 'Mixed up', (now['state'], now['error']))
        await ask('POST', LOCAL + '/stop', {})
        finished = await eventually(lambda: event('batch.finished', lambda data: data['name'] == 'Mixed up' and data['outcome'] == 'stopped'))
        ok('and still with the reference of the service',
           finished and finished['data']['external_ref'] == 'roast:9' and finished['data']['profile'] == 'dark-roast', finished)
        await link('again', dict(batch=finished['data']['batch'], profile='standard', force=True))
        await eventually(lambda: state_is('running'))
        await asyncio.sleep(6)
        now = (await state())[1]
        ok('sort anyway: no check', now['state'] == 'running' and now['using']['id'] == 'standard', now['error'])
        await ask('POST', LOCAL + '/stop', {})
        await ask('POST', LOCAL + '/pretend', dict(roast='medium'))
        await eventually(lambda: state_is('idle'))
        await asyncio.sleep(0.6)

        # ---- a whole batch from the service, watched by both
        heard = []

        async def listen():
            async with http.ws_connect(HOME.replace('https', 'wss') + '/v1/events', headers=reader, ssl=ANY_CERTIFICATE) as ws:
                async for message in ws:
                    heard.append(json.loads(message.data))

        ear = asyncio.create_task(listen())
        await asyncio.sleep(0.5)
        order = dict(id=command_id(), name='Kenya', profile='standard', settings=dict(strict=2), external_ref='roast:41', metadata=dict(a=1),
                     expires_at=soon())
        first = await service('POST', 'batches', order)
        sent = time.time()
        twice = await service('POST', 'batches', order)
        ok('same command twice: one batch', first['status'] == 202 and twice == first, (first, twice))
        other = await service('POST', 'batches', dict(order, name='Other'))
        ok('same id for something else', other['answer']['error']['code'] == 'id_used', other)
        started = await eventually(lambda: event('batch.started', lambda data: data['name'] == 'Kenya'), 12)
        ok('starts after the countdown', started and time.time() - sent > 4.8, time.time() - sent)
        await eventually(progress, 10)
        now = (await overview())[1]['machines'][0]['progress']
        ok('live progress', now and now['beans'] > 0, now)
        await service('POST', 'queue', dict(name='Second', external_ref='roast:42'))
        await full_v1('POST', 'queue', dict(id=command_id(), name='Third', external_ref='secret'))
        queue = (await service('GET', 'queue'))['answer']['items']
        ok('queue holds both, private notes only for their owner',
           [item['name'] for item in queue] == ['Second', 'Third'] and queue[0]['external_ref'] == 'roast:42' and 'external_ref' not in queue[1], queue)
        ok("cannot delete another service's batch", (await service('DELETE', 'queue/' + queue[1]['id']))['answer']['error']['code'] == 'not_found')
        finished = await eventually(lambda: event('batch.finished', lambda data: data['name'] == 'Kenya'), 90)
        result = finished and finished['data']
        ok('result with reference, settings and pictures',
           result and result['external_ref'] == 'roast:41' and result['metadata'] == dict(a=1)
           and result['settings'] == dict(profile_settings, strict=2.0, pressure=1.5) and result['profile'] == 'standard'
           and result['outcome'] == 'finished' and result['weight_g'] is None and result['removed'] > 20
           and result['pictures'] + result['pictures_missing'] >= result['removed'], result)
        print('    ', result)
        shown = next((row for row in (await ask('GET', LOCAL + '/history'))[1] if row['name'] == 'Kenya'), None)
        timing = shown and shown.get('timing')
        print('     timing:', timing)
        ok('History shows how tight the timing of the batch was',
           timing and timing['pictures'] > 100 and timing['decisions'] >= result['beans'] and 11 < timing['age_ms'][0] <= timing['age_ms'][2] < 14
           and timing['left_ms'][2] <= timing['left_ms'][0] and (timing['skipped'], timing['late_at_pico']) == (0, 0), shown)
        ok('and the apps hear nothing of it: their batch is as in version 1 of the API', result and 'timing' not in result, result)
        standard = next(profile for profile in (await state())[1]['profiles'] if profile['id'] == 'standard')
        ok('the profile itself did not change', standard['settings']['strict'] == 1)
        types = [message['event']['type'] for message in heard if message['type'] == 'event']
        ok('app without the right for results does not get them',
           'batch.started' in types and 'batch.finished' not in types and 'health.changed' not in types, types)
        ok('nor the private notes', all('external_ref' not in message['event']['data'] for message in heard if message['type'] == 'event'))

        # ---- pictures
        batch = result['batch']
        pictures = (await service('GET', f'batches/{batch}/pictures'))['answer']['items']
        ok('list of pictures', len(pictures) == result['pictures'] and set(pictures[0]) >= {'id', 'camera', 'colour'}, (len(pictures), pictures[:1]))
        picture = (await service('GET', f"batches/{batch}/pictures/{pictures[0]['id']}"))['answer']
        ok('picture over the internet connection', base64.b64decode(picture['base64'])[:2] == b'\xff\xd8')
        picture = (await full_v1('GET', f"batches/{batch}/pictures/{pictures[1]['id']}"))[1]
        ok('picture at home', picture[:2] == b'\xff\xd8')
        ok('no other files',
           (await full_v1('GET', f'batches/{batch}/pictures/..%2flist.jsonl'))[0] == 404 and (await full_v1('GET', 'batches/..%2f/pictures'))[0] == 404)
        folder = os.path.join(DATA, 'pictures', batch)
        size = sum(os.path.getsize(os.path.join(folder, name)) for name in os.listdir(folder))
        print('     pictures: %d, %.1f kB each' % (len(pictures), size / len(pictures) / 1000))

        # ---- queue and Next
        ok('machine says that the next batch waits', await eventually(lambda: event('queue.waiting', lambda data: data['name'] == 'Second')))
        await asyncio.sleep(1.5)
        ok('and does not start by itself', (await state())[1]['state'] == 'done')
        ok('Next for the wrong batch', (await service('POST', 'queue/next', dict(item=queue[1]['id'])))['answer']['error']['code'] == 'not_next')
        answer = await service('POST', 'queue/next', dict(item=queue[0]['id']))
        ok('Next from the service: countdown', answer['status'] == 202 and answer['answer']['countdown'] == 5, answer)
        await asyncio.sleep(0.5)
        await ask('POST', LOCAL + '/stop', {})
        ok('cancelled Next goes back to the front', await eventually(lambda: first_in_queue(queue[0]['id'])))
        answer = await link('next', dict(item=queue[0]['id']))
        await asyncio.sleep(0.6)
        now = (await state())[1]
        ok('Next on the touchscreen: no countdown',
           answer[0] == 200 and now['state'] in ('starting', 'running') and now['batch'] == 'Second', (answer, now['state']))

        # ---- the internet goes away in the middle of a batch
        await eventually(lambda: state_is('running'))
        await asyncio.sleep(2)
        cut('service')
        await asyncio.sleep(2)
        await ask('POST', LOCAL + '/stop', {})
        await eventually(lambda: has_result('Second'))
        start('service')
        ok('service comes back', await eventually(online, 40))
        finished = await eventually(lambda: event('batch.finished', lambda data: data['name'] == 'Second'))
        ok('result arrives afterwards',
           finished and finished['data']['outcome'] == 'stopped' and finished['data']['external_ref'] == 'roast:42', finished)
        numbers = [e['seq'] for e in (await overview())[1]['events']]
        ok('nothing twice', len(numbers) == len(set(numbers)), numbers)

        # ---- power cut
        await link('next', dict(item=queue[1]['id']))
        await eventually(lambda: state_is('running'))
        await asyncio.sleep(1.5)
        cut('sorter')
        cut('api')
        await asyncio.sleep(9)
        start('sorter')
        start('api')
        ok('back after a power cut', await eventually(up, 20))
        finished = await eventually(lambda: event('batch.finished', lambda data: data['name'] == 'Third'), 45)
        ok('interrupted batch is reported as failed', finished and finished['data']['outcome'] == 'failed', finished)
        ok('app at home still has its key', await eventually(lambda: has_result('Third')))
        cut('api')
        alone = await ask('POST', LOCAL + '/start', dict(job='sort', batch='Alone'))
        await eventually(lambda: state_is('running'))
        await asyncio.sleep(1)
        ok('sorts without the connection program, and Stop works', alone[1]['error'] is None and (await ask('POST', LOCAL + '/stop', {}))[0] == 200)
        ok('page says that connections are off', (await link('state'))[0] == 503)
        await eventually(lambda: state_is('idle'))
        with open(os.path.join(DATA, 'https.crt'), 'r+b') as f:
            f.truncate(300)                                # as a power cut can leave a file that was being written
        start('api')
        ok('its result is picked up later', await eventually(lambda: has_result('Alone'), 20))
        certificate = x509.load_pem_x509_certificate(ssl.get_server_certificate(('127.0.0.1', PORTS[1])).encode())
        info = (await ask('GET', HOME + '/v1/pair'))[1]
        ok('a certificate that was cut short is made again, with the same fingerprint',
           pin(certificate) == fingerprint == info['fingerprint'], info)

        # ---- switch off and remove
        await eventually(online, 40)
        await link('remote', dict(off=True))
        ok('remote control off: no start', (await service('POST', 'batches', {}))['answer']['error']['code'] == 'remote_off')
        ok('but Stop still works', (await service('POST', 'stop'))['status'] == 200)
        await link('remote', dict(off=False))
        ear.cancel()
        closed = []

        async def listen_until_closed():
            async with http.ws_connect(HOME.replace('https', 'wss') + '/v1/events', headers=full, ssl=ANY_CERTIFICATE) as ws:
                async for _ in ws:
                    pass
                closed.append(ws.close_code)

        ear = asyncio.create_task(listen_until_closed())
        await asyncio.sleep(1)
        odd = [await link(what, wish) for what, wish in (('remove', dict(client=['x'])), ('rights', dict(client=dict(a=1), rights=[])),
                                                         ('again', dict(batch=['x'])))]
        ok('a wish that names a list instead of a thing is refused calmly', [answer[0] for answer in odd] == [404, 404, 404], odd)
        await link('remove', dict(client=full_id))
        await asyncio.sleep(1)
        ok('removed app: cut off at once', closed == [4001] and (await full_v1('GET', 'machine'))[0] == 401, closed)
        service_id = [client for client in (await link('state'))[1]['clients'] if client['kind'] == 'service'][0]['id']
        await link('remove', dict(client=service_id))
        ok('removed service: disconnected', await eventually(offline))

        # ---- a phone as control page
        from_here = {'Origin': HOME}
        ok('phone sees only the login', b'Connect this phone' in (await ask('GET', HOME + '/'))[1] and (await ask('GET', HOME + '/state'))[0] == 401)
        await link('open', {})
        code = (await gate())['code']
        status, headers, content = await fetch(LOCAL + '/link/code.png')
        ok('the screen gets the code as a picture that nobody keeps', status == 200 and headers['Content-Type'] == 'image/png'
           and headers['Cache-Control'] == 'no-store', (status, dict(headers)))
        # compared square by square: the OpenCV of Debian 12 draws codes but cannot read any. That they can be read is a matter of test_system.py
        there = (await link('state'))[1]['address']
        squares = lambda png: cv2.imdecode(np.frombuffer(png, np.uint8), 0)
        ok('with the address, and the code where no server hears it', np.array_equal(squares(content), squares(system.qr(f'{there}/#code={code}')))
           and not np.array_equal(squares(content), squares(system.qr(there))), there)
        ok('a stranger does not get it', (await fetch(HOME + '/link/code.png'))[0] == 401)
        await asyncio.sleep(2)
        hello = await ask('POST', HOME + '/hello', dict(name='My phone', code=code.lower()), headers=from_here)
        ok('phone: right code', hello[0] == 200, hello)
        await link('approve', dict(id=(await want())['id']))
        async with http.post(HOME + '/hello/wait', json=dict(ticket=hello[1]['ticket']), headers=from_here, ssl=ANY_CERTIFICATE) as answer:
            cookie = answer.headers.get('Set-Cookie', '')
            ok('safe cookie', all(word in cookie for word in ('HttpOnly', 'Secure', 'SameSite=Strict')), cookie)
        phone = {'Cookie': cookie.split(';')[0], 'Origin': HOME}
        ok('phone shows the control page',
           (await ask('GET', HOME + '/state', headers=phone))[0] == 200 and (await ask('GET', HOME + '/link/state', headers=phone))[0] == 200)
        ok('no code: no picture', (await fetch(LOCAL + '/link/code.png'))[0] == 404)
        await link('open', {})
        ok('nor does a phone, even an approved one', (await fetch(HOME + '/link/code.png', Cookie=phone['Cookie']))[0] == 404)
        await link('close', {})
        ok('a phone sees the cameras, also bright', (await fetch(HOME + '/cam/A?bright=1', Cookie=phone['Cookie']))[0] in (200, 204)
           and (await fetch(HOME + '/cam/A?bright=1'))[0] in (401, 429))
        status, headers, content = await fetch(HOME + '/', Cookie=phone['Cookie'])
        ok('and gets it from the folder page', status == 200 and content == page_file('index.html') and content.endswith(MARK), status)
        rule = headers.get('Content-Security-Policy', '')
        ok('the control page may run only the script files of the machine', "script-src 'self';" in rule and "frame-ancestors 'none'" in rule, rule)
        pressed = await ask('POST', HOME + '/start', dict(job='sort'), headers={**phone, 'Origin': 'https://evil.example'})
        ok('another website cannot press buttons', pressed[0] == 403)
        await ask('POST', HOME + '/start', dict(job='sort', batch='Phone'), headers=phone)
        now = (await state())[1]
        ok('phone starts with a countdown', now['state'] == 'countdown' and now['by'] == 'My phone', now['state'])
        await ask('POST', HOME + '/stop', {}, headers=phone)

        # ---- the data that was collected for working on the machine
        os.makedirs(os.path.join(DATA, 'collected', 'b_hand', 'bursts'))
        large = os.urandom(3000000)
        with open(os.path.join(DATA, 'collected', 'b_hand', 'bursts', '001A00.png'), 'wb') as f:
            f.write(large)
        with open(os.path.join(DATA, 'collected', 'b_hand', 'about.json'), 'w') as f:
            f.write('{}')
        kept = await ask('GET', HOME + '/collected', headers=phone)
        ok('a phone sees how much data is kept', kept[0] == 200 and kept[1]['batches'] == 1 and kept[1]['mb'] == 3.0, kept)
        status, headers, content = await fetch(HOME + '/collected/b_hand.zip', Cookie=phone['Cookie'])
        packed = zipfile.ZipFile(io.BytesIO(content)) if status == 200 else None
        ok('and downloads a batch as one file, however large',
           packed and packed.testzip() is None and packed.read('b_hand/bursts/001A00.png') == large and packed.read('b_hand/about.json') == b'{}'
           and headers['Content-Type'] == 'application/zip' and headers['Content-Disposition'] == 'attachment; filename="raus_b_hand.zip"'
           and headers['X-Content-Type-Options'] == 'nosniff' and headers['Cache-Control'] == 'no-store', (status, dict(headers)))
        ok('nobody else gets it, and a phone gets nothing else this way',
           (await fetch(HOME + '/collected/b_hand.zip'))[0] == 401 and (await fetch(HOME + '/collected/b_hand.zip', Authorization=reader['Authorization']))[0] == 401
           and (await ask('GET', HOME + '/collected', headers=reader))[0] == 401
           and (await fetch(HOME + '/collected/nothing.zip', Cookie=phone['Cookie']))[0] == 404
           and (await fetch(HOME + '/collected/b_hand/about.json', Cookie=phone['Cookie']))[0] == 404
           and (await fetch(HOME + '/collected/..%2Fprefs.zip', Cookie=phone['Cookie']))[0] == 404)
        counted = await ask('POST', HOME + '/checked', dict(batch='b_hand', kept=[50, 1], out=[20, 3]), headers=phone)
        with open(os.path.join(DATA, 'collected', 'b_hand', 'checked.json')) as f:
            written = json.load(f)
        ok('a phone can type in what was counted by hand', counted == (200, dict(error=None)) and (written['kept'], written['out']) == ([50, 1], [20, 3]), counted)
        ok('and switch the collecting on and off', (await ask('POST', HOME + '/prefs', dict(collect=True), headers=phone))[0] == 200
           and (await state())[1]['prefs']['collect'] is True
           and (await ask('POST', HOME + '/prefs', dict(collect=False), headers=phone))[0] == 200 and (await state())[1]['prefs']['collect'] is False)
        ok('the apps of version 1 of the API hear nothing of it',
           (await ask('GET', HOME + '/v1/collected', headers=reader))[0] == 404
           and (await ask('GET', HOME + '/v1/status', headers=reader))[0] == 200 and 'collect' not in json.dumps((await ask('GET', HOME + '/v1/status', headers=reader))[1]))
        deleted = await ask('POST', HOME + '/collected', dict(delete='all'), headers=phone)
        ok('and delete it all', deleted == (200, dict(error=None)) and not os.path.exists(os.path.join(DATA, 'collected', 'b_hand')), deleted)

        answer = await ask('GET', LOCAL + '/state', headers={'Host': 'evil.example'})
        ok('touchscreen address refuses other names', answer[0] == 403)
        answer = await ask('GET', INNER + '/link/state', headers={'Origin': 'http://evil.example'})
        ok('so does the inner door', answer[0] == 403)
        await asyncio.sleep(4)
        codes = [(await ask('GET', HOME + '/v1/status', headers=reader))[0] for _ in range(150)]
        ok('flooding is slowed down', 429 in codes and codes[0] == 200, set(codes))
        log = (await link('log'))[1]
        ok('log shows what happened', any('Removed Full app' in line['what'] for line in log) and any(not line['ok'] for line in log))
        with open(os.path.join(DATA, 'api.db'), 'rb') as f:
            database = f.read()
        secrets_of_keys = [key['Authorization'].split('.')[1].encode() for key in (full, reader)]
        ok('keys are not readable in the database', all(secret not in database for secret in secrets_of_keys))
        ear.cancel()


try:
    asyncio.run(main())
finally:
    for program in running.values():
        program.kill()
        program.wait()
    shutil.rmtree(FOLDER, ignore_errors=True)
ok.end()
