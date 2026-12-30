"""The Connections part of the control page: what it shows, and what its buttons do.

The touchscreen reaches it through the sorting program, which passes every /link/... on to the
inner door on this computer. An approved phone reaches the same through the door at home.
"""
import json
import os
import secrets
import socket
import time

from aiohttp import web

import system
from where import ADMIN, HTTPS

from .keys import RIGHTS
from .link import address
from .rules import No, body, iso, known_rights, named
from .who import Owner

# The buttons for the queue and for sorting once more are commands of the API, in the name of the owner.
COMMANDS = dict(
    next=('POST', 'queue/next', ('item',)),
    queue=('POST', 'queue', ('name', 'profile')),
    unqueue=('DELETE', 'queue/{item}', ()),
    again=('POST', 'again', ('batch', 'profile', 'force')),
)


class Panel:
    def __init__(self, program):
        self.db = program.db
        self.api = program.api
        self.machine = program.machine
        self.links = program.links
        self.gate = program.gate
        self.update = program.update
        self.sockets = program.sockets                     # the open connections of the apps at home
        self.virtual = program.virtual

    def show(self, who):
        """Everything that the Connections and Software parts of the page show."""
        queue = [dict(id=row['id'], name=row['name'], profile=row['profile'], mine=row['owner'] is None,
                      settings=json.loads(row['settings']))
                 for row in self.api.queue()]
        clients = [self._client(row, who) for row in self.db.all('SELECT * FROM clients ORDER BY created')]
        return dict(gate=self.gate.show(), clients=clients, queue=queue, update=self.update.show(),
                    remote_off=self.db.get('remote_off', False), names=RIGHTS, address=self.address(), fingerprint=self.machine.pin,
                    id=self.machine.id, screen=who.kind == 'screen', test=self.virtual)

    @staticmethod
    def address():
        """Where a phone at home finds this machine."""
        return os.environ.get('RAUS_ADDRESS') or f'https://{socket.gethostname()}.local:{HTTPS}'

    def code_picture(self, who):
        """The code for a phone as a QR code, only for the screen of the machine itself.
        The code stands behind the #: a browser never sends that part to anybody."""
        gate = self.gate.show()
        if who.kind != 'screen' or gate['kind'] != 'home' or not gate['code']:
            raise No(404, 'not_found', 'Unknown address.')
        return web.Response(body=system.qr(f"{self.address()}/#code={gate['code']}"), content_type='image/png',
                            headers={'Cache-Control': 'no-store'})

    def _client(self, row, who):
        """One connected phone, app or service."""
        id = row['id']
        # a phone has no open connection: was it here just now?
        phone_here = row['kind'] == 'phone' and time.time() - row['seen'] < 90
        online = id in self.links.online or id in self.sockets or phone_here
        return dict(id=id, kind=row['kind'], name=row['name'], address=row['address'], account=row['account'],
                    rights=json.loads(row['rights']), seen=row['seen'], me=id == who.id, online=online, why=self.links.why.get(id))

    def log(self):
        """The last hundred things that were done or refused, the newest first."""
        return [dict(at=iso(row['at']), who=row['who'], what=row['what'], ok=bool(row['ok']))
                for row in self.db.all('SELECT * FROM log ORDER BY n DESC LIMIT 100')]

    async def do(self, who, what, wish):
        """One button of the page. wish: what the page sent with it."""
        if what == 'open':
            self.gate.open()
        elif what == 'check':
            await self.update.check()
        elif what == 'install':
            await self.update.install(wish.get('version'))
            self.db.note(who.name, f"Install {wish.get('version')}")
        elif what == 'auto':
            on = wish.get('on') is True
            self.update.let(on)
            self.db.note(who.name, 'Install new versions by themselves: ' + ('on' if on else 'off'))
        elif what == 'connect':
            await self.gate.call(address(wish.get('address'), self.virtual))
        elif what == 'close':
            self.gate.stop()
        elif what == 'approve':
            self.gate.decide(wish.get('id'), wish.get('rights') if wish.get('rights') is not None else [])
        elif what == 'decline':
            self.gate.decide(wish.get('id'), None)
        elif what == 'remote':
            off = wish.get('off') is True
            self.db.set('remote_off', off)
            self.db.note(who.name, 'Remote control ' + ('off' if off else 'on'))
        elif what in ('remove', 'rights'):
            row = self.db.one('SELECT * FROM clients WHERE id=?', named(wish.get('client')))
            if not row:
                raise No(404, 'not_found', 'This is no longer connected.')
            if what == 'rights':
                self._rights(who, row, wish.get('rights'))
            else:
                await self._remove(who, row)
        elif what in COMMANDS:
            await self._command(who, what, wish)
        else:
            raise No(404, 'not_found', 'Unknown address.')
        return dict(ok=True)

    def _rights(self, who, row, rights):
        if row['kind'] == 'phone':
            raise No(400, 'invalid', 'A phone always has full control. Remove it instead.')
        rights = sorted(known_rights(rights))
        self.db.run('UPDATE clients SET rights=? WHERE id=?', json.dumps(rights), row['id'])
        self.db.note(who.name, f"Rights of {row['name']}: " + (', '.join(rights) or 'none'))

    async def _remove(self, who, row):
        """Takes away the key of a phone or app, or cuts the connection to a service. It is out at once."""
        self.db.run('DELETE FROM clients WHERE id=?', row['id'])
        self.db.run('DELETE FROM queue WHERE owner=?', row['id'])
        self.db.note(who.name, f"Removed {row['name']}")
        self.api.moved()
        await self.links.drop(row['id'])
        for ws in list(self.sockets.get(row['id'], ())):
            await ws.close(code=4001, message=b'removed')

    async def _command(self, who, what, wish):
        method, path, names = COMMANDS[what]
        body = dict(id=str(wish.get('cmd') or secrets.token_hex(12)))
        body.update({name: wish[name] for name in names if wish.get(name) is not None})
        status, answer = await self.api.call(who, method, path.format(item=wish.get('item')), body)
        if status >= 400:
            raise No(status, answer['error']['code'], answer['error']['message'])

    # ---- as a web address: /link/<what>
    async def handle(self, request, who):
        """GET /link/state and /link/log show something. Everything else is a button, sent with POST."""
        what = request.match_info['what']
        try:
            if request.method == 'GET':
                if what == 'state':
                    return web.json_response(self.show(who))
                if what == 'log':
                    return web.json_response(self.log())
                if what == 'code.png':
                    return self.code_picture(who)
                raise No(404, 'not_found', 'Unknown address.')
            return web.json_response(await self.do(who, what, await body(request)))
        except No as no:
            return web.json_response(dict(error=no.text, code=no.code), status=no.status)

    def inner_door(self):
        """For the touchscreen. Only the sorting program on this same computer can come in here."""
        async def touchscreen(request):
            if request.headers.get('Origin') or request.headers.get('Host') != f'127.0.0.1:{ADMIN}':
                return web.json_response(dict(error='not here'), status=403)
            return await self.handle(request, Owner())

        app = web.Application(client_max_size=16384)
        app.router.add_route('*', '/link/{what}', touchscreen)
        return app
