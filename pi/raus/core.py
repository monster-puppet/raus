"""The API itself: the same requests and rights for every app and service, at home or on the internet.

API.md describes it for the people who write such an app or service.
"""
import asyncio
import json
import os
import re
import time

from .events import Events
from .keys import sha
from .rules import Bucket, No, command_id, extra, fields, iso, named, settings, text, when
from .watch import Watch
from .who import HAND, hide

VERSION = '1.0'                                            # of the API, not of the software

# What the sorting program says when it refuses to start, in the words for outside.
SAY = dict(
    busy='The machine is busy.',
    not_calibrated='The machine must be calibrated first.',
    compressor_resting='The compressor is too hot and rests for up to 15 minutes.',
    used='This batch was already started.',
    unknown_profile='This bean profile does not exist.',
    profile_not_ready='The machine has not seen these beans yet. They must be taught at the machine first.',
)
ORDER = ('name', 'profile', 'settings', 'external_ref', 'metadata')      # what can be said about a wished batch
PICTURE = re.compile(r'[0-9]{5,6}[AB]')
PROFILE_ID = re.compile(r'[a-z0-9][a-z0-9-]{0,59}')


class Api:
    """Answers the requests of everybody who may ask: the owner, apps at home, services on the internet.

    It keeps a picture of the machine (state, limits, error, free), which its watcher keeps current.
    """

    def __init__(self, store, machine, sorter, folder):
        self.db = store
        self.machine = machine                             # the keys and the id of this machine
        self.sorter = sorter                               # the sorting program
        self.folder = folder                               # the data folder: the pictures are in it
        self.events = Events(store, machine.id)
        self.version = '0.0.0'                             # of the software
        self.lock = asyncio.Lock()                         # one command at a time, and never during a look at the machine
        self.bucket = Bucket(20, 60)
        self.clock = {}                                    # for each connected service: seconds that its clock is ahead of ours
        self.state = None                                  # what the sorting program said last. None: it does not answer
        self.limits = {}                                   # between which values each setting of a batch must be
        self.error = store.get('error')                    # what is wrong with the machine, as a sentence, or None
        self.free = 0                                      # bytes left on the disk
        self.watch = Watch(self)

    # ---- how things look from outside
    @staticmethod
    def batch(row, client):
        """A batch with its result, as this client may see it."""
        data = json.loads(row['data']) if row['data'] else {}
        view = dict(id=row['id'], name=row['name'], profile=row['profile'], external_ref=row['ref'],
                    metadata=json.loads(row['meta']) if row['meta'] else None, outcome=row['outcome'],
                    started_at=iso(row['started']), ended_at=iso(row['ended']), **data)
        return hide(view, row['owner'], client)

    @staticmethod
    def item(row):
        """A batch that waits in the queue."""
        return dict(id=row['id'], name=row['name'], profile=row['profile'], settings=json.loads(row['settings']),
                    external_ref=row['ref'], metadata=json.loads(row['meta']) if row['meta'] else None, created_at=iso(row['created']))

    @staticmethod
    def profile(profile):
        """A bean profile, as the sorting program tells it."""
        return dict(id=profile['id'], name=profile['name'], ready=profile['ready'], settings=profile['settings'],
                    updated_at=iso(profile['updated']))

    @staticmethod
    def progress(state):
        now = state.get('batch_now') or {}
        return dict(beans=now.get('beans', 0), removed=now.get('quakers', 0), beans_per_second=now.get('rate', 0),
                    seconds=now.get('seconds', 0))

    @staticmethod
    def condition(state):
        compressor = 'resting' if state.get('resting') else 'hot' if state.get('hot') else 'ok'
        return dict(calibrated=bool(state['ready']), compressor=compressor)

    def queue(self):
        return self.db.all('SELECT * FROM queue ORDER BY pos')

    def profiles(self):
        return [self.profile(profile) for profile in (self.state or {}).get('profiles', [])]

    def find(self, id):
        """The bean profile with this id as the sorting program tells it, or None."""
        return next((profile for profile in (self.state or {}).get('profiles', []) if profile['id'] == id), None)

    def busy(self):
        return bool(self.state) and self.state['state'] in ('countdown', 'starting', 'running', 'stopping')

    def status(self):
        state = self.state
        if not state:
            return dict(state='offline')
        if self.busy() and state['job'] != 'sort':
            word = 'maintenance'                           # calibrating, teaching, checking: nothing for outside
        else:
            word = {'done': 'idle', 'running': 'sorting'}.get(state['state'], state['state'])
        status = dict(state=word, remote_allowed=not self.db.get('remote_off', False), queue_length=len(self.queue()), batch=None)
        if state['job'] == 'sort' and self.busy():
            status['batch'] = dict(id=state['batch_id'], name=state['batch'], countdown=state.get('countdown'), **self.progress(state))
        return status

    def health(self):
        state = self.state
        seconds = self.db.one('SELECT sum(ended-started) h FROM batches WHERE ended IS NOT NULL')['h'] or 0
        return dict(online=bool(state), **(self.condition(state) if state else {}), pressure_bar=(state or {}).get('bar'),
                    error=self.error, sorting_hours=round(seconds / 3600, 1), free_disk_gb=round(self.free / 1e9, 1))

    # ---- requests
    async def call(self, client, method, path, body=None, link=False):
        """One request. Returns (status, answer): the answer is an object, or (kind, bytes) for a picture.

        link: it came over the connection to a service on the internet. There a start must say until when it is meant.
        """
        try:
            if not self.bucket.ok(client.id or 'screen', time.monotonic()):
                raise No(429, 'too_many', 'Too many requests. Wait a moment.')
            if method == 'GET':
                return 200, self.read(client, path)
            if method not in ('POST', 'PATCH', 'PUT', 'DELETE'):
                raise No(405, 'invalid', 'Unknown method.')
            async with self.lock:
                return await self.write(client, method, path, body, link)
        except No as no:
            if method != 'GET' and no.status != 429:
                self.db.note(client.name, f'{method} {path[:80]}: {no.code}', False)
            return no.status, no.body()

    def may(self, client, right):
        if right not in client.rights:
            raise No(403, 'not_allowed', f'This service does not have the right "{right}".')

    async def look(self):
        """What the machine is doing right now, not a moment ago. Only with the lock held."""
        await self.watch.look()

    # ---- requests that only read
    def read(self, client, path):
        path, _, query = path.partition('?')
        parts = path.strip('/').split('/')
        asked = dict(pair.split('=', 1) for pair in query.split('&') if '=' in pair)
        if parts == ['machine']:
            return dict(id=self.machine.id, name=self.db.get('name', 'RAUS'), api=VERSION, software=self.version, limits=self.limits,
                        rights=sorted(client.rights), seq=self.events.newest(), time=iso(time.time()))
        if parts == ['status']:
            self.may(client, 'status.read')
            return self.status()
        if parts == ['health']:
            self.may(client, 'health.read')
            return self.health()
        if parts == ['queue']:
            self.may(client, 'status.read')
            return dict(items=[hide(self.item(row), row['owner'], client) for row in self.queue()])
        if parts == ['profiles']:
            self.may(client, 'status.read')
            return dict(items=self.profiles(), chosen=(self.state or {}).get('profile'))
        if parts == ['batches']:
            self.may(client, 'results.read')
            return self._batches(client, asked)
        if parts[0] == 'batches' and len(parts) in (2, 3, 4):
            return self._batch(client, parts)
        raise No(404, 'not_found', 'Unknown address.')

    def _batches(self, client, asked):
        """The newest batches first. before=<id of a batch>: the ones before that."""
        try:
            most = min(100, max(1, int(asked.get('limit', 50))))
        except ValueError:
            raise No(400, 'invalid', 'limit must be a number.')
        before = self.db.one('SELECT created FROM batches WHERE id=?', asked['before']) if 'before' in asked else None
        rows = self.db.all('SELECT * FROM batches WHERE created<? ORDER BY created DESC LIMIT ?',
                           before['created'] if before else 1e12, most)
        return dict(items=[self.batch(row, client) for row in rows])

    def _batch(self, client, parts):
        """batches/<id>, batches/<id>/pictures and batches/<id>/pictures/<picture>."""
        row = self.db.one('SELECT * FROM batches WHERE id=?', parts[1])
        self.may(client, 'results.read' if len(parts) == 2 else 'pictures.read')
        if not row or len(parts) > 2 and parts[2] != 'pictures':
            raise No(404, 'not_found', 'No such batch.')
        if len(parts) == 2:
            return self.batch(row, client)
        folder = os.path.join(self.folder, 'pictures', row['id'])
        if len(parts) == 3:
            return dict(items=self._picture_list(folder))
        if not PICTURE.fullmatch(parts[3]):
            raise No(404, 'not_found', 'No such picture.')
        try:
            with open(os.path.join(folder, parts[3] + '.jpg'), 'rb') as f:
                return 'image/jpeg', f.read()
        except OSError:
            raise No(404, 'not_found', 'This picture was deleted or never saved.')

    @staticmethod
    def _picture_list(folder):
        """One line per picture, as the sorting program wrote them. A line cut short by a power cut is left out."""
        pictures = []
        try:
            with open(os.path.join(folder, 'list.jsonl'), encoding='utf-8') as f:
                for line in f:
                    try:
                        pictures.append(json.loads(line))
                    except ValueError:
                        pass
        except OSError:
            pass
        return pictures

    # ---- requests that change something
    async def write(self, client, method, path, body, link):
        """Every command carries an id of its own. The same command sent twice is done once and gets the same answer."""
        body = {} if body is None else body
        parts = path.strip('/').split('/')
        if not isinstance(body, dict):
            raise No(400, 'invalid', 'Send a JSON object.')
        command = command_id(body.get('id'))
        fingerprint = sha(json.dumps([method, path, body], sort_keys=True))
        done = self.db.one('SELECT * FROM commands WHERE client=? AND id=?', client.id or '', command)
        if done:                                           # sent twice, for example after a broken connection
            if done['hash'] != fingerprint:
                raise No(409, 'id_used', 'This id was already used for another command.')
            return done['status'], json.loads(done['body'])
        body = {key: value for key, value in body.items() if key != 'id'}
        stop = (method, parts) == ('POST', ['stop'])
        if self.db.get('remote_off', False) and client.kind not in HAND and not stop:
            raise No(403, 'remote_off', 'Remote control is switched off on the machine.')
        start = method == 'POST' and parts in (['batches'], ['queue', 'next'])
        expires = body.pop('expires_at', None)
        if expires is None and link and start:
            raise No(400, 'invalid', 'expires_at is missing.')
        if expires is not None and not stop:               # judged by the clock of the service: the clock of the machine may be wrong
            left = when(expires) - (time.time() + self.clock.get(client.id, 0))
            if left < 0:
                raise No(409, 'expired', 'This command came too late.')
            if left > 60:
                raise No(400, 'out_of_range', 'expires_at may be at most 60 seconds ahead.')
        answer = await self.do(client, method, parts, body, command)
        self.db.run('INSERT INTO commands VALUES (?,?,?,?,?,?)',
                    client.id or '', command, fingerprint, answer[0], json.dumps(answer[1]), time.time())
        self.db.note(client.name, f'{method} {path[:80]}')
        return answer

    async def do(self, client, method, parts, body, command):
        """Carries out one command, and returns (status, answer)."""
        if (method, parts) == ('POST', ['stop']):
            self.may(client, 'run.stop')
            fields(body, ())
            await self.sorter.ask('POST', '/stop', {})
            return 200, dict(ok=True)
        if (method, parts) == ('POST', ['batches']):
            self.may(client, 'run.start')
            fields(body, ORDER)
            return await self.start(client, self._owner(client), self.order(body), command)
        if (method, parts) == ('POST', ['queue', 'next']):
            return await self._next(client, body, command)
        if (method, parts) == ('POST', ['queue']):
            return self._add(client, body, command)
        if parts[0] == 'queue' and len(parts) == 2 and method in ('PATCH', 'DELETE'):
            return self._change(client, method, parts[1], body)
        if (method, parts) == ('POST', ['again']) and client.kind in HAND:
            return await self._again(client, body, command)
        if parts[0] == 'profiles' and len(parts) == 2 and method in ('PUT', 'DELETE'):
            return await self._profile(client, method, parts[1], body)
        raise No(404, 'not_found', 'Unknown address.')

    @staticmethod
    def _owner(client):
        """Whose batch it is. What the owner of the machine starts or queues himself belongs to nobody."""
        return None if client.kind in HAND else client.id

    async def _next(self, client, body, command):
        """Starts the first batch of the queue. The caller says which one it means, in case the queue has changed."""
        self.may(client, 'run.start')
        fields(body, ('item',), ('item',))
        queue = self.queue()
        if not queue:
            raise No(409, 'queue_empty', 'The queue is empty.')
        first = queue[0]
        if first['id'] != body['item']:
            raise No(409, 'not_next', 'Another batch is first in the queue now.')
        return await self.start(client, first['owner'], first, command, first)

    def _add(self, client, body, command):
        """A new batch at the end of the queue."""
        self.may(client, 'queue.write')
        fields(body, ORDER)
        order = self.order(body)
        if len(self.queue()) >= 100:
            raise No(409, 'queue_full', 'The queue is full, at most 100 batches.')
        last = self.db.one('SELECT max(pos) m FROM queue')['m'] or 0
        row = dict(id='q_' + sha(f'{client.id} {command}')[:14], pos=last + 1, owner=self._owner(client), created=time.time(), **order)
        self.db.put('queue', **row)
        self.moved()
        return 201, self.item(row)

    def _change(self, client, method, id, body):
        """Takes a batch out of the queue, or changes it or its place. A service only reaches its own batches."""
        self.may(client, 'queue.write')
        row = self.db.one('SELECT * FROM queue WHERE id=?', id)
        if not row or (row['owner'] != client.id and client.kind not in HAND):
            raise No(404, 'not_found', 'No such batch in your queue.')
        if method == 'DELETE':
            fields(body, ())
            self.db.run('DELETE FROM queue WHERE id=?', id)
            self.moved()
            return 200, dict(ok=True)
        fields(body, ORDER + ('position',))
        new = dict(row)
        if set(body) - {'position'}:
            wish = {key: value for key, value in self.item(row).items() if key in ORDER}
            wish.update({key: value for key, value in body.items() if key != 'position'})
            new.update(self.order(wish))
        if 'position' in body:
            place = body['position']
            others = [other for other in self.queue() if other['id'] != id]
            if isinstance(place, bool) or not isinstance(place, int) or not 1 <= place <= len(others) + 1:
                raise No(400, 'out_of_range', f'position must be between 1 and {len(others) + 1}.')
            if place > 1:
                before = others[place - 2]['pos']
            else:
                before = others[0]['pos'] - 2 if others else 0
            after = others[place - 1]['pos'] if place <= len(others) else before + 2
            new['pos'] = (before + after) / 2              # between its two new neighbours
        self.db.run('UPDATE queue SET pos=?,name=?,ref=?,meta=?,profile=?,settings=? WHERE id=?',
                    new['pos'], new['name'], new['ref'], new['meta'], new['profile'], new['settings'], id)
        self.moved()
        return 200, self.item(new)

    async def _again(self, client, body, command):
        """After "wrong profile": the same batch with another profile, or in spite of the colour. Only for the owner."""
        row = self.db.one('SELECT * FROM batches WHERE id=?', named(body.get('batch')))
        if not row:
            raise No(404, 'not_found', 'No such batch.')
        wish = dict(name=row['name'], profile=body.get('profile') or row['profile'])
        order = self.order({key: value for key, value in wish.items() if value})
        order = dict(order, ref=row['ref'], meta=row['meta'])
        return await self.start(client, row['owner'], order, command, force=body.get('force') is True)

    async def _profile(self, client, method, id, body):
        """Makes, changes or deletes a bean profile. The colours are taught at the machine, never from outside."""
        self.may(client, 'profiles.write')
        have = self.find(id)
        if not PROFILE_ID.fullmatch(id):
            raise No(400, 'invalid', 'A profile id is made of small letters, digits and -.')
        if method == 'DELETE':
            if not have:
                raise No(404, 'not_found', 'No such profile.')
            fields(body, ())
            await self.sorter.ask('POST', '/profile', dict(id=id, remove=True))
            await self.look()
            return 200, dict(ok=True)
        fields(body, ('name', 'settings'), () if have else ('name',))
        wish = dict(id=id, settings=settings(body.get('settings') or {}, self.limits))
        if body.get('name') is not None:
            wish['name'] = text(body['name'], 'name', 60, False)
        if not have and len(self.profiles()) >= 200:
            raise No(409, 'too_many', 'At most 200 bean profiles.')
        answer = await self.sorter.ask('POST', '/profile', wish)
        if answer.get('error'):
            raise No(400, 'invalid', answer['error'])
        await self.look()
        saved = self.find(id)
        if not saved:                                      # the sorting program stopped answering right after it
            raise No(503, 'machine_offline', 'The sorting program does not answer.')
        return 200, self.profile(saved)

    def order(self, wish):
        """A wished batch, checked, in the form of a row.

        Without a profile it gets the one that is chosen on the machine now.
        settings: only what should differ from the profile.
        """
        ref, metadata = extra(wish)
        profile = wish.get('profile') or (self.state or {}).get('profile')
        known = self.find(profile)
        if profile and not known:
            raise No(400, 'unknown_profile', SAY['unknown_profile'])
        if not known or not known['ready']:
            raise No(409, 'profile_not_ready', SAY['profile_not_ready'])
        own = settings(wish.get('settings') or {}, self.limits)
        return dict(name=text(wish.get('name') or '', 'name', 60), ref=ref, meta=json.dumps(metadata) if metadata is not None else None,
                    profile=profile, settings=json.dumps(own))

    def moved(self):
        """Tells everybody that the queue has changed."""
        queue = self.queue()
        self.events.emit('queue.changed', dict(length=len(queue), first=queue[0]['id'] if queue else None))

    def add_batch(self, **columns):
        """A batch that has begun and has no result yet. The watcher gives it one, also after a power cut."""
        self.db.put('batches', **columns)
        self.watch.unfinished = True

    async def start(self, client, owner, order, command, item=None, force=False):
        """Starts a batch. From the touchscreen at once, from everywhere else after a countdown on the machine.

        item: the row of the queue that it comes from. It is kept, in case the start is cancelled in the countdown.
        """
        batch = 'b_' + sha(f'{client.id} {command}')[:14]
        answer = 202, dict(batch=batch, countdown=0 if client.kind == 'screen' else 5)
        if self.db.one('SELECT 1 FROM batches WHERE id=?', batch):
            return answer                                  # this program was cut off right after starting it
        self.add_batch(id=batch, owner=owner, name=order['name'], ref=order['ref'], meta=order['meta'], profile=order['profile'],
                       created=time.time(), item=json.dumps(item) if item else None)
        wish = dict(job='sort', batch=order['name'], id=batch, by=None if client.kind == 'screen' else client.name,
                    use=json.loads(order['settings']), profile=order['profile'], force=force)
        try:
            said = await self.sorter.ask('POST', '/start', wish)
        except No:
            self.db.run('DELETE FROM batches WHERE id=?', batch)
            raise
        if said.get('error'):
            self.db.run('DELETE FROM batches WHERE id=?', batch)
            raise No(409, said.get('code') or 'busy', SAY.get(said.get('code'), said['error']))
        if item:
            self.db.run('DELETE FROM queue WHERE id=?', item['id'])
            self.moved()
        return answer
