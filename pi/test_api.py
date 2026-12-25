"""Tests the whole chain on this PC: pretend machine + connection program + example service, each as its own program. python test_api.py"""
import asyncio, base64, json, os, secrets, shutil, signal, ssl, subprocess, sys, tempfile, time, hashlib, datetime, aiohttp
from cryptography import x509
from raus.keys import proof, pin
from raus.rules import No
from raus.link import address
HERE = os.path.dirname(os.path.abspath(__file__)); P = (18642, 18643, 18644); SP = 18700; D = tempfile.mkdtemp(prefix='raus_test_'); T = os.path.join(D, 'pi'); os.makedirs(T)
for f in os.listdir(HERE):
    if f.endswith(('.py', '.json', '.html', '.woff2', '.jpg')) and not f.startswith('batches'): shutil.copy(os.path.join(HERE, f), T)
for f in ('raus', 'sorter', 'films'): shutil.copytree(os.path.join(HERE, f), os.path.join(T, f), ignore=shutil.ignore_patterns('__pycache__'))
ENV = dict(os.environ, RAUS_DATA=os.path.join(D, 'data'), RAUS_PORTS=','.join(map(str, P))); bad = []; n = 0; run = {}
def ok(what, x, more=''):
    global n; n += 1; print('ok ' if x else 'BAD', what, more if not x else '', flush=True)
    if not x: bad.append(what)
def go(name):
    a = dict(sorter=['web.py', 'virtual', '--alone'], api=['api.py', 'virtual'], service=[os.path.join(HERE, '..', 'example_service', 'service.py'), str(SP), os.path.join(D, 'service.json')])[name]; run[name] = subprocess.Popen([sys.executable, *a], cwd=T, env=ENV)
def cut(name): run[name].kill(); run[name].wait()                      # like pulling the plug
L, H, SV = f'http://127.0.0.1:{P[0]}', f'https://127.0.0.1:{P[1]}', f'http://localhost:{SP}'
NOSSL = ssl.create_default_context(); NOSSL.check_hostname = False; NOSSL.verify_mode = ssl.CERT_NONE
cid = lambda: secrets.token_hex(10); soon = lambda s=30: (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=s)).isoformat()
async def main():
    async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as h:
        async def J(m, u, b=None, **k):
            async with h.request(m, u, json=b, ssl=NOSSL if u.startswith('https') else None, **k) as r:
                t = await r.read()
                try: return r.status, json.loads(t)
                except ValueError: return r.status, t
        async def until(f, sec=15):
            e = time.time() + sec
            while time.time() < e:
                try:
                    x = await f()
                    if x: return x
                except (aiohttp.ClientError, KeyError, TypeError): pass
                await asyncio.sleep(.1)
            return None
        link = lambda w, b=None: J('POST' if b is not None else 'GET', f'{L}/link/{w}', b)
        gate = lambda: until(lambda: _gate());
        async def _gate(): return (await link('state'))[1]['gate']
        async def want(): return await until(lambda: _want())
        async def _want(): return (await _gate())['want']
        async def up(): return (await J('GET', L + '/state'))[1]['state'] == 'idle' and 'gate' in (await link('state'))[1]
        go('sorter'); go('api'); go('service'); ok('all three programs start', await until(up, 20))
        # ---- home: an app
        i = (await J('GET', H + '/v1/pair'))[1]; ok('pairing is closed until somebody taps Connect', i['open'] is False)
        ok('no pairing without a code on the screen', (await J('POST', H + '/v1/pair', dict(name='x', rights=[], proof='00')))[0] == 403)
        async def app(name, rights, give=None):
            await link('open', {}); code = (await _gate())['code']; i = (await J('GET', H + '/v1/pair'))[1]
            s, a = await J('POST', H + '/v1/pair', dict(name=name, rights=rights, proof=proof(code, i['salt'], i['fingerprint'])))
            ok(f'{name}: right code', s == 200, (s, a)); s, w = await J('POST', H + '/v1/pair/wait', dict(ticket=a['ticket'])); ok('not in before it is approved', w == dict(state='waiting'), w)
            await link('approve', dict(id=(await want())['id'], rights=rights if give is None else give)); w = (await J('POST', H + '/v1/pair/wait', dict(ticket=a['ticket'])))[1]; ok('approved', w['state'] == 'approved' and w['rights'] == sorted(rights if give is None else give), w)
            ok('the key is handed out once', (await J('POST', H + '/v1/pair/wait', dict(ticket=a['ticket'])))[1]['state'] == 'declined'); return {'Authorization': 'Bearer ' + w['key']}, w['client']
        cert = x509.load_pem_x509_certificate(ssl.get_server_certificate(('127.0.0.1', P[1])).encode()); ok('fingerprint belongs to the certificate', pin(cert) == i['fingerprint'])
        await link('open', {}); code = (await _gate())['code']; i = (await J('GET', H + '/v1/pair'))[1]
        ok('code sent through a fake machine is refused', (await J('POST', H + '/v1/pair', dict(name='x', rights=[], proof=proof(code, i['salt'], 'f' * 64))))[1]['error']['code'] == 'wrong_code')
        for _ in range(4): await asyncio.sleep(.35); r = await J('POST', H + '/v1/pair', dict(name='x', rights=[], proof='0' * 64))
        ok('after 5 wrong codes even the right one is refused', (await J('POST', H + '/v1/pair', dict(name='x', rights=[], proof=proof(code, i['salt'], i['fingerprint']))))[0] == 403)
        await asyncio.sleep(3)
        A, aid = await app('Reader', ['status.read', 'run.start', 'profiles.write'], ['status.read']); V = lambda m, p, b=None, a=A: J(m, f'{H}/v1/{p}', b, headers=a)
        ok('owner can give fewer rights than asked', (await V('GET', 'machine'))[1]['rights'] == ['status.read'])
        ok('no key, no entry', (await J('GET', H + '/v1/status'))[0] == 401 and (await V('GET', 'status', a={'Authorization': 'Bearer ' + aid + '.wrong'}))[0] == 401)
        for m, p, b in (('POST', 'batches', {}), ('POST', 'stop', {}), ('POST', 'queue', {}), ('PUT', 'profiles/x', dict(name='x', settings={})), ('GET', 'batches', None), ('GET', 'health', None), ('GET', 'batches/x/pictures', None), ('POST', 'queue/next', dict(item='x'))):
            r = await V(m, p, dict(b, id=cid()) if b is not None else None); ok(f'without the right: {m} {p}', r[0] == 403 and r[1]['error']['code'] == 'not_allowed', r)
        ALL = ['status.read', 'results.read', 'pictures.read', 'health.read', 'run.start', 'run.stop', 'queue.write', 'profiles.write']; await asyncio.sleep(3)
        B, bid = await app('Full app', ALL); W = lambda m, p, b=None: V(m, p, b, B)
        # ---- wrong input
        for what, m, p, b, code in (('no id', 'POST', 'batches', {}, 'invalid'), ('unknown field', 'POST', 'batches', dict(id=cid(), stric=1), 'invalid'), ('setting out of range', 'PUT', 'profiles/standard', dict(id=cid(), settings=dict(strict=9)), 'out_of_range'), ('setting is text', 'PUT', 'profiles/standard', dict(id=cid(), settings=dict(strict='2')), 'invalid'), ('setting is true', 'PUT', 'profiles/standard', dict(id=cid(), settings=dict(strict=True)), 'invalid'), ('air pressure from outside', 'PUT', 'profiles/standard', dict(id=cid(), settings=dict(pressure=2)), 'invalid'), ('colour from outside', 'PUT', 'profiles/standard', dict(id=cid(), colour=dict(limit=1)), 'invalid'), ('batch with other beans than exist', 'POST', 'queue', dict(id=cid(), profile='nope'), 'unknown_profile'),
                                    ('old address for settings', 'PATCH', 'settings', dict(id=cid(), pressure=1.6), 'not_found'), ('again, only for the owner', 'POST', 'again', dict(id=cid(), batch='x'), 'not_found'), ('unknown profile', 'POST', 'batches', dict(id=cid(), profile='nope'), 'unknown_profile'), ('long name', 'POST', 'queue', dict(id=cid(), name='x' * 61), 'invalid'), ('big metadata', 'POST', 'queue', dict(id=cid(), metadata=dict(a='x' * 3000)), 'invalid'),
                                    ('late command', 'POST', 'batches', dict(id=cid(), expires_at=soon(-2)), 'expired'), ('far too early command', 'POST', 'batches', dict(id=cid(), expires_at=soon(600)), 'out_of_range'), ('calibration', 'POST', 'calibrate', dict(id=cid()), 'not_found'), ('odd profile name', 'PUT', 'profiles/..%2f..', dict(id=cid(), name='x', settings={}), 'invalid')):
            r = await W(m, p, b); ok('refused: ' + what, r[0] >= 400 and r[1]['error']['code'] in (code, 'not_found' if 'odd' in what else code), r)
        async with h.post(H + '/v1/queue', data='{"id":"abcdefgh12","settings":{"strict":NaN}}', headers={**B, 'Content-Type': 'application/json'}, ssl=NOSSL) as r: ok('refused: not a number', r.status == 400)
        async with h.post(H + '/v1/queue', data='x' * 20000, headers={**B, 'Content-Type': 'application/json'}, ssl=NOSSL) as r: ok('refused: too big', r.status == 413, r.status)
        async with h.post(H + '/v1/queue', data='[' * 9000, headers={**B, 'Content-Type': 'application/json'}, ssl=NOSSL) as r: ok('refused: nonsense', r.status == 400, r.status)
        # ---- settings and profiles
        st = lambda: J('GET', L + '/state')
        r = await W('PUT', 'profiles/standard', dict(id=cid(), settings=dict(strict=1, stop_after=5, target_rate=40))); ok('change the settings of a profile', r[0] == 200 and r[1]['settings'] == dict(strict=1, stop_after=5, target_rate=40) and r[1]['ready'], r); PS = r[1]['settings']
        r = await W('PUT', 'profiles/ethiopia', dict(id=cid(), name='Ethiopia washed')); ok('new profile from a service: not ready', r[0] == 200 and r[1]['ready'] is False, r); r = await W('POST', 'batches', dict(id=cid(), profile='ethiopia')); ok('and cannot be sorted before it is taught', r[1]['error']['code'] == 'profile_not_ready', r)
        # ---- the guided setup
        ok('a machine that is set up does not start the setup', (await st())[1]['setup'] is None); await J('POST', L + '/setup', dict(step=2)); ok('setup can be started again', (await st())[1]['setup'] == 2); await J('POST', L + '/start', dict(job='check')); ok('check finds boards, cameras and light', await until(lambda: _light(st))); ok('and shows the cameras', (await J('GET', L + '/cam/A'))[1][:2] == b'\xff\xd8'); await J('POST', L + '/stop', {}); await until(lambda: _state(J, 'idle'))
        for u in (L, H):
            async with h.get(u + '/films/paper.mp4', headers={'Range': 'bytes=0-99'}, ssl=NOSSL if u == H else None) as r: x = await r.read(); ok('film in pieces, ' + u[:5], r.status == 206 and len(x) == 100 and x[4:8] == b'ftyp', r.status)
            ok('no other files as films', (await J('GET', u + '/films/..%2fweb.py'))[0] in (401, 404))
        await J('POST', L + '/start', dict(job='calibrate')); q = await until(lambda: _ask(st)); ok('asks for the paper', 'paper' in q, q); await J('POST', L + '/answer', dict(question='something else')); ok('an old answer is ignored', (await st())[1]['question'] == q); await J('POST', L + '/stop', {}); await until(lambda: _state(J, 'idle')); await J('POST', L + '/setup', {}); ok('and left', (await st())[1]['setup'] is None)
        # ---- teaching with photos
        await J('POST', L + '/pretend', dict(roast='dark')); ok('teach needs a name', (await J('POST', L + '/start', dict(job='teach')))[1]['error'] is not None); await J('POST', L + '/start', dict(job='teach', name='Dark roast')); q = await until(lambda: _ask(st)); await J('POST', L + '/answer', dict(question=q)); ok('photos are ready', await until(lambda: _lesson(st), 60)); t = (await J('GET', L + '/teach'))[1]; n_ = len(t['beans']); ok('about 300 beans, with pictures', 250 < n_ < 400 and sum(t['pictures']) > .9 * n_, (n_, sum(t['pictures'])))
        ok('sensible suggestion', .03 * n_ < n_ - t['cut'] < .2 * n_, (n_, t['cut'])); ok('photo', (await J('GET', L + f"/teach/{n_ - 1}"))[1][:2] == b'\xff\xd8' and (await J('GET', L + '/teach/99999'))[0] == 404); ok('a line in the middle is refused', (await J('POST', L + '/taught', dict(cut=10)))[1]['error'] is not None)
        ok('save', (await J('POST', L + '/taught', dict(cut=t['cut'])))[1]['error'] is None); x = (await st())[1]; ok('the new profile is chosen', x['profile'] == 'dark-roast' and not x['lesson'], x['profile']); ok('saving twice is refused', (await J('POST', L + '/taught', dict(cut=t['cut'])))[1]['error'] is not None)
        await J('POST', L + '/profile', dict(id='dark-roast', settings=dict(stop_after=5)))
        # ---- the example service on the internet side
        r = await link('connect', dict(address='http://example.com')); ok('only https outside this PC', r[0] == 400, r); r = await link('connect', dict(address=f'http://localhost:{P[0]}')); ok('an address that is no service', r[0] == 502, r)
        for bad_a in ('https://a@b.com', 'https://b.com/x', 'ftp://b.com', 'https://b.com?x', ''):
            try: address(bad_a, True); ok('address refused ' + bad_a, False)
            except No: ok('address refused ' + bad_a, True)
        await link('connect', dict(address=SV)); code = (await _gate())['code']; ok('service: wrong code', (await J('POST', SV + '/code', dict(code='AAAA-AAAA')))[1]['ok'] is False)
        ok('service: right code', (await until(lambda: _try(J, code)))); q = await want(); ok('screen shows who asks', q['name'] == 'Example service' and q['address'] == SV and q['account'] == 'Test user', q)
        ok('service gets nothing before the approval', (await J('GET', SV + '/overview'))[1]['machines'] == []); await link('approve', dict(id=q['id'], rights=[x for x in ALL if x != 'profiles.write']))
        ov = lambda: J('GET', SV + '/overview'); online = lambda: _online(ov); ok('service is connected', await until(online))
        me = (await ov())[1]['machines'][0]['id']; S = lambda m, p, b=None: _do(J, me, m, p, b); ev = lambda t, f=lambda d: True: _ev(ov, t, f)
        ok('service: right that was not ticked', (await S('PUT', 'profiles/standard', dict(settings=dict(strict=1))))['answer']['error']['code'] == 'not_allowed')
        ok('service: start without an expiry time', (await S('POST', 'batches', dict(expires_at=None)))['answer']['error']['code'] == 'invalid')
        # ---- countdown, and stopping during it
        r = await S('POST', 'batches', dict(name='Never', external_ref='roast:1')); t0 = time.time(); ok('remote start: countdown', r['status'] == 202 and r['answer']['countdown'] == 5, r); x = (await J('GET', L + '/state'))[1]; ok('screen counts down and shows who', x['state'] == 'countdown' and x['by'] == 'Example service' and 'bar' not in x, x)
        r2 = await W('POST', 'batches', dict(id=cid())); ok('second start: busy', r2[1]['error']['code'] == 'busy', r2); await asyncio.sleep(1); await J('POST', L + '/stop', {}); ok('stopped in the countdown: cancelled', await until(lambda: ev('batch.cancelled', lambda d: d['external_ref'] == 'roast:1')), (await ov())[1]['events'][:3]); ok('no result for it', (await W('GET', 'batches'))[1]['items'] == [])
        # ---- wrong beans: dark beans, sorted with the profile for medium ones
        await S('POST', 'queue', dict(name='Mixed up', profile='standard', external_ref='roast:9', metadata=dict(b=2))); q = (await S('GET', 'queue'))['answer']['items'][0]; await link('next', dict(item=q['id'])); f = await until(lambda: ev('batch.finished', lambda d: d['name'] == 'Mixed up'), 25); d = f and f['data']; ok('wrong beans: stops after the first ones and says why', d and d['outcome'] == 'failed' and d['reason'] == 'wrong_profile' and d['beans'] < 250, d)
        x = (await st())[1]; ok('screen suggests the right profile', x['wrong'] == dict(looks='darker', suggest='dark-roast'), x['wrong']); await link('again', dict(batch=d['batch'], profile='dark-roast')); await until(lambda: _state(J, 'running')); await asyncio.sleep(6); x = (await st())[1]; ok('same batch again with the right profile', x['state'] == 'running' and x['using']['id'] == 'dark-roast' and x['batch'] == 'Mixed up', (x['state'], x['error'])); await J('POST', L + '/stop', {})
        f = await until(lambda: ev('batch.finished', lambda d: d['name'] == 'Mixed up' and d['outcome'] == 'stopped')); ok('and still with the reference of the service', f and f['data']['external_ref'] == 'roast:9' and f['data']['profile'] == 'dark-roast', f); await link('again', dict(batch=f['data']['batch'], profile='standard', force=True)); await until(lambda: _state(J, 'running')); await asyncio.sleep(6); x = (await st())[1]; ok('sort anyway: no check', x['state'] == 'running' and x['using']['id'] == 'standard', x['error']); await J('POST', L + '/stop', {}); await J('POST', L + '/pretend', dict(roast='medium')); await until(lambda: _state(J, 'idle')); await asyncio.sleep(.6)
        # ---- a whole batch from the service, watched by both
        seen = [];
        async def listen():
            async with h.ws_connect(H.replace('https', 'wss') + '/v1/events', headers=A, ssl=NOSSL) as w:
                async for m in w: seen.append(json.loads(m.data))
        ear = asyncio.create_task(listen()); await asyncio.sleep(.5); my = cid(); order = dict(id=my, name='Kenya', profile='standard', settings=dict(strict=2), external_ref='roast:41', metadata=dict(a=1), expires_at=soon()); r = await S('POST', 'batches', order); t0 = time.time(); r2 = await S('POST', 'batches', order)
        ok('same command twice: one batch', r['status'] == 202 and r2 == r, (r, r2)); r3 = await S('POST', 'batches', dict(order, name='Other')); ok('same id for something else', r3['answer']['error']['code'] == 'id_used', r3)
        ok('starts after the countdown', await until(lambda: ev('batch.started', lambda d: d['name'] == 'Kenya'), 12) and time.time() - t0 > 4.8, time.time() - t0); await until(lambda: _prog(ov), 10); x = (await ov())[1]['machines'][0]['progress']; ok('live progress', x and x['beans'] > 0, x)
        await S('POST', 'queue', dict(name='Second', external_ref='roast:42')); await W('POST', 'queue', dict(id=cid(), name='Third', external_ref='secret'))
        q = (await S('GET', 'queue'))['answer']['items']; ok('queue holds both, private notes only for their owner', [z['name'] for z in q] == ['Second', 'Third'] and q[0]['external_ref'] == 'roast:42' and 'external_ref' not in q[1], q); ok("cannot delete another service's batch", (await S('DELETE', 'queue/' + q[1]['id']))['answer']['error']['code'] == 'not_found')
        f = await until(lambda: ev('batch.finished', lambda d: d['name'] == 'Kenya'), 90); d = f and f['data']; ok('result with reference, settings and pictures', d and d['external_ref'] == 'roast:41' and d['metadata'] == dict(a=1) and d['settings'] == dict(PS, strict=2.0, pressure=1.5) and d['profile'] == 'standard' and d['outcome'] == 'finished' and d['weight_g'] is None and d['removed'] > 20 and d['pictures'] + d['pictures_missing'] >= d['removed'], d); print('    ', d)
        ok('the profile itself did not change', next(z for z in (await st())[1]['profiles'] if z['id'] == 'standard')['settings']['strict'] == 1); ty = [m['event']['type'] for m in seen if m['type'] == 'event']; ok('app without the right for results does not get them', 'batch.started' in ty and 'batch.finished' not in ty and 'health.changed' not in ty, ty); ok('nor the private notes', all('external_ref' not in m['event']['data'] for m in seen if m['type'] == 'event'))
        # ---- pictures
        pl = (await S('GET', f"batches/{d['batch']}/pictures"))['answer']['items']; ok('list of pictures', len(pl) == d['pictures'] and set(pl[0]) >= {'id', 'camera', 'colour'}, (len(pl), pl[:1])); pic = (await S('GET', f"batches/{d['batch']}/pictures/{pl[0]['id']}"))['answer']; ok('picture over the internet connection', base64.b64decode(pic['base64'])[:2] == b'\xff\xd8'); j = (await W('GET', f"batches/{d['batch']}/pictures/{pl[1]['id']}"))[1]; ok('picture at home', j[:2] == b'\xff\xd8')
        open(os.path.join(tempfile.gettempdir(), 'raus_bean.jpg'), 'wb').write(j); ok('no other files', (await W('GET', f"batches/{d['batch']}/pictures/..%2flist.jsonl"))[0] == 404 and (await W('GET', "batches/..%2f/pictures"))[0] == 404); size = sum(os.path.getsize(os.path.join(ENV['RAUS_DATA'], 'pictures', d['batch'], z)) for z in os.listdir(os.path.join(ENV['RAUS_DATA'], 'pictures', d['batch']))); print('     pictures: %d, %.1f kB each' % (len(pl), size / len(pl) / 1000))
        # ---- queue and Next
        ok('machine says that the next batch waits', await until(lambda: ev('queue.waiting', lambda d: d['name'] == 'Second'))); await asyncio.sleep(1.5); ok('and does not start by itself', (await J('GET', L + '/state'))[1]['state'] == 'done')
        ok('Next for the wrong batch', (await S('POST', 'queue/next', dict(item=q[1]['id'])))['answer']['error']['code'] == 'not_next'); r = await S('POST', 'queue/next', dict(item=q[0]['id'])); ok('Next from the service: countdown', r['status'] == 202 and r['answer']['countdown'] == 5, r); await asyncio.sleep(.5); await J('POST', L + '/stop', {})
        ok('cancelled Next goes back to the front', await until(lambda: _first(S, q[0]['id']))); r = await link('next', dict(item=q[0]['id'])); await asyncio.sleep(.6); x = (await J('GET', L + '/state'))[1]; ok('Next on the touchscreen: no countdown', r[0] == 200 and x['state'] in ('starting', 'running') and x['batch'] == 'Second', (r, x['state']))
        # ---- the internet goes away in the middle of a batch
        await until(lambda: _state(J, 'running')); await asyncio.sleep(2); last = max(e['seq'] for e in (await ov())[1]['events']); cut('service'); await asyncio.sleep(2); await J('POST', L + '/stop', {}); await until(lambda: _res(W, 'Second')); go('service'); ok('service comes back', await until(online, 40)); f = await until(lambda: ev('batch.finished', lambda d: d['name'] == 'Second')); ok('result arrives afterwards', f and f['data']['outcome'] == 'stopped' and f['data']['external_ref'] == 'roast:42', f)
        s = [e['seq'] for e in (await ov())[1]['events']]; ok('nothing twice', len(s) == len(set(s)), s)
        # ---- power cut
        await link('next', dict(item=q[1]['id'])); await until(lambda: _state(J, 'running')); await asyncio.sleep(1.5); cut('sorter'); cut('api'); await asyncio.sleep(9); go('sorter'); go('api'); ok('back after a power cut', await until(up, 20)); f = await until(lambda: ev('batch.finished', lambda d: d['name'] == 'Third'), 45); ok('interrupted batch is reported as failed', f and f['data']['outcome'] == 'failed', f); ok('app at home still has its key', (await until(lambda: _res(W, 'Third'))))
        cut('api'); x = await J('POST', L + '/start', dict(job='sort', batch='Alone')); await until(lambda: _state(J, 'running')); await asyncio.sleep(1); ok('sorts without the connection program, and Stop works', x[1]['error'] is None and (await J('POST', L + '/stop', {}))[0] == 200); ok('page says that connections are off', (await link('state'))[0] == 503); await until(lambda: _state(J, 'idle')); go('api'); ok('its result is picked up later', await until(lambda: _res(W, 'Alone'), 20))
        # ---- switch off and remove
        await until(online, 40); await link('remote', dict(off=True)); ok('remote control off: no start', (await S('POST', 'batches', {}))['answer']['error']['code'] == 'remote_off'); ok('but Stop still works', (await S('POST', 'stop'))['status'] == 200); await link('remote', dict(off=False))
        ear.cancel(); shut = []
        async def ear2():
            async with h.ws_connect(H.replace('https', 'wss') + '/v1/events', headers=B, ssl=NOSSL) as w:
                async for m in w: pass
                shut.append(w.close_code)
        e2 = asyncio.create_task(ear2()); await asyncio.sleep(1); await link('remove', dict(client=bid)); await asyncio.sleep(1); ok('removed app: cut off at once', shut == [4001] and (await W('GET', 'machine'))[0] == 401, shut)
        sid = [c for c in (await link('state'))[1]['clients'] if c['kind'] == 'service'][0]['id']; await link('remove', dict(client=sid)); ok('removed service: disconnected', await until(lambda: _off(ov)))
        # ---- a phone as control page
        O = {'Origin': H}; ok('phone sees only the login', b'Connect this phone' in (await J('GET', H + '/'))[1] and (await J('GET', H + '/state'))[0] == 401); await link('open', {}); code = (await _gate())['code']; await asyncio.sleep(2); r = await J('POST', H + '/hello', dict(name='My phone', code=code.lower()), headers=O); ok('phone: right code', r[0] == 200, r); await link('approve', dict(id=(await want())['id']))
        async with h.post(H + '/hello/wait', json=dict(ticket=r[1]['ticket']), headers=O, ssl=NOSSL) as a: ck = a.headers.get('Set-Cookie', ''); ok('safe cookie', all(z in ck for z in ('HttpOnly', 'Secure', 'SameSite=Strict')), ck)
        C = {'Cookie': ck.split(';')[0], 'Origin': H}; ok('phone shows the control page', (await J('GET', H + '/state', headers=C))[0] == 200 and (await J('GET', H + '/link/state', headers=C))[0] == 200); ok('another website cannot press buttons', (await J('POST', H + '/start', dict(job='sort'), headers={**C, 'Origin': 'https://evil.example'}))[0] == 403)
        await J('POST', H + '/start', dict(job='sort', batch='Phone'), headers=C); x = (await J('GET', L + '/state'))[1]; ok('phone starts with a countdown', x['state'] == 'countdown' and x['by'] == 'My phone', x['state']); await J('POST', H + '/stop', {}, headers=C)
        r = await J('GET', L + '/state', headers={'Host': 'evil.example'}); ok('touchscreen address refuses other names', r[0] == 403); r = await J('GET', f'http://127.0.0.1:{P[2]}/link/state', headers={'Origin': 'http://evil.example'}); ok('so does the inner door', r[0] == 403)
        await asyncio.sleep(4); c = [(await J('GET', H + '/v1/status', headers=A))[0] for _ in range(150)]; ok('flooding is slowed down', 429 in c and c[0] == 200, set(c)); lg = (await link('log'))[1]; ok('log shows what happened', any('Removed Full app' in z['what'] for z in lg) and any(not z['ok'] for z in lg)); db = open(os.path.join(ENV['RAUS_DATA'], 'api.db'), 'rb').read(); ok('keys are not readable in the database', B['Authorization'].split('.')[1].encode() not in db and A['Authorization'].split('.')[1].encode() not in db)
async def _try(J, code): return (await J('POST', SV + '/code', dict(code=code)))[1]['ok']
async def _light(st): return 'Light: on' in (await st())[1]['lines']
async def _ask(st): return (await st())[1]['question']
async def _lesson(st): return (await st())[1]['lesson']
async def _online(ov): m = (await ov())[1]['machines']; return m and m[0]['online']
async def _off(ov): return not (await ov())[1]['machines'][0]['online']
async def _prog(ov): p = (await ov())[1]['machines'][0]['progress']; return p and p['beans'] > 0
async def _ev(ov, t, f): return next((e for e in (await ov())[1]['events'] if e['type'] == t and f(e['data'])), None)
async def _do(J, me, m, p, b): return (await J('POST', SV + '/do', dict(machine=me, method=m, path=p, body=b)))[1]
async def _state(J, w): return (await J('GET', L + '/state'))[1]['state'] == w
async def _first(S, i): q = (await S('GET', 'queue'))['answer']['items']; return q and q[0]['id'] == i
async def _res(W, name): return any(b['name'] == name and b['outcome'] for b in (await W('GET', 'batches'))[1]['items'])
try: asyncio.run(main())
finally:
    for p in run.values(): p.kill(); p.wait()
    shutil.rmtree(D, ignore_errors=True)
print(f'\n{n - len(bad)} of {n} right'); [print('BAD:', b) for b in bad]; sys.exit(bool(bad))
