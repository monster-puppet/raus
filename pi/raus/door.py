"""The door at home: phones and apps in the home network come in here, over https.

A phone that the owner has approved sees the same control page as the touchscreen. An app gets
the API with its key (/v1/...), and the events over a WebSocket. Everybody else only gets the
page for connecting, and a few tries.
"""
import asyncio
import os
import secrets
import time

from aiohttp import web

from where import PAGE_FOLDER

from .keys import RIGHTS, sha
from .link import Ear
from .rules import Bucket, No, body, fields, known_rights, text
from .who import Client, Owner

PHONE_DAYS = 180                                           # a phone that was not here for so long must be connected again
MOST_SOCKETS = 5                                           # open connections for events, for each app
DAY = 86400

# What an approved phone may fetch from the sorting program, and which of its buttons it may press.
PAGES = ('/state', '/history', '/teach', '/removed', '/net', '/net/wifi.png', '/net/page.png', '/collected', '/air')
BUTTONS = ('/start', '/stop', '/answer', '/settings', '/trays', '/profile', '/taught', '/choose', '/pretend', '/setup', '/power',
           '/net', '/prefs', '/screen', '/collected', '/checked', '/test', '/used')

# Every answer tells the browser to trust nothing but this machine itself.
RULE = ("default-src 'self'; script-src 'self'{inside}; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
SAFE = {
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'no-referrer',
    'Content-Security-Policy': RULE.format(inside=" 'unsafe-inline'"),         # the page for connecting has its script inside
}
PAGE_RULE = RULE.format(inside='')                         # the control page: only the script files of this machine may run
KINDS = {'.css': 'text/css; charset=utf-8', '.js': 'text/javascript; charset=utf-8'}


class Door:
    def __init__(self, program):
        self.db = program.db
        self.api = program.api
        self.events = program.api.events
        self.machine = program.machine
        self.links = program.links
        self.gate = program.gate
        self.panel = program.panel
        self.sockets = program.sockets                     # for each app: its open connections for events
        self.slow = Bucket(3, 20)                          # for everybody who has no key (yet)

    def app(self):
        app = web.Application(client_max_size=16384, middlewares=[self.guard])
        route = app.router
        route.add_get('/', self.front)
        route.add_get('/inter.woff2', self.file('inter.woff2', 7 * DAY))
        for name in ('wall_bright.jpg', 'wall_dark.jpg'):
            route.add_get('/' + name, self.file(name, 7 * DAY))
        route.add_get('/ladn.png', self.file('ladn.png', 7 * DAY))
        for name in ('raus', 'ladn'):                      # the app on the home screen of a phone: its icon and how it opens
            route.add_get(f'/app/{name}.png', self.file(f'app/{name}.png', DAY))
            route.add_get(f'/app/{name}.json', self.file(f'app/{name}.json', DAY))
        route.add_get(r'/films/{name:[a-z0-9_]+\.mp4}', self.film)
        route.add_get(r'/page/{name:[a-z0-9_-]+\.(?:css|js)}', self.page_file)
        route.add_route('*', '/link/{what}', self.phone_link)
        route.add_post('/hello', self.phone_hello)
        route.add_post('/hello/wait', self.phone_wait)
        route.add_get('/v1/pair', self.pair_info)
        route.add_post('/v1/pair', self.pair)
        route.add_post('/v1/pair/wait', self.pair_wait)
        route.add_get('/v1/events', self.app_events)
        route.add_route('*', '/v1/{path:.+}', self.v1)
        route.add_route('*', '/{page:.+}', self.phone)
        return app

    @web.middleware
    async def guard(self, request, handler):
        """Turns every refusal into the same kind of answer, and adds the headers that keep browsers careful."""
        try:
            answer = await handler(request)
        except No as no:
            answer = web.json_response(no.body(), status=no.status)
        except web.HTTPException as refusal:
            answer = web.json_response(dict(error=dict(code='invalid', message=refusal.reason)), status=refusal.status)
        if not answer.prepared:                            # an open WebSocket has sent its headers already
            for name, value in SAFE.items():
                answer.headers.setdefault(name, value)     # the control page brings a stricter rule of its own
            answer.headers.setdefault('Cache-Control', 'no-store')
        return answer

    def stranger(self, request):
        """Somebody without a key gets only a few tries, so that codes and keys cannot be guessed."""
        if not self.slow.ok(request.remote, time.monotonic()):
            raise No(429, 'too_many', 'Too many attempts. Wait a moment.')

    def by(self, key, kinds):
        """Who has this key? A key is the id of its client, a dot, and the secret. Only the hash of the secret is stored."""
        id, _, secret = str(key or '')[:200].partition('.')
        row = self.db.one('SELECT * FROM clients WHERE id=?', id)
        if not row or not row['key_hash'] or row['kind'] not in kinds or not secrets.compare_digest(sha(secret), row['key_hash']):
            return None
        if row['kind'] == 'phone' and time.time() - row['seen'] > PHONE_DAYS * DAY:
            return None
        if time.time() - row['seen'] > 60:                 # when it was last here: written down once a minute at most
            self.db.run('UPDATE clients SET seen=? WHERE id=?', time.time(), id)
        return Client(row)

    # ---- pages and their files, for everybody
    async def front(self, request):
        """The control page for an approved phone, the page for connecting for everybody else."""
        if self.phone_of(request):
            return web.FileResponse(os.path.join(PAGE_FOLDER, 'index.html'), headers={'Content-Security-Policy': PAGE_RULE})
        return web.FileResponse(os.path.join(PAGE_FOLDER, 'connect.html'))

    @staticmethod
    def file(name, seconds):
        """Hands out one file of the pages, which browsers may keep for so many seconds."""
        async def handler(request):
            return web.FileResponse(os.path.join(PAGE_FOLDER, name), headers={'Cache-Control': f'max-age={seconds}'})
        return handler

    async def film(self, request):
        path = os.path.join(PAGE_FOLDER, 'films', request.match_info['name'])
        if not os.path.exists(path):
            raise No(404, 'not_found', 'No such film.')
        return web.FileResponse(path, headers={'Cache-Control': f'max-age={DAY}'})

    async def page_file(self, request):
        """A style sheet or a script of the pages. The browser asks every time whether it has changed."""
        name = request.match_info['name']
        path = os.path.join(PAGE_FOLDER, name)
        if not os.path.isfile(path):
            raise No(404, 'not_found', 'No such file.')
        return web.FileResponse(path, headers={'Cache-Control': 'no-cache', 'Content-Type': KINDS[os.path.splitext(name)[1]]})

    # ---- a phone as control page
    def phone_of(self, request):
        """The approved phone that sends this, as an owner. None for everybody else.

        Its key is in a cookie. Buttons must also come from the page of this machine itself (Origin)
        and as JSON, so that no other website can press them.
        """
        phone = self.by(request.cookies.get('raus'), ('phone',))
        if not phone:
            return None
        if request.method != 'GET':
            from_here = request.headers.get('Origin', '').partition('//')[2] == request.headers.get('Host')
            if not from_here or request.content_type != 'application/json':
                raise No(403, 'not_allowed', 'Not allowed.')
        return Owner(phone.id, phone.name)

    def _phone(self, request):
        phone = self.phone_of(request)
        if not phone:
            self.stranger(request)
            raise No(401, 'login', 'Connect this phone first.')
        return phone

    async def phone_link(self, request):
        """The Connections part of the page."""
        return await self.panel.handle(request, self._phone(request))

    async def phone_hello(self, request):
        """A phone sends the code that is on the screen of the machine. It gets a ticket to wait with."""
        self.stranger(request)
        said = await body(request)
        if request.headers.get('Origin', '').partition('//')[2] != request.headers.get('Host'):
            raise No(403, 'not_allowed', 'Not allowed.')
        name = text(said.get('name') or 'Phone', 'name', 40)
        return web.json_response(dict(ticket=await self.gate.knock(name, 'phone', sorted(RIGHTS), code=said.get('code'))))

    async def phone_wait(self, request):
        """Has the owner approved? Then the phone gets its key, as a cookie that no script can read."""
        said = await body(request)
        result = self.gate.collect(said.get('ticket'))
        if result['state'] != 'approved':
            self.stranger(request)
        answer = web.json_response(dict(state=result['state']))
        if result['state'] == 'approved':
            answer.set_cookie('raus', result['key'], max_age=PHONE_DAYS * DAY, httponly=True, secure=True, samesite='Strict', path='/')
        return answer

    async def phone(self, request):
        """An approved phone sees the same page as the touchscreen: what it asks is passed on to the sorting program."""
        path = '/' + request.match_info['page']
        phone = self._phone(request)
        if request.method == 'GET' and path[:11] == '/collected/' and path[-4:] == '.zip' and path[11:-4].replace('_', '').isalnum():
            # the collected data of a batch: it can be large, and is sent on while it comes
            return await self.api.sorter.pass_on(request, path, {**SAFE, 'Cache-Control': 'no-store'})
        if request.method == 'GET' and self._may_fetch(path):
            bright = '?bright=1' if path[:5] == '/cam/' and request.query.get('bright') == '1' else ''
            content, status, kind = await self.api.sorter.ask('GET', path + bright, raw=True)
            return web.Response(body=content, status=status, content_type=kind)
        if request.method == 'POST' and path in BUTTONS:
            said = await body(request)
            if path == '/start':                           # a phone starts like every remote start: with a countdown that shows its name
                said = {key: said[key] for key in ('job', 'batch', 'profile', 'name', 'force') if key in said}
                said['by'] = phone.name
            if path not in ('/trays', '/used'):            # these two come by themselves, again and again
                self.db.note(phone.name, f"{path[1:]} {said.get('job') or ''}".strip())
            return web.json_response(await self.api.sorter.ask('POST', path, said))
        raise No(404, 'not_found', 'Unknown address.')

    @staticmethod
    def _may_fetch(path):
        if path in PAGES or path in ('/cam/A', '/cam/B'):
            return True
        if path[:7] == '/teach/' and path[7:].isdigit():   # a photo of the beans that are being taught
            return True
        if path[:6] == '/drop/' and path[6:-1].isdigit() and path[-1] in 'AB':       # a bean of the drop test
            return True
        return path[:9] == '/removed/' and path[9:].isalnum()          # a photo of a removed bean

    # ---- apps at home
    def app_of(self, request):
        """The app that sends this, by the key in its Authorization header."""
        header = request.headers.get('Authorization', '')
        app = self.by(header[7:], ('app',)) if header.startswith('Bearer ') else None
        if not app:
            self.stranger(request)
            raise No(401, 'login', 'A valid key is needed.')
        return app

    async def pair_info(self, request):
        """What an app needs to know before it can connect: is the gate open, and with which salt and fingerprint."""
        self.stranger(request)
        gate = self.gate
        is_open = bool(gate.kind == 'home' and gate.code and gate.code.alive())
        return web.json_response(dict(open=is_open, salt=gate.code.salt if is_open else None, machine=self.machine.id,
                                      name=self.db.get('name', 'RAUS'), fingerprint=self.machine.pin))

    async def pair(self, request):
        """An app proves that it knows the code on the screen, and says which rights it would like."""
        self.stranger(request)
        said = await body(request)
        fields(said, ('name', 'rights', 'proof'), ('name', 'rights', 'proof'))
        name = text(said['name'], 'name', 40, False)
        rights = sorted(known_rights(said['rights']))
        return web.json_response(dict(ticket=await self.gate.knock(name, 'app', rights, proof=str(said['proof']))))

    async def pair_wait(self, request):
        """Has the owner approved? Then the app gets its key, once."""
        said = await body(request)
        result = self.gate.collect(said.get('ticket'))
        if result['state'] != 'approved':
            self.stranger(request)
        return web.json_response(result)

    async def v1(self, request):
        """One request of the API."""
        app = self.app_of(request)
        said = await body(request) if request.method != 'GET' else None
        path = request.match_info['path'] + ('?' + request.query_string if request.query_string else '')
        status, answer = await self.api.call(app, request.method, path, said)
        if isinstance(answer, tuple):                      # a picture
            return web.Response(body=answer[1], content_type=answer[0])
        return web.json_response(answer, status=status)

    async def app_events(self, request):
        """The events, over a connection that stays open. after=<number>: everything since that event."""
        app = self.app_of(request)
        newest = self.events.newest()
        try:
            after = min(newest, max(0, int(request.query.get('after', newest))))
        except ValueError:
            raise No(400, 'invalid', 'after must be a number.')
        if len(self.sockets.get(app.id, ())) >= MOST_SOCKETS:
            raise No(429, 'too_many', 'At most 5 open connections.')
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=4096)
        await ws.prepare(request)
        self.sockets.setdefault(app.id, set()).add(ws)
        sending = asyncio.create_task(self._send_events(ws, app, newest, after))
        try:
            async for _ in ws:                             # nothing is received here: commands are normal requests
                pass
        finally:
            sending.cancel()
            await asyncio.gather(sending, return_exceptions=True)
            self.sockets[app.id].discard(ws)
            if not self.sockets[app.id]:
                del self.sockets[app.id]
        return ws

    async def _send_events(self, ws, app, newest, after):
        online = dict(type='online', seq=newest, missed=after + 1 < self.events.oldest(), rights=sorted(app.rights),
                      status=self.api.status() if 'status.read' in app.rights else None)
        await ws.send_json(online)
        ear = Ear(self.events)
        try:
            await self.links.send(ws, app.id, after, ear)
        finally:
            ear.close()
