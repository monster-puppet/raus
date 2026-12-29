"""What happens at the machine, as a numbered row of events.

Apps and services get them over their open connection. Each one remembers the number of the last
event it has, so nothing is lost when a connection breaks.
"""
import json
import secrets
import time

from .rules import iso
from .who import hide

# The right that is needed to be told of each kind of event.
NEED = {
    'machine.online': 'status.read',
    'batch.countdown': 'status.read',
    'batch.started': 'status.read',
    'batch.progress': 'status.read',
    'batch.cancelled': 'status.read',
    'batch.finished': 'results.read',
    'pictures.ready': 'pictures.read',
    'queue.changed': 'status.read',
    'queue.waiting': 'status.read',
    'profile.changed': 'status.read',
    'health.changed': 'health.read',
    'error.raised': 'health.read',
    'error.cleared': 'health.read',
}


class Events:
    """The events in the database, and everybody who wants to hear of a new one at once."""

    def __init__(self, store, machine):
        self.db = store
        self.machine = machine                             # the id of this machine: every event carries it
        self.taps = set()                                  # functions that are called with every new event

    def emit(self, type, data, owner=None, keep=True):
        """Something has happened. owner: the service whose batch it is about.

        keep=False is for live progress: it is passed on, but not stored and has no number.
        """
        event = dict(id=secrets.token_hex(12), seq=None, type=type, at=time.time(), need=NEED[type], owner=owner, data=data)
        if keep:
            added = self.db.run('INSERT INTO events (id,type,at,need,owner,data) VALUES (?,?,?,?,?,?)',
                                event['id'], type, event['at'], event['need'], owner, json.dumps(data))
            event['seq'] = added.lastrowid
        for tap in list(self.taps):
            tap(event)

    def since(self, seq, most=50):
        """The next events after number seq, as they are stored."""
        return self.db.all('SELECT * FROM events WHERE seq>? ORDER BY seq LIMIT ?', seq, most)

    def newest(self):
        return self.db.one('SELECT max(seq) m FROM events')['m'] or 0

    def oldest(self):
        return self.db.one('SELECT min(seq) m FROM events')['m'] or 0

    def view(self, event, client):
        """An event as this client may see it, or None if it may not."""
        if event['need'] not in client.rights:
            return None
        data = json.loads(event['data']) if isinstance(event['data'], str) else event['data']
        return dict(id=event['id'], seq=event['seq'], type=event['type'], at=iso(event['at']), machine=self.machine,
                    data=hide(data, event['owner'], client))
