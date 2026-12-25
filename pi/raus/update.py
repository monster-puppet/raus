"""Looks for new software on GitHub and installs it, only if it carries the right signature and only when the owner says so."""
import asyncio, base64, hashlib, importlib.util, json, os, random, sys, time, aiohttp
from cryptography.hazmat.primitives.asymmetric import ed25519
from .rules import No, text
KEY = 'SQUh96f4JXfTqARLcpVtBQX+5gLqG+wBf89BaVAcK80='                                            # the public half. The secret half is kept at GitHub and signs every release
HOME = 'https://github.com/monster-puppet/raus/releases/latest/download/'; TOP = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); MOST = 50_000_000
def launcher():
    """the launcher's own functions: it knows where versions live"""
    p = os.path.join(os.environ.get('RAUS_LAUNCH', TOP), 'launch.py'); q = importlib.util.spec_from_file_location('raus_launch', p); m = importlib.util.module_from_spec(q); a, sys.argv = sys.argv, sys.argv[:1] + (['virtual'] if 'virtual' in sys.argv else [])
    try: q.loader.exec_module(m)
    finally: sys.argv = a
    return m
def signed(data, sig, key=KEY):
    try: ed25519.Ed25519PublicKey.from_public_bytes(base64.b64decode(key)).verify(base64.b64decode(sig), b'raus-update-v1\n' + data); return True
    except Exception: return False
class Update:
    def __init__(s, api, test=False):
        s.api, s.db = api, api.db; s.home = os.environ.get('RAUS_UPDATE_URL', HOME) if test else HOME; s.key = os.environ.get('RAUS_UPDATE_KEY', KEY) if test else KEY; s.test = test and s.home != HOME; s.lock = asyncio.Lock(); s.work = None; s.error = None; s.new = None
        s.run = 'RAUS_LAUNCH' in os.environ; s.L = launcher() if s.run else None; s.version = s.L.version(TOP) if s.L else s._own(); s.found = s.db.get('update')
        if s.found and not s.newer(s.found['version']): s.found = None
    @staticmethod
    def _own():
        try:
            with open(os.path.join(TOP, 'VERSION'), encoding='utf-8') as f: return f.read().strip()
        except OSError: return '0.0.0'
    def newer(s, v): L = s.L; return bool(L and L.OK.fullmatch(v) and L.order(v) > L.order(s.version))
    def show(s):
        d = s.L.load() if s.L else {}; f = s.found if s.found and s.newer(s.found['version']) else None
        return dict(version=s.version, found=f and dict(version=f['version'], notes=f['notes'], date=f.get('date'), failed=f['version'] in (d.get('failed') or [])), checked=s.db.get('checked'), work=s.work, error=s.error, note=d.get('note'), trial=bool(d.get('trial')), able=s.run)
    async def fetch(s, url, most):
        t = aiohttp.ClientTimeout(total=300, sock_connect=15, sock_read=30)
        async with aiohttp.ClientSession(timeout=t, headers={'User-Agent': 'RAUS/' + s.version}) as h:
            async with h.get(url) as r:
                if r.status == 404: raise No(404, 'none', 'There is no release yet.')
                if r.status != 200 or (r.url.scheme != 'https' and not s.test): raise No(502, 'no_update', 'The update could not be fetched.')
                out = bytearray()
                async for b in r.content.iter_chunked(65536):
                    out += b
                    if len(out) > most: raise No(502, 'no_update', 'The update is too big.')
                return bytes(out)
    async def check(s):
        if s.lock.locked(): raise No(409, 'busy', 'Already working on it.')
        async with s.lock:
            s.work = 'check'; s.error = None
            try: await s._check()
            except No as e: s.error = None if e.code == 'none' else e.text; s.db.set('checked', time.time() if e.code == 'none' else s.db.get('checked'))
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError): s.error = 'GitHub could not be reached.'
            finally: s.work = None
    async def _check(s):
        raw = await s.fetch(s.home + 'update.json', 100_000); sig = await s.fetch(s.home + 'update.json.sig', 1000)
        if not signed(raw, sig.strip(), s.key): raise No(502, 'bad_signature', 'The update is not signed by RAUS. It was refused.')
        try: m = json.loads(raw); v = m['version']; f = dict(version=v, notes=str(m['notes'])[:4000], date=str(m.get('date'))[:30], sha256=m['sha256'], size=int(m['size']), file=m['file'], needs=[str(x) for x in m.get('needs', [])][:50])
        except (ValueError, KeyError, TypeError): raise No(502, 'no_update', 'The update is damaged.')
        if not s.L or not s.L.OK.fullmatch(v) or f['file'] != f'raus-{v}.zip' or not 0 < f['size'] <= MOST: raise No(502, 'no_update', 'The update is damaged.')
        s.db.set('checked', time.time()); s.found = f if s.newer(v) else None; s.db.set('update', s.found)
    async def install(s, version):
        """fetches, checks and unpacks. Then the launcher changes over, watches the new version, and goes back if it does not work"""
        f = s.found
        if not s.run: raise No(409, 'no_launcher', 'Updates need the launcher: start the machine with launch.py.')
        if not f or f['version'] != version or not s.newer(version): raise No(409, 'gone', 'This update is no longer there. Check again.')
        if s.L.load().get('trial'): raise No(409, 'busy', 'The last update is still being tested. Try again in two minutes.')
        async with s.api.lock: await s.api.look()          # what it is doing right now, not a moment ago
        if s.api.busy(): raise No(409, 'busy', 'Wait until the machine has finished.')
        if s.lock.locked(): raise No(409, 'busy', 'Already working on it.')
        asyncio.create_task(s._install(f))
    async def _install(s, f):
        async with s.lock:
            s.work = 'install'; s.error = None
            try:
                miss = [m for m in f['needs'] if not importlib.util.find_spec(m)]
                if miss: raise No(409, 'missing', 'This update needs parts that are not on this Pi yet: ' + ', '.join(miss) + '. See START_HERE.txt.')
                z = await s.fetch((s.home if s.test else s.home.replace('/latest/download/', f"/download/v{f['version']}/")) + f['file'], MOST)
                if len(z) != f['size'] or hashlib.sha256(z).hexdigest() != f['sha256']: raise No(502, 'no_update', 'The update was damaged on the way. Try again.')
                await asyncio.get_running_loop().run_in_executor(None, s.L.unpack, z, f['version'])
                for _ in range(600):                       # somebody may have started a batch in the meantime
                    if not s.api.busy(): break
                    await asyncio.sleep(1)
                else: raise No(409, 'busy', 'The machine was busy for too long. Try again later.')
                s.db.note('Owner', f"Update to {f['version']}"); s.L.switch(f['version']); s.work = 'restart'; await asyncio.sleep(30)
            except No as e: s.error = e.text
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError): s.error = 'The update could not be fetched.'
            except Exception as e: s.error = 'The update could not be installed.'; print('update:', type(e).__name__, e, flush=True)
            finally: s.work = None
    async def hourly(s):
        await asyncio.sleep(random.uniform(20, 120))
        while True:
            try: await s.check()
            except No: pass
            await asyncio.sleep(3600 * random.uniform(.9, 1.1))
