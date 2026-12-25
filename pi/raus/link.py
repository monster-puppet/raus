"""The way out: the machine calls the services on the internet that the owner has approved, and keeps that connection open."""
import asyncio, json, time, random, base64, datetime, aiohttp
from yarl import URL
from .rules import No, text, iso
from .keys import RIGHTS
from .core import Client, VERSION
class Refused(Exception): pass
def address(v, test=False):
    """only a plain https address. test: also http to this same computer, for trying things out"""
    v = str(v or '').strip()
    if len(v) > 200: raise No(400, 'invalid', 'This address is too long.')
    try: u = URL(v if '://' in v else 'https://' + v)
    except ValueError: raise No(400, 'invalid', 'This is not an address.')
    if u.user or u.password or u.query_string or u.fragment or u.path not in ('', '/') or not u.host: raise No(400, 'invalid', 'Type only the address, for example coffee.example.com')
    if u.scheme != 'https' and not (test and u.scheme == 'http' and u.host in ('localhost', '127.0.0.1')): raise No(400, 'invalid', 'Only secure addresses (https) are allowed.')
    return str(u.origin())
class Links:
    def __init__(s, api, test=False): s.api, s.db, s.me, s.test = api, api.db, api.me, test; s.task, s.online, s.why = {}, set(), {}; s.http = None
    def session(s):
        if not s.http or s.http.closed: s.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15), headers={'User-Agent': 'RAUS/' + VERSION})
        return s.http
    async def discover(s, origin):
        """asks a service how to connect to it"""
        try:
            async with s.session().get(origin + '/.well-known/raus.json', allow_redirects=False) as r:
                if r.status != 200: raise No(502, 'no_service', 'This address does not offer a connection for RAUS.')
                d = json.loads(await r.content.read(16384))
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError): raise No(502, 'no_service', 'This address could not be reached safely.')
        except ValueError: raise No(502, 'no_service', 'This address does not offer a connection for RAUS.')
        try: ws = URL(d['socket']); o = URL(origin); ok = ws.host == o.host and ws.port == o.port and ws.scheme == {'https': 'wss', 'http': 'ws'}[o.scheme]
        except Exception: ok = False
        if not ok: raise No(502, 'no_service', 'This service gives a wrong connection address.')
        want = [r for r in RIGHTS if r in (d.get('rights') or [])]; return dict(name=text(str(d.get('name') or URL(origin).host), 'name', 60) or origin, socket=str(ws), rights=want)
    async def hello(s, ws, origin):
        """both sides show who they are. Returns the first answer of the service"""
        await ws.send_json(dict(type='hello', api=VERSION, machine=s.me.id, name=s.db.get('name', 'RAUS'), public_key=s.me.public)); m = await s.hear(ws)
        if m.get('type') != 'challenge' or not isinstance(m.get('nonce'), str) or not 16 <= len(m['nonce']) <= 200: raise Refused('The service does not follow the rules for connecting.')
        await ws.send_json(dict(type='proof', signature=s.me.sign(origin, m['nonce'])))
        try: skew = datetime.datetime.fromisoformat(str(m.get('time')).replace('Z', '+00:00')).timestamp() - time.time()
        except (ValueError, OverflowError): skew = 0.
        return await s.hear(ws), skew
    @staticmethod
    async def hear(ws, wait=15):
        try: m = await asyncio.wait_for(ws.receive(), wait)
        except asyncio.TimeoutError: raise Refused('The service does not answer.')
        if m.type != aiohttp.WSMsgType.TEXT: raise Refused('The service closed the connection.')
        try: d = json.loads(m.data)
        except ValueError: raise Refused('The service sent something unreadable.')
        if not isinstance(d, dict): raise Refused('The service sent something unreadable.')
        return d
    def open(s, socket): return s.session().ws_connect(socket, heartbeat=20, max_msg_size=65536, autoclose=True)
    async def pair(s, origin, socket, code, wait, claimed):
        """shows the code to the service, waits until its user has typed it in, then asks the owner. claimed: -> rights, or None"""
        async with s.open(socket) as ws:
            m, _ = await s.hello(ws, origin)
            if m.get('type') not in ('unknown', 'ready'): raise Refused('The service refused this machine.')
            await ws.send_json(dict(type='pair', code=code, expires_in=int(wait))); m = await s.hear(ws, wait)
            if m.get('type') != 'paired': raise Refused('The service did not accept the code.')
            r = await claimed(text(str(m.get('account') or ''), 'account', 80)); await ws.send_json(dict(type='approved', rights=sorted(r)) if r is not None else dict(type='declined')); return r
    # ---- the connection that stays
    def begin(s):
        for r in s.db.all("SELECT id FROM clients WHERE kind='service'"): s.add(r['id'])
    def add(s, id):
        if id not in s.task: s.task[id] = asyncio.create_task(s.keep(id))
    async def drop(s, id):
        t = s.task.pop(id, None); s.online.discard(id); s.why.pop(id, None)
        if t: t.cancel(); await asyncio.gather(t, return_exceptions=True)
    async def close(s):
        for i in list(s.task): await s.drop(i)
        if s.http: await s.http.close()
    async def keep(s, id):
        wait = 1.
        while True:
            t = time.monotonic()
            try: await s.talk(id)
            except asyncio.CancelledError: raise
            except Refused as e: s.why[id] = str(e)
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError): s.why[id] = 'No contact with the service.'
            except Exception as e: s.why[id] = 'The connection failed.'; print('link:', type(e).__name__, e, flush=True)
            finally: s.online.discard(id)
            wait = 1. if time.monotonic() - t > 60 else min(60., wait * 2); await asyncio.sleep(wait * random.uniform(.5, 1.))
    def client(s, id): r = s.db.one('SELECT * FROM clients WHERE id=?', id); return Client(r) if r else None
    async def talk(s, id):
        c = s.client(id)
        async with s.open(c.r['socket']) as ws:
            m, skew = await s.hello(ws, c.address)
            if m.get('type') != 'ready': raise Refused('The service no longer knows this machine. Remove it here and connect it again.')
            s.api.clock[id] = skew; new = s.api.newest(); a = m.get('after'); a = a if isinstance(a, int) and not isinstance(a, bool) and a >= 0 else c.r['acked']; a = min(a, new)
            await ws.send_json(dict(type='online', seq=new, missed=a + 1 < s.api.oldest(), rights=sorted(c.rights), status=s.api.status() if 'status.read' in c.rights else None))
            s.online.add(id); s.why.pop(id, None); s.db.run('UPDATE clients SET seen=? WHERE id=?', time.time(), id); wake = asyncio.Event(); quick = []
            def tap(e):
                if e['seq'] is None: quick[:] = [e]        # live progress: only the newest counts
                wake.set()
            s.api.taps.add(tap); jobs = {asyncio.create_task(s.send(ws, id, a, wake, quick)), asyncio.create_task(s.listen(ws, id))}
            try:
                done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
                for d in done: d.result()
            finally:
                s.api.taps.discard(tap)
                for j in jobs: j.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)
    async def send(s, ws, id, seq, wake, quick):
        while True:
            wake.clear(); c = s.client(id)
            if not c: return
            for e in s.api.since(seq):
                v = s.api.view(e, c); seq = e['seq']
                if v: await ws.send_json(dict(type='event', event=v))
            if quick:
                v = s.api.view(quick.pop(), c)
                if v: await ws.send_json(dict(type='event', event=v))
            if seq >= s.api.newest(): await wake.wait()
    async def listen(s, ws, id):
        jobs = set()
        try:
            async for m in ws:
                if m.type != aiohttp.WSMsgType.TEXT: raise Refused('The service sent something unreadable.')
                try: d = json.loads(m.data)
                except ValueError: raise Refused('The service sent something unreadable.')
                if not isinstance(d, dict): raise Refused('The service sent something unreadable.')
                if d.get('type') == 'ack' and isinstance(d.get('seq'), int) and 0 <= d['seq'] <= s.api.newest(): s.db.run('UPDATE clients SET acked=max(acked,?),seen=? WHERE id=?', d['seq'], time.time(), id)
                elif d.get('type') == 'request':
                    if len(jobs) >= 16: await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
                    j = asyncio.create_task(s.answer(ws, id, d)); jobs.add(j); j.add_done_callback(jobs.discard)
        finally:
            for j in list(jobs): j.cancel()
    async def answer(s, ws, id, d):
        c = s.client(id); rid = d.get('request') if isinstance(d.get('request'), str) and len(d['request']) <= 64 else None
        if not c: return
        path = d.get('path') if isinstance(d.get('path'), str) and len(d['path']) <= 300 else ''; code, a = await s.api.call(c, str(d.get('method', 'GET'))[:10].upper(), path, d.get('body'), link=True)
        await ws.send_json(dict(type='response', request=rid, status=code, **(dict(content_type=a[0], base64=base64.b64encode(a[1]).decode()) if isinstance(a, tuple) else dict(body=a))))
