"""The API itself: the same requests, rights and events for every service, whether it is at home or on the internet."""
import asyncio, json, os, time, secrets, shutil, re, aiohttp
from .rules import No, text, fields, command_id, settings, extra, when, iso, Bucket
from .keys import RIGHTS, sha
VERSION = '1.0'
NEED = {'machine.online': 'status.read', 'batch.countdown': 'status.read', 'batch.started': 'status.read', 'batch.progress': 'status.read', 'batch.cancelled': 'status.read',
        'batch.finished': 'results.read', 'pictures.ready': 'pictures.read', 'queue.changed': 'status.read', 'queue.waiting': 'status.read',
        'profile.changed': 'status.read', 'health.changed': 'health.read', 'error.raised': 'health.read', 'error.cleared': 'health.read'}
SAY = dict(busy='The machine is busy.', not_calibrated='The machine must be calibrated first.', compressor_resting='The compressor is too hot and rests for up to 15 minutes.', used='This batch was already started.', unknown_profile='This bean profile does not exist.', profile_not_ready='The machine has not seen these beans yet. They must be taught at the machine first.')
OWN = ('target_rate', 'strict', 'stop_after')
ORDER = ('name', 'profile', 'settings', 'external_ref', 'metadata')

class Owner:
    """the touchscreen, or a phone that was approved as control page"""
    def __init__(s, id=None, name='Touchscreen'): s.id, s.name, s.rights, s.kind, s.address = id, name, set(RIGHTS), 'phone' if id else 'screen', None
class Client:
    def __init__(s, r): s.id, s.kind, s.name, s.address, s.rights, s.r = r['id'], r['kind'], r['name'], r['address'], set(json.loads(r['rights'])) & set(RIGHTS), r
HAND = ('screen', 'phone')                                # somebody the owner has let in completely

class Sorter:
    """the few things the API program can ask of the sorting program"""
    def __init__(s, port): s.url = f'http://127.0.0.1:{port}'; s.http = None
    async def ask(s, method, path, body=None, raw=False):
        s.http = s.http or aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5))
        try:
            async with s.http.request(method, s.url + path, json=body if method == 'POST' else None) as r: return (await r.read(), r.status, r.content_type) if raw else await r.json()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError): raise No(503, 'machine_offline', 'The sorting program does not answer.')
    async def close(s):
        if s.http: await s.http.close()

class Api:
    def __init__(s, store, machine, sorter, folder):
        s.db, s.me, s.sorter, s.dir = store, machine, sorter, folder; s.state = None; s.version = '0.0.0'; s.lock = asyncio.Lock(); s.taps = set(); s.bucket = Bucket(20, 60); s.free = 0; s.said = None; s.clock = {}; s.misses = 0
        s.limits = {}; s.live = dict(id=None, phase=None, at=0); s.error = store.get('error'); s.health = store.get('health'); s.known = store.get('profiles')
    # ---- events
    def emit(s, type, data, owner=None, keep=True):
        e = dict(id=secrets.token_hex(12), seq=None, type=type, at=time.time(), need=NEED[type], owner=owner, data=data)
        if keep: e['seq'] = s.db.run('INSERT INTO events (id,type,at,need,owner,data) VALUES (?,?,?,?,?,?)', e['id'], type, e['at'], e['need'], owner, json.dumps(data)).lastrowid
        for f in list(s.taps): f(e)
    def view(s, e, c):
        """an event as this service may see it, or nothing"""
        if e['need'] not in c.rights: return None
        d = json.loads(e['data']) if isinstance(e['data'], str) else e['data']
        return dict(id=e['id'], seq=e['seq'], type=e['type'], at=iso(e['at']), machine=s.me.id, data=s.hide(d, e['owner'], c))
    @staticmethod
    def hide(d, owner, c):
        """what a service attached to its batch is only for that service"""
        return d if owner is not None and owner == c.id else {k: v for k, v in d.items() if k not in ('external_ref', 'metadata')}
    def since(s, seq, most=50): return s.db.all('SELECT * FROM events WHERE seq>? ORDER BY seq LIMIT ?', seq, most)
    def newest(s): return s.db.one('SELECT max(seq) m FROM events')['m'] or 0
    def oldest(s): return s.db.one('SELECT min(seq) m FROM events')['m'] or 0
    # ---- how things look from outside
    def batch(s, b, c):
        d = json.loads(b['data']) if b['data'] else {}
        return s.hide(dict(id=b['id'], name=b['name'], profile=b['profile'], external_ref=b['ref'], metadata=json.loads(b['meta']) if b['meta'] else None, outcome=b['outcome'], started_at=iso(b['started']), ended_at=iso(b['ended']), **d), b['owner'], c)
    @staticmethod
    def item(q): return dict(id=q['id'], name=q['name'], profile=q['profile'], settings=json.loads(q['settings']), external_ref=q['ref'], metadata=json.loads(q['meta']) if q['meta'] else None, created_at=iso(q['created']))
    @staticmethod
    def profile(p): return dict(id=p['id'], name=p['name'], ready=p['ready'], settings=p['settings'], updated_at=iso(p['updated']))
    def queue(s): return s.db.all('SELECT * FROM queue ORDER BY pos')
    def profiles(s): return [s.profile(x) for x in (s.state or {}).get('profiles', [])]
    def busy(s): return bool(s.state) and s.state['state'] in ('countdown', 'starting', 'running', 'stopping')
    @staticmethod
    def progress(t): n = t.get('batch_now') or {}; return dict(beans=n.get('beans', 0), removed=n.get('quakers', 0), beans_per_second=n.get('rate', 0), seconds=n.get('seconds', 0))
    @staticmethod
    def condition(t): return dict(calibrated=bool(t['ready']), compressor='resting' if t.get('resting') else 'hot' if t.get('hot') else 'ok')
    def status(s):
        t = s.state
        if not t: return dict(state='offline')
        word = 'maintenance' if s.busy() and t['job'] != 'sort' else {'done': 'idle', 'running': 'sorting'}.get(t['state'], t['state'])
        o = dict(state=word, remote_allowed=not s.db.get('remote_off', False), queue_length=len(s.queue()), batch=None)
        if t['job'] == 'sort' and s.busy(): o['batch'] = dict(id=t['batch_id'], name=t['batch'], countdown=t.get('countdown'), **s.progress(t))
        return o
    # ---- requests
    async def call(s, c, method, path, body=None, link=False):
        """returns (status, answer). The answer is an object, or (kind, bytes) for a picture"""
        try:
            if not s.bucket.ok(c.id or 'screen', time.monotonic()): raise No(429, 'too_many', 'Too many requests. Wait a moment.')
            if method == 'GET': return 200, s.read(c, path)
            if method not in ('POST', 'PATCH', 'PUT', 'DELETE'): raise No(405, 'invalid', 'Unknown method.')
            async with s.lock: return await s.write(c, method, path, body, link)
        except No as e:
            if method != 'GET' and e.status != 429: s.db.note(c.name, f'{method} {path[:80]}: {e.code}', False)
            return e.status, e.body()
    def may(s, c, right):
        if right not in c.rights: raise No(403, 'not_allowed', f'This service does not have the right "{right}".')
    def read(s, c, path):
        path, _, query = path.partition('?'); p = path.strip('/').split('/'); arg = dict(x.split('=', 1) for x in query.split('&') if '=' in x)
        if p == ['machine']: return dict(id=s.me.id, name=s.db.get('name', 'RAUS'), api=VERSION, software=s.version, limits=s.limits, rights=sorted(c.rights), seq=s.newest(), time=iso(time.time()))
        if p == ['status']: s.may(c, 'status.read'); return s.status()
        if p == ['health']:
            s.may(c, 'health.read'); t = s.state; h = s.db.one('SELECT sum(ended-started) h FROM batches WHERE ended IS NOT NULL')['h'] or 0
            return dict(online=bool(t), **(s.condition(t) if t else {}), pressure_bar=(t or {}).get('bar'), error=s.error, sorting_hours=round(h / 3600, 1), free_disk_gb=round(s.free / 1e9, 1))
        if p == ['queue']: s.may(c, 'status.read'); return dict(items=[s.hide(s.item(q), q['owner'], c) for q in s.queue()])
        if p == ['profiles']: s.may(c, 'status.read'); return dict(items=s.profiles(), chosen=(s.state or {}).get('profile'))
        if p == ['batches']:
            s.may(c, 'results.read')
            try: most = min(100, max(1, int(arg.get('limit', 50))))
            except ValueError: raise No(400, 'invalid', 'limit must be a number.')
            b = s.db.one('SELECT created FROM batches WHERE id=?', arg['before']) if 'before' in arg else None
            return dict(items=[s.batch(x, c) for x in s.db.all('SELECT * FROM batches WHERE created<? ORDER BY created DESC LIMIT ?', b['created'] if b else 1e12, most)])
        if p[0] == 'batches' and len(p) in (2, 3, 4):
            b = s.db.one('SELECT * FROM batches WHERE id=?', p[1]); s.may(c, 'results.read' if len(p) == 2 else 'pictures.read')
            if not b or len(p) > 2 and p[2] != 'pictures': raise No(404, 'not_found', 'No such batch.')
            if len(p) == 2: return s.batch(b, c)
            d = os.path.join(s.dir, 'pictures', b['id'])
            if len(p) == 3:
                out = []
                try:
                    with open(os.path.join(d, 'list.jsonl'), encoding='utf-8') as f:
                        for l in f:
                            try: out.append(json.loads(l))
                            except ValueError: pass
                except OSError: pass
                return dict(items=out)
            if not re.fullmatch(r'[0-9]{5,6}[AB]', p[3]): raise No(404, 'not_found', 'No such picture.')
            try:
                with open(os.path.join(d, p[3] + '.jpg'), 'rb') as f: return 'image/jpeg', f.read()
            except OSError: raise No(404, 'not_found', 'This picture was deleted or never saved.')
        raise No(404, 'not_found', 'Unknown address.')
    async def write(s, c, method, path, body, link):
        body = {} if body is None else body; p = path.strip('/').split('/')
        if not isinstance(body, dict): raise No(400, 'invalid', 'Send a JSON object.')
        i = command_id(body.get('id')); h = sha(json.dumps([method, path, body], sort_keys=True)); old = s.db.one('SELECT * FROM commands WHERE client=? AND id=?', c.id or '', i)
        if old:                                           # sent twice, for example after a broken connection: same answer, nothing is done again
            if old['hash'] != h: raise No(409, 'id_used', 'This id was already used for another command.')
            return old['status'], json.loads(old['body'])
        b = {k: v for k, v in body.items() if k != 'id'}; stop = (method, p) == ('POST', ['stop'])
        if s.db.get('remote_off', False) and c.kind not in HAND and not stop: raise No(403, 'remote_off', 'Remote control is switched off on the machine.')
        start = method == 'POST' and p in (['batches'], ['queue', 'next']); exp = b.pop('expires_at', None)
        if exp is None and link and start: raise No(400, 'invalid', 'expires_at is missing.')
        if exp is not None and not stop:                  # judged by the clock of the service: the clock of the machine may be wrong
            left = when(exp) - (time.time() + s.clock.get(c.id, 0))
            if left < 0: raise No(409, 'expired', 'This command came too late.')
            if left > 60: raise No(400, 'out_of_range', 'expires_at may be at most 60 seconds ahead.')
        r = await s.do(c, method, p, b, i); s.db.run('INSERT INTO commands VALUES (?,?,?,?,?,?)', c.id or '', i, h, r[0], json.dumps(r[1]), time.time()); s.db.note(c.name, f'{method} {path[:80]}'); return r
    async def do(s, c, method, p, b, i):
        if (method, p) == ('POST', ['stop']): s.may(c, 'run.stop'); fields(b, ()); await s.sorter.ask('POST', '/stop', {}); return 200, dict(ok=True)
        if (method, p) == ('POST', ['batches']): s.may(c, 'run.start'); fields(b, ORDER); return await s.start(c, None if c.kind in HAND else c.id, s.order(b), i)
        if (method, p) == ('POST', ['queue', 'next']):
            s.may(c, 'run.start'); fields(b, ('item',), ('item',)); q = s.queue()
            if not q: raise No(409, 'queue_empty', 'The queue is empty.')
            if q[0]['id'] != b['item']: raise No(409, 'not_next', 'Another batch is first in the queue now.')
            return await s.start(c, q[0]['owner'], q[0], i, q[0])
        if (method, p) == ('POST', ['queue']):
            s.may(c, 'queue.write'); fields(b, ORDER); o = s.order(b)
            if len(s.queue()) >= 100: raise No(409, 'queue_full', 'The queue is full, at most 100 batches.')
            q = dict(id='q_' + sha(f'{c.id} {i}')[:14], pos=(s.db.one('SELECT max(pos) m FROM queue')['m'] or 0) + 1, owner=None if c.kind in HAND else c.id, created=time.time(), **o); s.db.put('queue', **q); s.moved(); return 201, s.item(q)
        if p[0] == 'queue' and len(p) == 2 and method in ('PATCH', 'DELETE'):
            s.may(c, 'queue.write'); q = s.db.one('SELECT * FROM queue WHERE id=?', p[1])
            if not q or (q['owner'] != c.id and c.kind not in HAND): raise No(404, 'not_found', 'No such batch in your queue.')
            if method == 'DELETE': fields(b, ()); s.db.run('DELETE FROM queue WHERE id=?', p[1]); s.moved(); return 200, dict(ok=True)
            fields(b, ORDER + ('position',)); new = dict(q)
            if set(b) - {'position'}:
                have = {k: v for k, v in s.item(q).items() if k in ORDER}
                have.update({k: v for k, v in b.items() if k != 'position'}); new.update(s.order(have))
            if 'position' in b:
                n = b['position']; r = [x for x in s.queue() if x['id'] != p[1]]
                if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= len(r) + 1: raise No(400, 'out_of_range', f'position must be between 1 and {len(r) + 1}.')
                lo = r[n - 2]['pos'] if n > 1 else (r[0]['pos'] - 2 if r else 0); hi = r[n - 1]['pos'] if n <= len(r) else lo + 2; new['pos'] = (lo + hi) / 2
            s.db.run('UPDATE queue SET pos=?,name=?,ref=?,meta=?,profile=?,settings=? WHERE id=?', new['pos'], new['name'], new['ref'], new['meta'], new['profile'], new['settings'], p[1]); s.moved(); return 200, s.item(new)
        if (method, p) == ('POST', ['again']) and c.kind in HAND:                         # after "wrong profile": the same batch with another profile, or in spite of the colour
            r = s.db.one('SELECT * FROM batches WHERE id=?', b.get('batch'))
            if not r: raise No(404, 'not_found', 'No such batch.')
            o = s.order({k: v for k, v in dict(name=r['name'], profile=b.get('profile') or r['profile']).items() if v}); return await s.start(c, r['owner'], dict(o, ref=r['ref'], meta=r['meta']), i, force=b.get('force') is True)
        if p[0] == 'profiles' and len(p) == 2 and method in ('PUT', 'DELETE'):
            s.may(c, 'profiles.write'); have = s.find(p[1])
            if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,59}', p[1]): raise No(400, 'invalid', 'A profile id is made of small letters, digits and -.')
            if method == 'DELETE':
                if not have: raise No(404, 'not_found', 'No such profile.')
                fields(b, ()); await s.sorter.ask('POST', '/profile', dict(id=p[1], remove=True)); await s.look(); return 200, dict(ok=True)
            fields(b, ('name', 'settings'), () if have else ('name',)); x = dict(id=p[1], settings=settings(b.get('settings') or {}, s.limits))
            if b.get('name') is not None: x['name'] = text(b['name'], 'name', 60, False)
            if not have and len(s.profiles()) >= 200: raise No(409, 'too_many', 'At most 200 bean profiles.')
            r = await s.sorter.ask('POST', '/profile', x)
            if r.get('error'): raise No(400, 'invalid', r['error'])
            await s.look(); return 200, s.profile(s.find(p[1]))
        raise No(404, 'not_found', 'Unknown address.')
    def find(s, id): return next((x for x in (s.state or {}).get('profiles', []) if x['id'] == id), None)
    def order(s, b):
        """a wished batch, checked. Without a profile it gets the one that is chosen on the machine now. settings: only what should differ from the profile"""
        ref, meta = extra(b); prof = b.get('profile') or (s.state or {}).get('profile'); r = s.find(prof)
        if prof and not r: raise No(400, 'unknown_profile', SAY['unknown_profile'])
        if not r or not r['ready']: raise No(409, 'profile_not_ready', SAY['profile_not_ready'])
        v = settings(b.get('settings') or {}, s.limits); return dict(name=text(b.get('name') or '', 'name', 60), ref=ref, meta=json.dumps(meta) if meta is not None else None, profile=prof, settings=json.dumps(v))
    def moved(s): q = s.queue(); s.emit('queue.changed', dict(length=len(q), first=q[0]['id'] if q else None))
    async def start(s, c, owner, o, i, item=None, force=False):
        bid = 'b_' + sha(f'{c.id} {i}')[:14]; ans = (202, dict(batch=bid, countdown=0 if c.kind == 'screen' else 5))
        if s.db.one('SELECT 1 FROM batches WHERE id=?', bid): return ans                 # this program was cut off right after starting it
        s.db.put('batches', id=bid, owner=owner, name=o['name'], ref=o['ref'], meta=o['meta'], profile=o['profile'], created=time.time(), item=json.dumps(item) if item else None)
        try: r = await s.sorter.ask('POST', '/start', dict(job='sort', batch=o['name'], id=bid, by=None if c.kind == 'screen' else c.name, use=json.loads(o['settings']), profile=o['profile'], force=force))
        except No: s.db.run('DELETE FROM batches WHERE id=?', bid); raise
        if r.get('error'): s.db.run('DELETE FROM batches WHERE id=?', bid); raise No(409, r.get('code') or 'busy', SAY.get(r.get('code'), r['error']))
        if item: s.db.run('DELETE FROM queue WHERE id=?', item['id']); s.moved()
        return ans
    # ---- watching the machine: what happens there becomes events, no matter who caused it
    async def watch(s):
        while True:
            try:
                async with s.lock: await s.look()
            except asyncio.CancelledError: raise
            except No: pass
            except Exception as e: print('watch:', type(e).__name__, e, flush=True)
            await asyncio.sleep(.25)
    def trouble(s, m):
        if m == s.error: return
        if s.error: s.emit('error.cleared', dict(message=s.error))
        if m: s.emit('error.raised', dict(message=m))
        s.error = m; s.db.set('error', m)
    async def look(s):
        try: t = await s.sorter.ask('GET', '/state')
        except No:
            s.misses += 1
            if s.misses == 8: s.state = None; s.trouble('The sorting program does not answer.')
            return
        s.misses = 0; s.state = t; s.limits = {k: tuple(t['limits'][k]) for k in OWN}; new = {x['id']: s.profile(x) for x in t['profiles']}
        if s.known != new:
            for i in {**(s.known or {}), **new}:
                if s.known is not None and s.known.get(i) != new.get(i): s.emit('profile.changed', dict(new[i], deleted=False) if i in new else dict(id=i, deleted=True))
            s.known = new; s.db.set('profiles', new)
        h = s.condition(t)
        if h != s.health: s.health = h; s.db.set('health', h); s.emit('health.changed', h)
        s.trouble(t['error']); bid = t['batch_id'] if t['job'] == 'sort' else None
        if bid and s.busy(): s.follow(t, bid)
        for r in await s.sorter.ask('GET', f"/results?after={s.db.get('result', 0)}"): s.finish(r)
        if not s.busy():
            for b in s.db.all('SELECT * FROM batches WHERE outcome IS NULL AND created<?', time.time() - 10):      # started, but there is no result: the power went off in between
                s.finish(dict(batch=b['id'], name=b['name'], outcome='failed', started=b['started'] or b['created'], ended=None, seconds=None, beans=None, removed=None, settings=None, pictures=0, pictures_missing=0, error='Interrupted, for example by a power cut.'))
        q = s.queue(); w = q[0]['id'] if q and not s.busy() else None
        if w != s.said:
            s.said = w
            if w: s.emit('queue.waiting', s.item(q[0]), q[0]['owner'])
    def follow(s, t, bid):
        row = s.db.one('SELECT * FROM batches WHERE id=?', bid); L = s.live
        if not row: s.db.put('batches', id=bid, name=t['batch'], profile=(t.get('using') or {}).get('id'), created=time.time()); row = s.db.one('SELECT * FROM batches WHERE id=?', bid)
        d = dict(batch=bid, name=row['name'], profile=row['profile'], external_ref=row['ref'], metadata=json.loads(row['meta']) if row['meta'] else None)
        if t['state'] == 'countdown' and L['id'] != bid: s.live = L = dict(id=bid, phase='countdown', at=0); s.emit('batch.countdown', dict(d, seconds=t['countdown']), row['owner'])
        if t['state'] in ('starting', 'running') and (L['id'], L['phase']) != (bid, 'run'):
            s.live = L = dict(id=bid, phase='run', at=0)
            if not row['started']: s.db.run('UPDATE batches SET started=? WHERE id=?', time.time(), bid); s.emit('batch.started', d, row['owner'])
        if t['state'] == 'running' and time.monotonic() - L['at'] >= 1: L['at'] = time.monotonic(); s.emit('batch.progress', dict(batch=bid, **s.progress(t)), row['owner'], keep=False)
    def finish(s, r):
        s.db.run('BEGIN')
        try: s._finish(r); s.db.run('COMMIT')
        except BaseException: s.db.run('ROLLBACK'); raise
    def _finish(s, r):
        get = lambda: s.db.one('SELECT * FROM batches WHERE id=?', r['batch']); b = get()
        if r.get('n'): s.db.set('result', r['n'])
        if not b: s.db.put('batches', id=r['batch'], name=r['name'], profile=r.get('profile'), created=r['started']); b = get()
        if b['outcome']: return
        if r['outcome'] == 'cancelled':                   # stopped during the countdown: nothing was sorted, and a batch from the queue goes back to its place
            s.db.run('DELETE FROM batches WHERE id=?', b['id'])
            if b['item']: s.db.put('queue', **json.loads(b['item'])); s.moved()
            s.emit('batch.cancelled', dict(batch=b['id'], name=b['name'], external_ref=b['ref'], metadata=json.loads(b['meta']) if b['meta'] else None), b['owner']); return
        n, x = r['beans'], r['removed']; d = dict(seconds=r['seconds'], beans=n, removed=x, removed_percent=round(100 * x / n, 1) if n else None, settings=r['settings'], pictures=r['pictures'], pictures_missing=r['pictures_missing'], error=r['error'], reason=r.get('reason'), weight_g=None)
        s.db.run('UPDATE batches SET outcome=?,started=?,ended=?,data=? WHERE id=?', r['outcome'], r['started'], r['ended'], json.dumps(d), b['id'])
        v = s.batch(get(), Owner(b['owner'])); s.emit('batch.finished', dict(batch=v.pop('id'), **v), b['owner'])
        if r['pictures']: s.emit('pictures.ready', dict(batch=b['id'], pictures=r['pictures'], pictures_missing=r['pictures_missing']), b['owner'])
    # ---- keeping the disk free
    def clean(s, days=30, least=2e9):
        s.db.tidy(); d = os.path.join(s.dir, 'pictures'); s.free = shutil.disk_usage(s.dir).free
        if not os.path.isdir(d): return
        now = s.state['batch_id'] if s.state and s.busy() else None
        for a, n in sorted((os.path.getmtime(os.path.join(d, n)), n) for n in os.listdir(d)):
            if n != now and (a < time.time() - days * 86400 or s.free < least): shutil.rmtree(os.path.join(d, n), ignore_errors=True); s.free = shutil.disk_usage(s.dir).free
