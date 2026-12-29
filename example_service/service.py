#!/usr/bin/env python3
"""An example of a service that a RAUS machine can connect to. Start here if you want to connect your own program.

python3 service.py                then open http://localhost:8700
On the pretend machine: Connections > Connect a service > http://localhost:8700

It keeps everything in one small file. It has NO login of its own: only for trying things out on one computer.
A real service needs https, a login, and must check that a code is typed in by a logged-in user.

API.md says what the machine and the service send each other. The numbers 1 to 5 below follow it.
"""
import asyncio
import base64
import datetime
import hashlib
import json
import os
import secrets
import sys

from aiohttp import WSMsgType, web
from cryptography.hazmat.primitives.asymmetric import ed25519

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8700
FILE = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data.json')
ORIGIN = f'http://localhost:{PORT}'
NAME = 'Example service'
RIGHTS = ['status.read', 'results.read', 'pictures.read', 'health.read', 'run.start', 'run.stop', 'queue.write', 'profiles.write']
NOT_YET = 10 ** 15                                         # the number of the last event, for a machine that has sent none yet


def now():
    return datetime.datetime.now(datetime.timezone.utc)


class Service:
    def __init__(self):
        self.kept = dict(machines={}, events=[])           # what is in the file: the connected machines, and their last events
        self.live = {}                                     # for each machine that is connected now: its open connection
        self.waiting = {}                                  # for each machine that wants to be connected: its code
        self.answers = {}                                  # for each request that is on its way: where the answer goes
        self.progress = {}                                 # for each machine that is sorting: how far it is
        if os.path.exists(FILE):
            with open(FILE, encoding='utf-8') as f:
                self.kept = json.load(f)

    def save(self):
        with open(FILE + '.new', 'w', encoding='utf-8') as f:
            json.dump(self.kept, f)
        os.replace(FILE + '.new', FILE)

    # 1. The machine asks how to connect
    async def well_known(self, request):
        return web.json_response(dict(name=NAME, socket=ORIGIN.replace('http', 'ws', 1) + '/raus/link', rights=RIGHTS))

    # 2. The machine calls this address and keeps the connection open
    async def link(self, request):
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=2 ** 20)
        await ws.prepare(request)
        hello = await ws.receive_json(timeout=10)
        nonce = secrets.token_urlsafe(32)
        await ws.send_json(dict(type='challenge', nonce=nonce, time=now().isoformat()))
        proof = await ws.receive_json(timeout=10)
        id = hello['machine']
        if not self.genuine(hello, nonce, proof.get('signature')):
            await ws.close()
            return ws
        machine = self.kept['machines'].get(id)
        if machine and machine['public_key'] != hello['public_key']:
            await ws.close()
            return ws
        await ws.send_json(dict(type='ready', after=machine['seq']) if machine else dict(type='unknown'))
        first = await ws.receive_json(timeout=30)
        if first.get('type') == 'pair':
            await self.pair(ws, id, hello, first)
            return ws
        before = self.live.get(id)
        self.live[id] = ws
        machine['rights'] = first.get('rights', [])        # the owner may have changed them on the machine
        if before is not None:
            await before.close()
        try:
            async for message in ws:
                if message.type != WSMsgType.TEXT:
                    break
                said = json.loads(message.data)
                if said['type'] == 'event':
                    await self.event(ws, id, said['event'])
                elif said['type'] == 'response' and said['request'] in self.answers:
                    self.answers.pop(said['request']).set_result(said)
        finally:
            if self.live.get(id) is ws:
                del self.live[id]
        return ws

    @staticmethod
    def genuine(hello, nonce, signature):
        """Only the real machine can sign this.

        The address of this service is part of it, so that nobody can pass a signature on to another service.
        """
        try:
            key = base64.b64decode(hello['public_key'])
            if hello['machine'] != 'raus-' + hashlib.sha256(key).hexdigest()[:16]:
                return False
            signed = f"raus-link-v1\n{ORIGIN}\n{hello['machine']}\n{nonce}".encode()
            ed25519.Ed25519PublicKey.from_public_bytes(key).verify(base64.b64decode(signature), signed)
            return True
        except Exception:
            return False

    # 3. The code from the touchscreen is typed in on this website
    async def pair(self, ws, id, hello, message):
        waiting = dict(code=message['code'], done=asyncio.get_running_loop().create_future())
        self.waiting[id] = waiting
        try:
            gone = asyncio.create_task(ws.receive())       # the machine says something, or goes away
            await asyncio.wait([waiting['done'], gone], timeout=message['expires_in'], return_when=asyncio.FIRST_COMPLETED)
            if not waiting['done'].done():
                return                                     # nobody typed the code in, or the machine gave up
            await ws.send_json(dict(type='paired', account=waiting['done'].result()))
            answer = json.loads((await asyncio.wait_for(gone, 330)).data)      # now the owner decides on the touchscreen
            if answer['type'] == 'approved':
                # NOT_YET: start with what happens from now on
                self.kept['machines'][id] = dict(name=hello['name'], public_key=hello['public_key'], rights=answer['rights'],
                                                 seq=NOT_YET)
                self.save()
        except (asyncio.TimeoutError, TypeError, ValueError):
            pass
        finally:
            self.waiting.pop(id, None)

    # 4. Events come in. Store first, then confirm: what is not confirmed is sent again after a broken connection
    async def event(self, ws, id, event):
        machine = self.kept['machines'][id]
        if event['seq'] is None:                           # live progress, not worth keeping
            self.progress[id] = event['data']
            return
        if machine['seq'] == NOT_YET or event['seq'] > machine['seq']:
            self.kept['events'] = self.kept['events'][-499:] + [event]
            machine['seq'] = event['seq']
            self.save()
            if event['type'] in ('batch.finished', 'batch.cancelled'):
                self.progress.pop(id, None)
        await ws.send_json(dict(type='ack', seq=event['seq']))

    # 5. Ask the machine something
    async def ask(self, id, method, path, body=None):
        """Returns (status, answer)."""
        ws = self.live.get(id)
        if ws is None:
            return 503, dict(error=dict(code='machine_offline', message='The machine is not connected.'))
        if method != 'GET':                                # every command needs an id of its own
            body = dict(body or {}, id=(body or {}).get('id') or secrets.token_hex(12))
        if method == 'POST' and path in ('batches', 'queue/next'):      # a start that arrives late must not happen
            body.setdefault('expires_at', (now() + datetime.timedelta(seconds=30)).isoformat())
        request = secrets.token_hex(8)
        answer = self.answers[request] = asyncio.get_running_loop().create_future()
        await ws.send_json(dict(type='request', request=request, method=method, path=path, body=body))
        try:
            said = await asyncio.wait_for(answer, 15)
        except asyncio.TimeoutError:
            self.answers.pop(request, None)
            return 504, dict(error=dict(code='no_answer', message='The machine does not answer.'))
        return said['status'], said.get('body') or said

    # ---- a very simple website
    async def page(self, request):
        return web.Response(text=PAGE, content_type='text/html')

    async def overview(self, request):
        machines = [dict(id=id, name=machine['name'], rights=machine['rights'], online=id in self.live, progress=self.progress.get(id))
                    for id, machine in self.kept['machines'].items()]
        return web.json_response(dict(machines=machines, events=self.kept['events'][-30:][::-1]))

    async def code(self, request):
        typed = (await request.json())['code'].replace('-', '').replace(' ', '').upper()
        await asyncio.sleep(0.3)                           # makes guessing slow
        for waiting in self.waiting.values():
            if secrets.compare_digest(waiting['code'].replace('-', '').encode(), typed.encode()) and not waiting['done'].done():
                waiting['done'].set_result('Test user')    # a real service says here which of its users has typed the code
                return web.json_response(dict(ok=True))
        return web.json_response(dict(ok=False))

    async def do(self, request):
        said = await request.json()
        status, answer = await self.ask(said['machine'], said['method'], said['path'], said.get('body'))
        return web.json_response(dict(status=status, answer=answer))

    def app(self):
        @web.middleware
        async def own(request, handler):
            """Other websites must not press buttons here."""
            hosts = (f'localhost:{PORT}', f'127.0.0.1:{PORT}')
            origins = (None, f'http://localhost:{PORT}', f'http://127.0.0.1:{PORT}')
            if request.headers.get('Host') not in hosts or request.headers.get('Origin') not in origins:
                raise web.HTTPForbidden()
            return await handler(request)

        app = web.Application(middlewares=[own])
        app.router.add_get('/.well-known/raus.json', self.well_known)
        app.router.add_get('/raus/link', self.link)
        app.router.add_get('/', self.page)
        app.router.add_get('/overview', self.overview)
        app.router.add_post('/code', self.code)
        app.router.add_post('/do', self.do)
        return app


PAGE = '''<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<title>Example service</title>
<style>
body{font:16px/1.5 system-ui,sans-serif;max-width:760px;margin:40px auto;padding:0 20px;color:#111}
button,input{font:inherit;padding:9px 14px;border:1.5px solid #111;border-radius:0;background:#fff}
button{background:#111;color:#fff;cursor:pointer}
section{border-top:1.5px solid #111;padding:18px 0}
pre{white-space:pre-wrap;background:#f3f1ed;padding:12px;font-size:13px}
</style>
<h1>Example service</h1>
<section>
 <b>Connect a machine</b>
 <p>On the machine: Connections, Connect a service, type <code>''' + ORIGIN + '''</code>. Then type the code from its screen here.</p>
 <input id="c" placeholder="ABCD-EFGH"> <button onclick="code()">Connect</button> <span id="m"></span>
</section>
<section id="list"></section>
<section><b>Last answer</b><pre id="a">-</pre><b>Events</b><pre id="e"></pre></section>
<script>
const $ = id => document.getElementById(id)
const post = async (url, data) =>
  (await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)})).json()

async function code() {
  $('m').textContent = (await post('/code', {code: $('c').value})).ok ? 'Now approve it on the machine.' : 'Wrong code.'
}

// one request to a machine; the answer is shown as it comes
async function go(machine, method, path, body) {
  $('a').textContent = JSON.stringify(await post('/do', {machine, method, path, body}), null, 1)
}

async function next(machine) {
  const answer = await post('/do', {machine, method: 'GET', path: 'queue'})
  const queue = answer.answer.items || []
  if (queue.length) go(machine, 'POST', 'queue/next', {item: queue[0].id})
  else $('a').textContent = 'The queue is empty.'
}

const buttons = machine => [
  ['Start', () => go(machine, 'POST', 'batches', {name: 'Test from the service', external_ref: 'roast:41'})],
  ['Stop', () => go(machine, 'POST', 'stop')],
  ['Add to queue', () => go(machine, 'POST', 'queue', {name: 'Queued ' + new Date().toLocaleTimeString()})],
  ['Next', () => next(machine)],
  ['Status', () => go(machine, 'GET', 'status')],
  ['Health', () => go(machine, 'GET', 'health')],
  ['Results', () => go(machine, 'GET', 'batches')],
]

function row(machine) {
  const box = document.createElement('div')
  const title = document.createElement('b')
  title.textContent = machine.name + ' ' + machine.id + (machine.online ? ', connected ' : ', offline ')
  box.append(title)
  for (const [text, press] of buttons(machine.id)) {
    const button = document.createElement('button')
    button.textContent = text
    button.onclick = press
    button.style.margin = '6px 6px 0 0'
    box.append(button)
  }
  return box
}

let shown = ''
async function poll() {
  const all = await (await fetch('/overview')).json()
  const now = all.machines.map(machine => machine.id + machine.online).join()
  if (now != shown) {                                   // the list is only drawn again when it has changed
    shown = now
    $('list').replaceChildren(...all.machines.map(row))
  }
  const sorting = all.machines.filter(machine => machine.progress).map(machine => 'NOW ' + JSON.stringify(machine.progress))
  const events = all.events.map(event => event.seq + ' ' + event.at.slice(11, 19) + ' ' + event.type + ' ' + JSON.stringify(event.data))
  $('e').textContent = sorting.concat(events).join('\\n')
}
poll()
setInterval(poll, 1000)
</script>
'''

if __name__ == '__main__':
    web.run_app(Service().app(), host='localhost', port=PORT, print=lambda *lines: print(f'Open {ORIGIN}'))
