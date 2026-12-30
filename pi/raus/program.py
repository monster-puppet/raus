"""Puts the connection program together and keeps it running."""
import asyncio
import ssl

from aiohttp import web

from where import ADMIN, HTTPS, PORT

from .core import Api
from .door import Door
from .gate import Gate
from .keys import Machine
from .link import Links
from .panel import Panel
from .sorting import Sorter
from .store import Store
from .update import Update

HOUR = 3600


class Program:
    """Everything the connection program is made of, around the data folder of one machine.

    virtual: it runs with the pretend machine on a PC. Then the door at home only opens on that PC,
    and services may also be on that PC, without https.
    """

    def __init__(self, folder, virtual=False):
        self.folder = folder
        self.virtual = virtual
        self.db = Store(folder)
        self.machine = Machine(folder)
        self.api = Api(self.db, self.machine, Sorter(PORT), folder)
        self.links = Links(self.api, test=virtual)
        self.gate = Gate(self.api, self.links)
        self.update = Update(self.api, virtual)
        self.update.gate = self.gate
        self.api.version = self.update.version
        self.sockets = {}                                  # for each app at home: its open connections for events
        self.panel = Panel(self)
        self.door = Door(self)

    async def run(self):
        """Opens both doors, connects to the services, and watches the machine until the program is stopped."""
        safe = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        safe.minimum_version = ssl.TLSVersion.TLSv1_3
        safe.load_cert_chain(self.machine.certfile, self.machine.keyfile)
        inner = web.AppRunner(self.panel.inner_door(), access_log=None)
        home = web.AppRunner(self.door.app(), access_log=None)
        await inner.setup()
        await home.setup()
        await web.TCPSite(inner, '127.0.0.1', ADMIN).start()
        await web.TCPSite(home, '127.0.0.1' if self.virtual else '0.0.0.0', HTTPS, ssl_context=safe).start()
        self.api.events.emit('machine.online', dict(name=self.db.get('name', 'RAUS')))
        self.links.begin()
        jobs = [asyncio.create_task(self.api.watch.run())]
        if self.update.able:
            jobs.append(asyncio.create_task(self.update.hourly()))
            jobs.append(asyncio.create_task(self.update.by_itself()))
        print(f'Connections: https://localhost:{HTTPS}', flush=True)
        try:
            while True:
                try:
                    await self.api.watch.clean()
                except Exception as error:                 # tidying up must never end the connections
                    print('tidying up:', type(error).__name__, error, flush=True)
                await asyncio.sleep(HOUR)
        finally:
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            await self.links.close()
            await self.api.sorter.close()
            await inner.cleanup()
            await home.cleanup()
