"""Connecting something new: one at a time, and always started and approved on the machine."""
import asyncio
import json
import secrets
import time

from .keys import RIGHTS, Code, sha
from .link import Refused
from .rules import No, known_rights

ANSWER_WITHIN = 300                                        # seconds that the owner has to approve or decline
COLLECT_WITHIN = 600                                       # seconds that a phone or app has to fetch its key


class Gate:
    """The gate is closed until the owner taps Connect on the machine. Then, for five minutes, it shows a code.

    At home (kind 'home'): a phone types the code in, or an app proves that it knows it. That is the knock.
    On the internet (kind 'internet'): the machine calls the service and shows the code there; the
    user of the service types it in on its website. In both cases the owner then sees on the machine
    who asks (want) and approves or declines.

    A phone or an app waits with a ticket, and collects its key with it once the owner has approved.
    """

    def __init__(self, api, links):
        self.api = api
        self.db = api.db
        self.links = links
        self.clear()

    def clear(self, note=None):
        self.code = None                                   # the code that is on the screen
        self.kind = None                                   # 'home' or 'internet'
        self.service = None                                # the service that is being connected: address and name
        self.want = None                                   # who asks to be let in, for the owner to decide
        self.end = 0                                       # until when the owner can decide
        self.answer = None                                 # for a service: becomes the rights it gets, or None
        self.job = None                                    # the task that talks to the service
        self.ticket = None                                 # what the phone or app holds while it waits
        self.note = note                                   # a sentence for the screen: how it ended

    def busy(self):
        return bool(self.code and self.code.alive() or self.want and time.monotonic() < self.end)

    def show(self):
        """The gate for the screen. Looking at it also closes what has run out of time."""
        if self.want and time.monotonic() >= self.end:
            self.stop('Nobody answered in time.')
        if self.code and not self.code.alive() and not self.want:
            self.stop('The code is no longer valid.')
        want = self.want and dict(id=self.want['id'], name=self.want['name'], kind=self.want['kind'], address=self.want.get('address'),
                                  account=self.want.get('account'), rights=self.want['rights'])
        shown = self.code if self.code and self.code.alive() else None
        return dict(code=shown.text if shown else None, left=int(shown.end - shown.now()) if shown else None,
                    kind=self.kind, service=self.service, want=want, note=self.note)

    def stop(self, note=None):
        """Closes the gate. A key that was approved but not collected yet can still be collected."""
        if self.answer and not self.answer.done():
            self.answer.set_result(None)
        if self.job and self.job is not asyncio.current_task():
            self.job.cancel()
        approved = self.ticket if self.ticket and self.ticket['state'] == 'approved' else None
        self.clear(note)
        self.ticket = approved

    # ---- at home
    def open(self):
        self.stop()
        self.kind = 'home'
        self.code = Code()

    async def knock(self, name, kind, rights, code=None, proof=None):
        """A phone (with the code) or an app (with a proof of the code) asks to be let in. Returns its ticket."""
        if self.kind != 'home' or not self.code or not self.code.alive():
            raise No(403, 'closed', 'First tap "Connect" on the machine.')
        if kind == 'app' and not proof:
            raise No(400, 'invalid', 'proof is missing.')
        shown = self.code
        pin = self.api.machine.pin
        typed = code if kind == 'phone' else None
        loop = asyncio.get_running_loop()
        right = await loop.run_in_executor(None, shown.right, typed, proof, pin)       # the proof takes a moment to work out
        if not right:
            self.db.note(name, 'Wrong code', False)
            raise No(403, 'wrong_code', 'Wrong code.' if shown.alive() else 'Wrong code too many times. Make a new one on the machine.')
        self.want = dict(id=secrets.token_hex(8), name=name, kind=kind, rights=rights)
        self.end = time.monotonic() + ANSWER_WITHIN
        self.ticket = dict(key=secrets.token_urlsafe(24), state='waiting', want=self.want['id'], end=time.monotonic() + COLLECT_WITHIN)
        return self.ticket['key']

    def collect(self, ticket):
        """What became of a knock. The key is handed out once."""
        held = self.ticket
        if not held or not secrets.compare_digest(str(ticket).encode(), held['key'].encode()) or time.monotonic() > held['end']:
            return dict(state='declined')
        if held['state'] != 'approved':
            return dict(state='waiting')
        self.ticket = None
        return dict(state='approved', client=held['client'], key=held['secret'], rights=held['rights'])

    # ---- on the internet
    async def call(self, origin):
        """Asks the service at this address how to connect, then shows it a code."""
        self.stop()
        self.kind = 'internet'
        asking = self.service = dict(address=origin, name=None)
        try:
            found = await self.links.discover(origin)
        except BaseException:
            if self.service is asking:
                self.stop()                                # nothing came of it: the screen must not go on saying "Contacting"
            raise
        if self.service is not asking:
            return                                         # the owner has started something else in the meantime
        self.service = dict(address=origin, name=found['name'])
        self.code = Code()
        self.job = asyncio.create_task(self._pair(origin, found))

    async def _pair(self, origin, found):
        async def claimed(account):
            """The user of the service has typed the code in: now the owner decides. Returns the rights, or None."""
            self.code.spend()
            self.want = dict(id=secrets.token_hex(8), name=found['name'], kind='service', address=origin, account=account,
                             rights=found['rights'])
            self.end = time.monotonic() + ANSWER_WITHIN
            self.answer = asyncio.get_running_loop().create_future()
            return await self.answer

        try:
            rights = await self.links.pair(origin, found['socket'], self.code.text, self.code.LIFE, claimed)
            if rights is None:
                self.clear(self.note)
                return
            before = self.db.one("SELECT id FROM clients WHERE kind='service' AND address=?", origin)
            if before:                                     # connected once already: the new connection takes its place
                await self.links.drop(before['id'])
            service = dict(kind='service', name=found['name'], address=origin, socket=found['socket'],
                           account=(self.want or {}).get('account'))
            self.save(service, rights, id=before and before['id'])
            self.clear(found['name'] + ' is connected.')
        except asyncio.CancelledError:
            raise
        except (Refused, No) as refusal:
            self.clear(str(refusal))
        except Exception as error:
            print('pair:', type(error).__name__, error, flush=True)
            self.clear('No contact with the service.')

    # ---- the owner decides
    def save(self, client, rights, key=None, id=None):
        """Writes down who is connected now. Of a key only its hash is kept. Returns the id."""
        id = id or 'c_' + secrets.token_hex(6)
        self.db.run('DELETE FROM clients WHERE id=?', id)
        self.db.put('clients', id=id, rights=json.dumps(sorted(rights)), key_hash=sha(key) if key else None,
                    created=time.time(), seen=time.time(), acked=self.api.events.newest(), **client)
        self.db.note('Owner', f"Connected {client['name']}: " + (', '.join(sorted(rights)) or 'no rights'))
        if client['kind'] == 'service':
            self.links.add(id)
        return id

    def decide(self, id, rights):
        """The owner has tapped Approve (with the rights that are ticked) or Decline (rights is None)."""
        want = self.want
        decided = bool(self.answer and self.answer.done())             # tapped a second time
        if not want or want['id'] != id or time.monotonic() >= self.end or decided:
            raise No(409, 'gone', 'This request is no longer there.')
        if rights is not None:
            rights = set(RIGHTS) if want['kind'] == 'phone' else known_rights(rights)
        if rights is None:
            self.db.note('Owner', f"Declined {want['name']}")
        if want['kind'] == 'service':
            self.answer.set_result(rights)                 # the task that talks to the service goes on from here
            self.end = time.monotonic() + 30
            return
        if rights is None:
            self.clear()
            return
        key = secrets.token_urlsafe(32)
        client = self.save(dict(kind=want['kind'], name=want['name']), rights, key)
        approved = self.ticket
        approved.update(state='approved', secret=f'{client}.{key}', client=client, rights=sorted(rights))
        self.clear(want['name'] + ' is connected.')
        self.ticket = approved
