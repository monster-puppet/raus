#!/usr/bin/env python3
"""An example of a service that a RAUS machine can connect to. Start here if you want to connect your own program.
python3 service.py                then open http://localhost:8700
On the pretend machine: Connections > Connect a service > http://localhost:8700
It keeps everything in one small file. It has NO login of its own: only for trying things out on one computer.
A real service needs https, a login, and must check that a code is typed in by a logged-in user."""
import asyncio, base64, datetime, hashlib, html, json, os, secrets, sys, time
from aiohttp import web, WSMsgType
from cryptography.hazmat.primitives.asymmetric import ed25519
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8700; FILE = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data.json')
ORIGIN = f'http://localhost:{PORT}'; NAME = 'Example service'
RIGHTS = ['status.read', 'results.read', 'pictures.read', 'health.read', 'run.start', 'run.stop', 'queue.write', 'settings.write', 'profiles.write']
now = lambda: datetime.datetime.now(datetime.timezone.utc)

class Service:
    def __init__(s):
        s.d = dict(machines={}, events=[]); s.live = {}; s.waiting = {}; s.answers = {}; s.progress = {}
        if os.path.exists(FILE): s.d = json.load(open(FILE, encoding='utf-8'))
    def save(s): json.dump(s.d, open(FILE + '.new', 'w', encoding='utf-8')); os.replace(FILE + '.new', FILE)
    # 1. The machine asks how to connect
    async def well_known(s, q): return web.json_response(dict(name=NAME, socket=ORIGIN.replace('http', 'ws', 1) + '/raus/link', rights=RIGHTS))
    # 2. The machine calls this address and keeps the connection open
    async def link(s, q):
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=2 ** 20); await ws.prepare(q)
        hello = await ws.receive_json(timeout=10); nonce = secrets.token_urlsafe(32); await ws.send_json(dict(type='challenge', nonce=nonce, time=now().isoformat())); p = await ws.receive_json(timeout=10); id = hello['machine']
        if not s.genuine(hello, nonce, p.get('signature')): await ws.close(); return ws
        m = s.d['machines'].get(id)
        if m and m['public_key'] != hello['public_key']: await ws.close(); return ws
        await ws.send_json(dict(type='ready', after=m['seq']) if m else dict(type='unknown'))
        first = await ws.receive_json(timeout=30)
        if first.get('type') == 'pair': await s.pair(ws, id, hello, first); return ws
        old = s.live.get(id); s.live[id] = ws; m['rights'] = first.get('rights', [])
        if old is not None: await old.close()
        try:
            async for x in ws:
                if x.type != WSMsgType.TEXT: break
                d = json.loads(x.data)
                if d['type'] == 'event': await s.event(ws, id, d['event'])
                elif d['type'] == 'response' and d['request'] in s.answers: s.answers.pop(d['request']).set_result(d)
        finally:
            if s.live.get(id) is ws: del s.live[id]
        return ws
    @staticmethod
    def genuine(hello, nonce, signature):
        """only the real machine can sign this. The address is part of it, so nobody can pass a signature on to another service"""
        try:
            key = base64.b64decode(hello['public_key'])
            if hello['machine'] != 'raus-' + hashlib.sha256(key).hexdigest()[:16]: return False
            ed25519.Ed25519PublicKey.from_public_bytes(key).verify(base64.b64decode(signature), f"raus-link-v1\n{ORIGIN}\n{hello['machine']}\n{nonce}".encode()); return True
        except Exception: return False
    # 3. The code from the touchscreen is typed in on this website
    async def pair(s, ws, id, hello, msg):
        w = dict(code=msg['code'], done=asyncio.get_running_loop().create_future()); s.waiting[id] = w
        try:
            gone = asyncio.create_task(ws.receive()); await asyncio.wait([w['done'], gone], timeout=msg['expires_in'], return_when=asyncio.FIRST_COMPLETED)
            if not w['done'].done(): return
            await ws.send_json(dict(type='paired', account=w['done'].result())); a = json.loads((await asyncio.wait_for(gone, 330)).data)          # now the owner decides on the touchscreen
            if a['type'] == 'approved': s.d['machines'][id] = dict(name=hello['name'], public_key=hello['public_key'], rights=a['rights'], seq=10 ** 15); s.save()          # start with what happens from now on
        except (asyncio.TimeoutError, TypeError, ValueError): pass
        finally: s.waiting.pop(id, None)
    # 4. Events come in. Store first, then confirm: what is not confirmed is sent again after a broken connection
    async def event(s, ws, id, e):
        m = s.d['machines'][id]
        if e['seq'] is None: s.progress[id] = e['data']; return                    # live progress, not worth keeping
        if m['seq'] == 10 ** 15 or e['seq'] > m['seq']:
            s.d['events'] = s.d['events'][-499:] + [e]; m['seq'] = e['seq']; s.save()
            if e['type'] in ('batch.finished', 'batch.cancelled'): s.progress.pop(id, None)
        await ws.send_json(dict(type='ack', seq=e['seq']))
    # 5. Ask the machine something
    async def ask(s, id, method, path, body=None):
        ws = s.live.get(id)
        if ws is None: return 503, dict(error=dict(code='machine_offline', message='The machine is not connected.'))
        if method != 'GET': body = dict(body or {}, id=(body or {}).get('id') or secrets.token_hex(12))
        if method == 'POST' and path in ('batches', 'queue/next'): body.setdefault('expires_at', (now() + datetime.timedelta(seconds=30)).isoformat())
        r = secrets.token_hex(8); f = s.answers[r] = asyncio.get_running_loop().create_future(); await ws.send_json(dict(type='request', request=r, method=method, path=path, body=body))
        try: d = await asyncio.wait_for(f, 15)
        except asyncio.TimeoutError: s.answers.pop(r, None); return 504, dict(error=dict(code='no_answer', message='The machine does not answer.'))
        return d['status'], d.get('body') or d
    # ---- a very simple website
    async def page(s, q): return web.Response(text=PAGE, content_type='text/html')
    async def overview(s, q): return web.json_response(dict(machines=[dict(id=i, name=m['name'], rights=m['rights'], online=i in s.live, progress=s.progress.get(i)) for i, m in s.d['machines'].items()], events=s.d['events'][-30:][::-1]))
    async def code(s, q):
        c = (await q.json())['code'].replace('-', '').replace(' ', '').upper(); await asyncio.sleep(.3)
        for w in s.waiting.values():
            if secrets.compare_digest(w['code'].replace('-', '').encode(), c.encode()) and not w['done'].done(): w['done'].set_result('Test user'); return web.json_response(dict(ok=True))
        return web.json_response(dict(ok=False))
    async def do(s, q):
        d = await q.json(); code, a = await s.ask(d['machine'], d['method'], d['path'], d.get('body')); return web.json_response(dict(status=code, answer=a))
    def app(s):
        @web.middleware
        async def own(q, handler):                               # other websites must not press buttons here
            if q.headers.get('Host') not in (f'localhost:{PORT}', f'127.0.0.1:{PORT}') or q.headers.get('Origin') not in (None, f'http://localhost:{PORT}', f'http://127.0.0.1:{PORT}'): raise web.HTTPForbidden()
            return await handler(q)
        a = web.Application(middlewares=[own]); r = a.router; r.add_get('/.well-known/raus.json', s.well_known); r.add_get('/raus/link', s.link); r.add_get('/', s.page); r.add_get('/overview', s.overview); r.add_post('/code', s.code); r.add_post('/do', s.do); return a

PAGE = '''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Example service</title><style>body{font:16px/1.5 system-ui,sans-serif;max-width:760px;margin:40px auto;padding:0 20px;color:#111}button,input{font:inherit;padding:9px 14px;border:1.5px solid #111;border-radius:0;background:#fff}button{background:#111;color:#fff;cursor:pointer}section{border-top:1.5px solid #111;padding:18px 0}pre{white-space:pre-wrap;background:#f3f1ed;padding:12px;font-size:13px}</style>
<h1>Example service</h1><section><b>Connect a machine</b><p>On the machine: Connections, Connect a service, type <code>'''+ORIGIN+'''</code>. Then type the code from its screen here.</p><input id="c" placeholder="ABCD-EFGH"> <button onclick="code()">Connect</button> <span id="m"></span></section><section id="list"></section><section><b>Last answer</b><pre id="a">-</pre><b>Events</b><pre id="e"></pre></section>
<script>const $=i=>document.getElementById(i),post=async(u,d)=>(await fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)})).json();
async function code(){$('m').textContent=(await post('/code',{code:$('c').value})).ok?'Now approve it on the machine.':'Wrong code.'}
async function go(machine,method,path,body){$('a').textContent=JSON.stringify(await post('/do',{machine,method,path,body}),null,1)}
async function next(m){const r=await post('/do',{machine:m,method:'GET',path:'queue'});const q=r.answer.items||[];q.length?go(m,'POST','queue/next',{item:q[0].id}):$('a').textContent='The queue is empty.'}
let k='';async function poll(){const d=await(await fetch('/overview')).json();const h=d.machines.map(m=>m.id+m.online).join();if(h!=k){k=h;$('list').replaceChildren(...d.machines.map(m=>{const x=document.createElement('div');x.append(Object.assign(document.createElement('b'),{textContent:m.name+' '+m.id+(m.online?', connected ':', offline ')}));for(const[t,f]of[['Start',()=>go(m.id,'POST','batches',{name:'Test from the service',external_ref:'roast:41'})],['Stop',()=>go(m.id,'POST','stop')],['Add to queue',()=>go(m.id,'POST','queue',{name:'Queued '+new Date().toLocaleTimeString()})],['Next',()=>next(m.id)],['Status',()=>go(m.id,'GET','status')],['Health',()=>go(m.id,'GET','health')],['Results',()=>go(m.id,'GET','batches')]]){const b=document.createElement('button');b.textContent=t;b.onclick=f;b.style.margin='6px 6px 0 0';x.append(b)}return x}))}
$('e').textContent=d.machines.filter(m=>m.progress).map(m=>'NOW '+JSON.stringify(m.progress)).concat(d.events.map(e=>e.seq+' '+e.at.slice(11,19)+' '+e.type+' '+JSON.stringify(e.data))).join('\\n')}poll();setInterval(poll,1000)</script>'''
if __name__ == '__main__': web.run_app(Service().app(), host='localhost', port=PORT, print=lambda *a: print(f'Open {ORIGIN}'))
