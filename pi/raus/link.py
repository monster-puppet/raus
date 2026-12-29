"""The way out: the machine calls the services on the internet that the owner has approved, and keeps that connection open.

Nothing on the internet can reach the machine by itself. The machine makes the connection (a
WebSocket), both sides show who they are, and then events go out and requests come in over it.
API.md describes this for the people who write such a service.
"""
import asyncio
import base64
import datetime
import json
import random
import time

import aiohttp
from yarl import URL

from .core import VERSION
from .keys import RIGHTS
from .rules import No, text
from .who import Client

MOST_JOBS = 16                                             # requests of one service that are worked on at the same time


class Refused(Exception):
    """The service did not do what the rules for connecting say. The text is shown on the machine."""


def address(value, test=False):
    """Only a plain https address. test: also http to this same computer, for trying things out."""
    value = str(value or '').strip()
    if len(value) > 200:
        raise No(400, 'invalid', 'This address is too long.')
    try:
        url = URL(value if '://' in value else 'https://' + value)
    except ValueError:
        raise No(400, 'invalid', 'This is not an address.')
    if url.user or url.password or url.query_string or url.fragment or url.path not in ('', '/') or not url.host:
        raise No(400, 'invalid', 'Type only the address, for example coffee.example.com')
    if url.scheme != 'https' and not (test and url.scheme == 'http' and url.host in ('localhost', '127.0.0.1')):
        raise No(400, 'invalid', 'Only secure addresses (https) are allowed.')
    return str(url.origin())


async def read_json(stream, most):
    """What an answer of at most so many bytes says. It may arrive in several pieces, and is taken as soon as it is whole."""
    data = b''
    while len(data) < most:
        piece = await stream.read(most - len(data))
        if not piece:
            break
        data += piece
        try:
            return json.loads(data)
        except ValueError:
            pass                                           # not whole yet
    return json.loads(data)


class Links:
    """The connections to the services: one task for each, which connects again whenever the connection breaks.

    online: the ids of the services that are connected now. why: for the others, what went wrong.
    """

    def __init__(self, api, test=False):
        self.api = api
        self.db = api.db
        self.machine = api.machine
        self.events = api.events
        self.test = test
        self.tasks = {}
        self.online = set()
        self.why = {}
        self.http = None

    def session(self):
        if not self.http or self.http.closed:
            self.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15), headers={'User-Agent': 'RAUS/' + VERSION})
        return self.http

    # ---- connecting a new service
    async def discover(self, origin):
        """Asks a service how to connect to it. Returns its name, the address of its socket and the rights it asks for."""
        try:
            async with self.session().get(origin + '/.well-known/raus.json', allow_redirects=False) as answer:
                if answer.status != 200:
                    raise No(502, 'no_service', 'This address does not offer a connection for RAUS.')
                said = await read_json(answer.content, 16384)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            raise No(502, 'no_service', 'This address could not be reached safely.')
        except ValueError:
            raise No(502, 'no_service', 'This address does not offer a connection for RAUS.')
        try:
            socket, home = URL(said['socket']), URL(origin)
            scheme = {'https': 'wss', 'http': 'ws'}[home.scheme]
            same_place = socket.host == home.host and socket.port == home.port and socket.scheme == scheme
        except Exception:
            same_place = False
        if not same_place:
            raise No(502, 'no_service', 'This service gives a wrong connection address.')
        try:
            rights = [right for right in RIGHTS if right in (said.get('rights') or [])]
        except TypeError:                                  # its rights are not a list
            raise No(502, 'no_service', 'This address does not offer a connection for RAUS.')
        name = text(str(said.get('name') or URL(origin).host), 'name', 60) or origin
        return dict(name=name, socket=str(socket), rights=rights)

    def open(self, socket):
        return self.session().ws_connect(socket, heartbeat=20, max_msg_size=65536, autoclose=True)

    async def hello(self, ws, origin):
        """Both sides show who they are. Returns the first answer of the service, and how far its clock is ahead."""
        await ws.send_json(dict(type='hello', api=VERSION, machine=self.machine.id, name=self.db.get('name', 'RAUS'),
                                public_key=self.machine.public))
        challenge = await self.hear(ws)
        nonce = challenge.get('nonce')
        if challenge.get('type') != 'challenge' or not isinstance(nonce, str) or not 16 <= len(nonce) <= 200:
            raise Refused('The service does not follow the rules for connecting.')
        await ws.send_json(dict(type='proof', signature=self.machine.sign(origin, nonce)))
        try:
            ahead = datetime.datetime.fromisoformat(str(challenge.get('time')).replace('Z', '+00:00')).timestamp() - time.time()
        except (ValueError, OverflowError):
            ahead = 0.0
        return await self.hear(ws), ahead

    @staticmethod
    async def hear(ws, wait=15):
        """The next message of the service, as an object."""
        try:
            message = await asyncio.wait_for(ws.receive(), wait)
        except asyncio.TimeoutError:
            raise Refused('The service does not answer.')
        if message.type != aiohttp.WSMsgType.TEXT:
            raise Refused('The service closed the connection.')
        return unpack(message.data)

    async def pair(self, origin, socket, code, wait, claimed):
        """Shows the code to the service, waits until its user has typed it in, then asks the owner.

        claimed(account) asks the owner, and returns the rights he gives or None. This returns the same.
        """
        async with self.open(socket) as ws:
            first, _ = await self.hello(ws, origin)
            if first.get('type') not in ('unknown', 'ready'):
                raise Refused('The service refused this machine.')
            await ws.send_json(dict(type='pair', code=code, expires_in=int(wait)))
            answer = await self.hear(ws, wait)
            if answer.get('type') != 'paired':
                raise Refused('The service did not accept the code.')
            rights = await claimed(text(str(answer.get('account') or ''), 'account', 80))
            await ws.send_json(dict(type='approved', rights=sorted(rights)) if rights is not None else dict(type='declined'))
            return rights

    # ---- the connections that stay
    def begin(self):
        for row in self.db.all("SELECT id FROM clients WHERE kind='service'"):
            self.add(row['id'])

    def add(self, id):
        if id not in self.tasks:
            self.tasks[id] = asyncio.create_task(self.keep(id))

    async def drop(self, id):
        task = self.tasks.pop(id, None)
        self.online.discard(id)
        self.why.pop(id, None)
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def close(self):
        for id in list(self.tasks):
            await self.drop(id)
        if self.http:
            await self.http.close()

    async def keep(self, id):
        """Connects to one service again and again: at once the first time, then after 1, 2, 4 ... 60 seconds."""
        wait = 1.0
        while True:
            began = time.monotonic()
            try:
                await self.talk(id)
            except asyncio.CancelledError:
                raise
            except Refused as refusal:
                self.why[id] = str(refusal)
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
                self.why[id] = 'No contact with the service.'
            except Exception as error:
                self.why[id] = 'The connection failed.'
                print('link:', type(error).__name__, error, flush=True)
            finally:
                self.online.discard(id)
            wait = 1.0 if time.monotonic() - began > 60 else min(60.0, wait * 2)
            await asyncio.sleep(wait * random.uniform(0.5, 1.0))            # not all machines at the same moment

    def client(self, id):
        row = self.db.one('SELECT * FROM clients WHERE id=?', id)
        return Client(row) if row else None

    async def talk(self, id):
        """One connection to a service, from the greeting until it breaks."""
        client = self.client(id)
        async with self.open(client.row['socket']) as ws:
            first, ahead = await self.hello(ws, client.address)
            if first.get('type') != 'ready':
                raise Refused('The service no longer knows this machine. Remove it here and connect it again.')
            self.api.clock[id] = ahead
            newest = self.events.newest()
            after = first.get('after')                     # the last event that the service has. Without it: the last one it confirmed
            if not isinstance(after, int) or isinstance(after, bool) or after < 0:
                after = client.row['acked']
            after = min(after, newest)
            await ws.send_json(dict(type='online', seq=newest, missed=after + 1 < self.events.oldest(), rights=sorted(client.rights),
                                    status=self.api.status() if 'status.read' in client.rights else None))
            self.online.add(id)
            self.why.pop(id, None)
            self.db.run('UPDATE clients SET seen=? WHERE id=?', time.time(), id)
            ear = Ear(self.events)
            jobs = {asyncio.create_task(self.send(ws, id, after, ear)), asyncio.create_task(self.listen(ws, id))}
            try:
                done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
                for job in done:
                    job.result()
            finally:
                ear.close()
                for job in jobs:
                    job.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)

    async def send(self, ws, id, seq, ear):
        """Sends all events after number seq, and every new one as it happens. Also used for the apps at home."""
        while True:
            ear.wake.clear()
            client = self.client(id)                       # read again every time: its rights may have changed
            if not client:
                return
            for event in self.events.since(seq):
                view = self.events.view(event, client)
                seq = event['seq']
                if view:
                    await ws.send_json(dict(type='event', event=view))
            if ear.progress:
                view = self.events.view(ear.progress.pop(), client)
                if view:
                    await ws.send_json(dict(type='event', event=view))
            if seq >= self.events.newest():
                await ear.wake.wait()

    async def listen(self, ws, id):
        """What the service sends: confirmations of events, and requests."""
        jobs = set()
        try:
            async for message in ws:
                if message.type != aiohttp.WSMsgType.TEXT:
                    raise Refused('The service sent something unreadable.')
                said = unpack(message.data)
                if said.get('type') == 'ack' and isinstance(said.get('seq'), int) and 0 <= said['seq'] <= self.events.newest():
                    self.db.run('UPDATE clients SET acked=max(acked,?),seen=? WHERE id=?', said['seq'], time.time(), id)
                elif said.get('type') == 'request':
                    if len(jobs) >= MOST_JOBS:
                        await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
                    job = asyncio.create_task(self.answer(ws, id, said))
                    jobs.add(job)
                    job.add_done_callback(jobs.discard)
        finally:
            for job in list(jobs):
                job.cancel()

    async def answer(self, ws, id, said):
        """Carries out one request of a service and sends the answer back."""
        client = self.client(id)
        request = said.get('request') if isinstance(said.get('request'), str) and len(said['request']) <= 64 else None
        if not client:
            return
        path = said.get('path') if isinstance(said.get('path'), str) and len(said['path']) <= 300 else ''
        status, answer = await self.api.call(client, str(said.get('method', 'GET'))[:10].upper(), path, said.get('body'), link=True)
        if isinstance(answer, tuple):                      # a picture
            content = dict(content_type=answer[0], base64=base64.b64encode(answer[1]).decode())
        else:
            content = dict(body=answer)
        await ws.send_json(dict(type='response', request=request, status=status, **content))


class Ear:
    """Hears of every new event, for one open connection.

    wake is set whenever there is something new. Live progress has no number and is not stored:
    it waits in progress, and only the newest counts.
    """

    def __init__(self, events):
        self.events = events
        self.wake = asyncio.Event()
        self.progress = []
        events.taps.add(self.hear)

    def hear(self, event):
        if event['seq'] is None:
            self.progress[:] = [event]
        self.wake.set()

    def close(self):
        self.events.taps.discard(self.hear)


def unpack(data):
    """A message of a service, which must be a JSON object."""
    try:
        said = json.loads(data)
    except ValueError:
        raise Refused('The service sent something unreadable.')
    if not isinstance(said, dict):
        raise Refused('The service sent something unreadable.')
    return said
