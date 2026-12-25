#!/usr/bin/env python3
"""The connection program: logins, rights, queue, log, and the connections to other services. Runs next to web.py.
python3 api.py            on the Pi
python3 api.py virtual    with the pretend machine (web.py virtual starts it by itself)
Phones and apps at home: https://<name of the Pi>.local:8643    The touchscreen reaches it through web.py."""
import asyncio, json, os, ssl, sys, time, secrets, socket, hashlib
from aiohttp import web, WSMsgType
from raus.store import Store
from raus.keys import Machine, Code, RIGHTS, sha
from raus.rules import No, text, fields, iso, Bucket
from raus.core import Api, Sorter, Owner, Client
from raus.link import Links, Refused, address
from raus.update import Update
HERE = os.path.dirname(os.path.abspath(__file__)); PORT, HTTPS, ADMIN = [int(x) for x in os.environ.get('RAUS_PORTS', '8642,8643,8644').split(',')]
PAGES = ('/state', '/history', '/teach', '/removed', '/net', '/net/wifi.png', '/net/page.png'); PHONE_DAYS = 180

class Gate:
    """connecting something new: one at a time, always started and approved on the machine"""
    def __init__(s, api, links): s.api, s.db, s.links = api, api.db, links; s.clear()
    def clear(s, note=None): s.code = s.want = s.job = None; s.answer = None; s.kind = None; s.service = None; s.note = note; s.ticket = None; s.end = 0
    def busy(s): return bool(s.code and s.code.alive() or s.want and time.monotonic() < s.end)
    def show(s):
        if s.want and time.monotonic() >= s.end: s.stop('Nobody answered in time.')
        if s.code and not s.code.alive() and not s.want: s.stop('The code is no longer valid.')
        w = s.want and dict(id=s.want['id'], name=s.want['name'], kind=s.want['kind'], address=s.want.get('address'), account=s.want.get('account'), rights=s.want['rights'])
        return dict(code=s.code.text if s.code and s.code.alive() else None, left=int(s.code.end - s.code.now()) if s.code and s.code.alive() else None, kind=s.kind, service=s.service, want=w, note=s.note)
    def stop(s, note=None):
        if s.answer and not s.answer.done(): s.answer.set_result(None)
        if s.job and s.job is not asyncio.current_task(): s.job.cancel()
        t = s.ticket if s.ticket and s.ticket['state'] == 'approved' else None; s.clear(note); s.ticket = t
    # at home
    def open(s): s.stop(); s.kind = 'home'; s.code = Code()
    async def knock(s, name, kind, rights, code=None, proof=None):
        if s.kind != 'home' or not s.code or not s.code.alive(): raise No(403, 'closed', 'First tap "Connect" on the machine.')
        if kind == 'app' and not proof: raise No(400, 'invalid', 'proof is missing.')
        c = s.code; pin = s.api.me.pin; ok = await asyncio.get_running_loop().run_in_executor(None, lambda: c.right(code if kind == 'phone' else None, proof, pin))
        if not ok: s.db.note(name, 'Wrong code', False); raise No(403, 'wrong_code', 'Wrong code.' if c.alive() else 'Wrong code too many times. Make a new one on the machine.')
        s.want = dict(id=secrets.token_hex(8), name=name, kind=kind, rights=rights); s.end = time.monotonic() + 300; s.ticket = dict(key=secrets.token_urlsafe(24), state='waiting', want=s.want['id'], end=time.monotonic() + 600); return s.ticket['key']
    def collect(s, ticket):
        t = s.ticket
        if not t or not secrets.compare_digest(str(ticket).encode(), t['key'].encode()) or time.monotonic() > t['end']: return dict(state='declined')
        if t['state'] != 'approved': return dict(state='waiting')
        s.ticket = None; return dict(state='approved', client=t['client'], key=t['secret'], rights=t['rights'])
    # on the internet
    async def call(s, origin):
        s.stop(); s.kind = 'internet'; s.service = dict(address=origin, name=None); d = await s.links.discover(origin); s.service = dict(address=origin, name=d['name']); s.code = Code(); s.job = asyncio.create_task(s._pair(origin, d))
    async def _pair(s, origin, d):
        async def claimed(account):
            s.code.spend(); s.want = dict(id=secrets.token_hex(8), name=d['name'], kind='service', address=origin, account=account, rights=d['rights']); s.end = time.monotonic() + 300; s.answer = asyncio.get_running_loop().create_future(); return await s.answer
        try:
            r = await s.links.pair(origin, d['socket'], s.code.text, s.code.LIFE, claimed)
            if r is None: s.clear(s.note); return
            old = s.db.one("SELECT id FROM clients WHERE kind='service' AND address=?", origin)
            if old: await s.links.drop(old['id'])
            s.save(dict(kind='service', name=d['name'], address=origin, socket=d['socket'], account=(s.want or {}).get('account')), r, id=old and old['id']); s.clear(d['name'] + ' is connected.')
        except asyncio.CancelledError: raise
        except (Refused, No) as e: s.clear(str(e))
        except Exception as e: print('pair:', type(e).__name__, e, flush=True); s.clear('No contact with the service.')
    def save(s, c, rights, key=None, id=None):
        id = id or 'c_' + secrets.token_hex(6); s.db.run('DELETE FROM clients WHERE id=?', id); s.db.put('clients', id=id, rights=json.dumps(sorted(rights)), key_hash=sha(key) if key else None, created=time.time(), seen=time.time(), acked=s.api.newest(), **c)
        s.db.note('Owner', f"Connected {c['name']}: " + (', '.join(sorted(rights)) or 'no rights'))
        if c['kind'] == 'service': s.links.add(id)
        return id
    def decide(s, id, rights):
        """the owner has tapped Approve or Decline"""
        w = s.want
        if not w or w['id'] != id or time.monotonic() >= s.end: raise No(409, 'gone', 'This request is no longer there.')
        if rights is not None: rights = set(RIGHTS) if w['kind'] == 'phone' else good(rights)
        if rights is None: s.db.note('Owner', f"Declined {w['name']}")
        if w['kind'] == 'service': s.answer.set_result(rights); s.end = time.monotonic() + 30; return
        if rights is None: s.clear(); return
        key = secrets.token_urlsafe(32); c = s.save(dict(kind=w['kind'], name=w['name']), rights, key); t = s.ticket; t.update(state='approved', secret=f'{c}.{key}', client=c, rights=sorted(rights)); s.clear(w['name'] + ' is connected.'); s.ticket = t
def good(rights):
    if not isinstance(rights, list) or any(r not in RIGHTS for r in rights): raise No(400, 'invalid', 'Unknown right.')
    return set(rights)

class Program:
    def __init__(s, folder, virtual=False):
        s.virtual = virtual; s.folder = folder; s.db = Store(folder); s.me = Machine(folder); s.api = Api(s.db, s.me, Sorter(PORT), folder); s.links = Links(s.api, test=virtual); s.gate = Gate(s.api, s.links); s.up = Update(s.api, virtual); s.api.version = s.up.version; s.slow = Bucket(3, 20); s.sockets = {}
    def by(s, key, kinds):
        """who has this key?"""
        id, _, k = str(key or '')[:200].partition('.'); r = s.db.one('SELECT * FROM clients WHERE id=?', id)
        if not r or not r['key_hash'] or r['kind'] not in kinds or not secrets.compare_digest(sha(k), r['key_hash']): return None
        if r['kind'] == 'phone' and time.time() - r['seen'] > PHONE_DAYS * 86400: return None
        if time.time() - r['seen'] > 60: s.db.run('UPDATE clients SET seen=? WHERE id=?', time.time(), id)
        return Client(r)
    # ---- the Connections part of the page: for the touchscreen and approved phones
    def panel(s, who):
        q = [dict(id=x['id'], name=x['name'], profile=x['profile'], mine=x['owner'] is None, settings=json.loads(x['settings'])) for x in s.api.queue()]
        c = [dict(id=r['id'], kind=r['kind'], name=r['name'], address=r['address'], account=r['account'], rights=json.loads(r['rights']), seen=r['seen'], me=r['id'] == who.id, online=r['id'] in s.links.online or r['id'] in s.sockets or (r['kind'] == 'phone' and time.time() - r['seen'] < 90), why=s.links.why.get(r['id'])) for r in s.db.all('SELECT * FROM clients ORDER BY created')]
        return dict(gate=s.gate.show(), clients=c, queue=q, update=s.up.show(), remote_off=s.db.get('remote_off', False), names=RIGHTS, address=os.environ.get('RAUS_ADDRESS') or f'https://{socket.gethostname()}.local:{HTTPS}', fingerprint=s.me.pin, id=s.me.id, screen=who.kind == 'screen', test=s.virtual)
    async def admin(s, who, what, d):
        if what == 'open': s.gate.open()
        elif what == 'check': await s.up.check()
        elif what == 'install': await s.up.install(d.get('version')); s.db.note(who.name, f"Install {d.get('version')}")
        elif what == 'connect': await s.gate.call(address(d.get('address'), s.virtual))
        elif what == 'close': s.gate.stop()
        elif what == 'approve': s.gate.decide(d.get('id'), d.get('rights') if d.get('rights') is not None else [])
        elif what == 'decline': s.gate.decide(d.get('id'), None)
        elif what == 'remote': off = d.get('off') is True; s.db.set('remote_off', off); s.db.note(who.name, 'Remote control ' + ('off' if off else 'on'))
        elif what in ('remove', 'rights'):
            r = s.db.one('SELECT * FROM clients WHERE id=?', d.get('client'))
            if not r: raise No(404, 'not_found', 'This is no longer connected.')
            if what == 'rights':
                if r['kind'] == 'phone': raise No(400, 'invalid', 'A phone always has full control. Remove it instead.')
                n = good(d.get('rights')); s.db.run('UPDATE clients SET rights=? WHERE id=?', json.dumps(sorted(n)), r['id']); s.db.note(who.name, f"Rights of {r['name']}: " + (', '.join(sorted(n)) or 'none'))
            else:
                s.db.run('DELETE FROM clients WHERE id=?', r['id']); s.db.run('DELETE FROM queue WHERE owner=?', r['id']); s.db.note(who.name, f"Removed {r['name']}"); s.api.moved(); await s.links.drop(r['id'])
                for w in list(s.sockets.get(r['id'], ())): await w.close(code=4001, message=b'removed')
        elif what in ('next', 'queue', 'unqueue', 'again'):
            i = dict(id=str(d.get('cmd') or secrets.token_hex(12))); f = lambda *k: {x: d[x] for x in k if d.get(x) is not None}
            m, p, b = dict(next=('POST', 'queue/next', f('item')), queue=('POST', 'queue', f('name', 'profile')), unqueue=('DELETE', f"queue/{d.get('item')}", {}), again=('POST', 'again', f('batch', 'profile', 'force')))[what]
            code, a = await s.api.call(who, m, p, {**i, **b})
            if code >= 400: raise No(code, a['error']['code'], a['error']['message'])
        else: raise No(404, 'not_found', 'Unknown address.')
        return dict(ok=True)
    async def link(s, q, who):
        what = q.match_info['what']
        try:
            if q.method == 'GET':
                if what == 'state': return web.json_response(s.panel(who))
                if what == 'log': return web.json_response([dict(at=iso(r['at']), who=r['who'], what=r['what'], ok=bool(r['ok'])) for r in s.db.all('SELECT * FROM log ORDER BY n DESC LIMIT 100')])
                raise No(404, 'not_found', 'Unknown address.')
            return web.json_response(await s.admin(who, what, await body(q)))
        except No as e: return web.json_response(dict(error=e.text, code=e.code), status=e.status)
    def inside(s):
        """only from web.py on the same computer"""
        a = web.Application(client_max_size=16384)
        async def f(q):
            if q.headers.get('Origin') or q.headers.get('Host') != f'127.0.0.1:{ADMIN}': return web.json_response(dict(error='not here'), status=403)
            return await s.link(q, Owner())
        a.router.add_route('*', '/link/{what}', f); return a
    # ---- the door at home
    def outside(s):
        a = web.Application(client_max_size=16384, middlewares=[s.guard]); r = a.router
        r.add_get('/', s.front); [r.add_get('/' + f, lambda q, f=f: web.FileResponse(os.path.join(HERE, f), headers={'Cache-Control': 'max-age=604800'})) for f in ('inter.woff2', 'hero.jpg')]; r.add_get('/films/{f:[a-z0-9_]+\\.mp4}', s.film); r.add_route('*', '/link/{what}', s.phone_link); r.add_post('/hello', s.phone_hello); r.add_post('/hello/wait', s.phone_wait)
        r.add_get('/v1/pair', s.pair_info); r.add_post('/v1/pair', s.pair); r.add_post('/v1/pair/wait', s.pair_wait); r.add_get('/v1/events', s.events); r.add_route('*', '/v1/{path:.+}', s.v1); r.add_route('*', '/{page:.+}', s.phone); return a
    @web.middleware
    async def guard(s, q, handler):
        try: r = await handler(q)
        except No as e: r = web.json_response(e.body(), status=e.status)
        except web.HTTPException as e: r = web.json_response(dict(error=dict(code='invalid', message=e.reason)), status=e.status)
        if not r.prepared: r.headers.update({'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY', 'Referrer-Policy': 'no-referrer', 'Content-Security-Policy': "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"}); r.headers.setdefault('Cache-Control', 'no-store')
        return r
    def stranger(s, q):
        if not s.slow.ok(q.remote, time.monotonic()): raise No(429, 'too_many', 'Too many attempts. Wait a moment.')
    def phone_of(s, q):
        c = s.by(q.cookies.get('raus'), ('phone',))
        if not c: return None
        if q.method != 'GET' and (q.headers.get('Origin', '').partition('//')[2] != q.headers.get('Host') or q.content_type != 'application/json'): raise No(403, 'not_allowed', 'Not allowed.')
        return Owner(c.id, c.name)
    async def film(s, q):
        f = os.path.join(HERE, 'films', q.match_info['f'])
        if not os.path.exists(f): raise No(404, 'not_found', 'No such film.')
        return web.FileResponse(f, headers={'Cache-Control': 'max-age=86400'})
    async def front(s, q): return web.FileResponse(os.path.join(HERE, 'page.html' if s.phone_of(q) else 'connect.html'))
    async def phone_link(s, q):
        o = s.phone_of(q)
        if not o: s.stranger(q); raise No(401, 'login', 'Connect this phone first.')
        return await s.link(q, o)
    async def phone_hello(s, q):
        s.stranger(q); d = await body(q)
        if q.headers.get('Origin', '').partition('//')[2] != q.headers.get('Host'): raise No(403, 'not_allowed', 'Not allowed.')
        return web.json_response(dict(ticket=await s.gate.knock(text(d.get('name') or 'Phone', 'name', 40), 'phone', sorted(RIGHTS), code=d.get('code'))))
    async def phone_wait(s, q):
        d = await body(q); a = s.gate.collect(d.get('ticket'))
        if a['state'] != 'approved': s.stranger(q)
        r = web.json_response(dict(state=a['state']))
        if a['state'] == 'approved': r.set_cookie('raus', a['key'], max_age=PHONE_DAYS * 86400, httponly=True, secure=True, samesite='Strict', path='/')
        return r
    async def phone(s, q):
        """an approved phone sees the same page as the touchscreen"""
        p = '/' + q.match_info['page']; o = s.phone_of(q)
        if not o: s.stranger(q); raise No(401, 'login', 'Connect this phone first.')
        if q.method == 'GET' and (p in PAGES or p in ('/cam/A', '/cam/B') or p[:7] == '/teach/' and p[7:].isdigit() or p[:9] == '/removed/' and p[9:].isalnum()): b, code, kind = await s.api.sorter.ask('GET', p, raw=True); return web.Response(body=b, status=code, content_type=kind)
        if q.method == 'POST' and p in ('/start', '/stop', '/answer', '/settings', '/trays', '/profile', '/taught', '/choose', '/pretend', '/setup', '/power', '/net', '/prefs', '/screen'):
            d = await body(q)
            if p == '/start': d = {k: d[k] for k in ('job', 'batch', 'profile', 'name', 'force') if k in d}; d['by'] = o.name
            if p != '/trays': s.db.note(o.name, f"{p[1:]} {d.get('job') or ''}".strip())
            return web.json_response(await s.api.sorter.ask('POST', p, d))
        raise No(404, 'not_found', 'Unknown address.')
    # ---- apps at home
    def app_of(s, q):
        h = q.headers.get('Authorization', ''); c = s.by(h[7:], ('app',)) if h.startswith('Bearer ') else None
        if not c: s.stranger(q); raise No(401, 'login', 'A valid key is needed.')
        return c
    async def pair_info(s, q): s.stranger(q); g = s.gate; o = g.kind == 'home' and g.code and g.code.alive(); return web.json_response(dict(open=bool(o), salt=g.code.salt if o else None, machine=s.me.id, name=s.db.get('name', 'RAUS'), fingerprint=s.me.pin))
    async def pair(s, q): s.stranger(q); d = await body(q); fields(d, ('name', 'rights', 'proof'), ('name', 'rights', 'proof')); return web.json_response(dict(ticket=await s.gate.knock(text(d['name'], 'name', 40, False), 'app', sorted(good(d['rights'])), proof=str(d['proof']))))
    async def pair_wait(s, q):
        a = s.gate.collect((await body(q)).get('ticket'))
        if a['state'] != 'approved': s.stranger(q)
        return web.json_response(a)
    async def v1(s, q):
        c = s.app_of(q); d = await body(q) if q.method != 'GET' else None; code, a = await s.api.call(c, q.method, q.match_info['path'] + ('?' + q.query_string if q.query_string else ''), d)
        return web.Response(body=a[1], content_type=a[0]) if isinstance(a, tuple) else web.json_response(a, status=code)
    async def events(s, q):
        c = s.app_of(q); new = s.api.newest()
        try: seq = min(new, max(0, int(q.query.get('after', new))))
        except ValueError: raise No(400, 'invalid', 'after must be a number.')
        if len(s.sockets.get(c.id, ())) >= 5: raise No(429, 'too_many', 'At most 5 open connections.')
        w = web.WebSocketResponse(heartbeat=20, max_msg_size=4096); await w.prepare(q); s.sockets.setdefault(c.id, set()).add(w); wake = asyncio.Event(); quick = []
        def tap(e):
            if e['seq'] is None: quick[:] = [e]
            wake.set()
        async def send():
            await w.send_json(dict(type='online', seq=new, missed=seq + 1 < s.api.oldest(), rights=sorted(c.rights), status=s.api.status() if 'status.read' in c.rights else None)); s.api.taps.add(tap); await s.links.send(w, c.id, seq, wake, quick)
        t = asyncio.create_task(send())
        try:
            async for m in w: pass                         # nothing is received here: commands are normal requests
        finally:
            s.api.taps.discard(tap); t.cancel(); await asyncio.gather(t, return_exceptions=True); s.sockets[c.id].discard(w)
            if not s.sockets[c.id]: del s.sockets[c.id]
        return w
    # ----
    async def run(s, ready=None):
        t = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); t.minimum_version = ssl.TLSVersion.TLSv1_3; t.load_cert_chain(s.me.certfile, s.me.keyfile); R = [web.AppRunner(s.inside(), access_log=None), web.AppRunner(s.outside(), access_log=None)]
        for r in R: await r.setup()
        await web.TCPSite(R[0], '127.0.0.1', ADMIN).start(); await web.TCPSite(R[1], '127.0.0.1' if s.virtual else '0.0.0.0', HTTPS, ssl_context=t).start()
        s.api.emit('machine.online', dict(name=s.db.get('name', 'RAUS'))); s.links.begin(); w = asyncio.create_task(s.api.watch()); h = asyncio.create_task(s.up.hourly()) if s.up.run else None; print(f'Connections: https://localhost:{HTTPS}', flush=True)
        try:
            while True: await asyncio.get_running_loop().run_in_executor(None, lambda: None); s.api.clean(); await asyncio.sleep(3600)
        finally:
            [x.cancel() for x in (w, h) if x]; await asyncio.gather(*[x for x in (w, h) if x], return_exceptions=True); await s.links.close(); await s.api.sorter.close()
            for r in R: await r.cleanup()
async def body(q):
    if q.content_type != 'application/json': raise No(415, 'invalid', 'Send JSON.')
    try: d = json.loads(await q.text() or '{}', parse_constant=lambda x: None)
    except (ValueError, RecursionError): raise No(400, 'invalid', 'This is not JSON.')
    if not isinstance(d, dict): raise No(400, 'invalid', 'Send a JSON object.')
    return d
def folder(virtual): return os.environ.get('RAUS_DATA') or os.path.join(os.path.expanduser('~'), '.raus_pretend' if virtual else '.raus')
if __name__ == '__main__':
    v = 'virtual' in sys.argv; f = folder(v); os.makedirs(f, exist_ok=True)
    if os.name != 'nt': os.chmod(f, 0o700)
    try: asyncio.run(Program(f, v).run())
    except KeyboardInterrupt: pass
