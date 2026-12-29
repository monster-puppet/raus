"""Who is asking: the owner at the machine, an app at home, or a service on the internet."""
import json

from .keys import RIGHTS

HAND = ('screen', 'phone')                                 # the kinds that the owner has let in completely


class Owner:
    """The touchscreen, or a phone that was approved as a control page. It may do everything."""

    def __init__(self, id=None, name='Touchscreen'):
        self.id = id                                       # the phone as a client, or None for the touchscreen
        self.name = name
        self.kind = 'phone' if id else 'screen'
        self.rights = set(RIGHTS)
        self.address = None


class Client:
    """An app at home or a service on the internet: one row of the table clients.

    It may do what the owner has ticked for it, and nothing that is not a right (any more).
    """

    def __init__(self, row):
        self.row = row
        self.id = row['id']
        self.kind = row['kind']
        self.name = row['name']
        self.address = row['address']
        self.rights = set(json.loads(row['rights'])) & set(RIGHTS)


def hide(data, owner, client):
    """What a service has attached to its own batch (external_ref, metadata) is only for that service.

    owner: the client that the batch belongs to. Everybody else gets the data without the two.
    """
    if owner is not None and owner == client.id:
        return data
    return {key: value for key, value in data.items() if key not in ('external_ref', 'metadata')}
