"""Looks for new software on GitHub and installs it, only if it carries the right signature and only when the owner says so."""
import asyncio
import base64
import hashlib
import importlib.util
import json
import os
import random
import sys
import time

import aiohttp
from cryptography.hazmat.primitives.asymmetric import ed25519

import where

from .rules import No

# The public half of the key. The secret half is kept at GitHub and signs every release.
KEY = 'SQUh96f4JXfTqARLcpVtBQX+5gLqG+wBf89BaVAcK80='
HOME = 'https://github.com/monster-puppet/raus/releases/latest/download/'
TOP = os.path.dirname(where.HERE)                          # the folder of the whole software
MOST = 50_000_000                                          # bytes: no release is bigger than this


def launcher():
    """The launcher's own functions: it knows where the versions live. Its file is never replaced by an update."""
    path = os.path.join(os.environ.get('RAUS_LAUNCH', TOP), 'launch.py')
    spec = importlib.util.spec_from_file_location('raus_launch', path)
    module = importlib.util.module_from_spec(spec)
    arguments = sys.argv
    sys.argv = sys.argv[:1] + (['virtual'] if 'virtual' in sys.argv else [])      # all it should see of our arguments
    try:
        spec.loader.exec_module(module)
    finally:
        sys.argv = arguments
    return module


def signed(data, signature, key=KEY):
    """Does this signature of the data come from the secret half of the key?"""
    try:
        ed25519.Ed25519PublicKey.from_public_bytes(base64.b64decode(key)).verify(base64.b64decode(signature), b'raus-update-v1\n' + data)
        return True
    except Exception:
        return False


class Update:
    """What the Software part of the page shows and does.

    version: the software that runs now. found: a newer release, if one was seen.
    work: 'check', 'install' or 'restart' while it is busy. error: why the last try did not work.
    """

    def __init__(self, api, test=False):
        self.api = api
        self.db = api.db
        # Another place to look and another key can only be given to the pretend machine, for tests.
        self.home = os.environ.get('RAUS_UPDATE_URL', HOME) if test else HOME
        self.key = os.environ.get('RAUS_UPDATE_KEY', KEY) if test else KEY
        self.test = test and self.home != HOME
        self.lock = asyncio.Lock()
        self.work = None
        self.error = None
        self.job = None
        self.able = 'RAUS_LAUNCH' in os.environ            # started by the launcher: only then can it change versions
        self.launcher = launcher() if self.able else None
        self.version = self.launcher.version(TOP) if self.launcher else where.version()
        self.found = self.db.get('update')
        if self.found and not self.newer(self.found['version']):
            self.found = None

    def newer(self, version):
        launcher = self.launcher
        return bool(launcher and launcher.OK.fullmatch(version) and launcher.order(version) > launcher.order(self.version))

    def show(self):
        state = self.launcher.load() if self.launcher else {}          # what the launcher has written down
        found = self.found if self.found and self.newer(self.found['version']) else None
        if found:
            found = dict(version=found['version'], notes=found['notes'], date=found.get('date'),
                         failed=found['version'] in (state.get('failed') or []))
        return dict(version=self.version, found=found, checked=self.db.get('checked'), work=self.work, error=self.error,
                    note=state.get('note'), trial=bool(state.get('trial')), able=self.able)

    async def fetch(self, url, most):
        """Downloads a file of at most so many bytes."""
        timeout = aiohttp.ClientTimeout(total=300, sock_connect=15, sock_read=30)
        async with aiohttp.ClientSession(timeout=timeout, headers={'User-Agent': 'RAUS/' + self.version}) as http:
            async with http.get(url) as answer:
                if answer.status == 404:
                    raise No(404, 'none', 'There is no release yet.')
                if answer.status != 200 or (answer.url.scheme != 'https' and not self.test):
                    raise No(502, 'no_update', 'The update could not be fetched.')
                data = bytearray()
                async for piece in answer.content.iter_chunked(65536):
                    data += piece
                    if len(data) > most:
                        raise No(502, 'no_update', 'The update is too big.')
                return bytes(data)

    # ---- looking
    async def check(self):
        if self.lock.locked():
            raise No(409, 'busy', 'Already working on it.')
        async with self.lock:
            self.work = 'check'
            self.error = None
            try:
                await self._check()
            except No as no:
                nothing_yet = no.code == 'none'
                self.error = None if nothing_yet else no.text
                self.db.set('checked', time.time() if nothing_yet else self.db.get('checked'))
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
                self.error = 'GitHub could not be reached.'
            finally:
                self.work = None

    async def _check(self):
        raw = await self.fetch(self.home + 'update.json', 100_000)
        signature = await self.fetch(self.home + 'update.json.sig', 1000)
        if not signed(raw, signature.strip(), self.key):
            raise No(502, 'bad_signature', 'The update is not signed by RAUS. It was refused.')
        try:
            said = json.loads(raw)
            version = said['version']
            found = dict(version=version, notes=str(said['notes'])[:4000], date=str(said.get('date'))[:30], sha256=said['sha256'],
                         size=int(said['size']), file=said['file'], needs=[str(need) for need in said.get('needs', [])][:50])
        except (ValueError, KeyError, TypeError):
            raise No(502, 'no_update', 'The update is damaged.')
        launcher = self.launcher
        if not launcher or not launcher.OK.fullmatch(version) or found['file'] != f'raus-{version}.zip' or not 0 < found['size'] <= MOST:
            raise No(502, 'no_update', 'The update is damaged.')
        self.db.set('checked', time.time())
        self.found = found if self.newer(version) else None
        self.db.set('update', self.found)

    async def hourly(self):
        """Looks about once an hour, the first time a little while after the start."""
        await asyncio.sleep(random.uniform(20, 120))
        while True:
            try:
                await self.check()
            except No:
                pass
            await asyncio.sleep(3600 * random.uniform(0.9, 1.1))

    # ---- installing
    async def install(self, version):
        """Fetches, checks and unpacks the version that was found.

        Then the launcher changes over, watches the new version, and goes back if it does not work.
        This only begins it: the page follows the rest through work and error.
        """
        found = self.found
        if not self.able:
            raise No(409, 'no_launcher', 'Updates need the launcher: start the machine with launch.py.')
        if not found or found['version'] != version or not self.newer(version):
            raise No(409, 'gone', 'This update is no longer there. Check again.')
        if self.launcher.load().get('trial'):
            raise No(409, 'busy', 'The last update is still being tested. Try again in two minutes.')
        async with self.api.lock:
            await self.api.look()                          # what it is doing right now, not a moment ago
        if self.api.busy():
            raise No(409, 'busy', 'Wait until the machine has finished.')
        if self.lock.locked():
            raise No(409, 'busy', 'Already working on it.')
        self.job = asyncio.create_task(self._install(found))

    async def _install(self, found):
        async with self.lock:
            self.work = 'install'
            self.error = None
            try:
                missing = [need for need in found['needs'] if not importlib.util.find_spec(need)]
                if missing:
                    parts = ', '.join(missing)
                    raise No(409, 'missing', f'This update needs parts that are not on this Pi yet: {parts}. See START_HERE.txt.')
                # in a test everything lies in one folder; at GitHub every version has its own
                place = self.home if self.test else self.home.replace('/latest/download/', f"/download/v{found['version']}/")
                package = await self.fetch(place + found['file'], MOST)
                if len(package) != found['size'] or hashlib.sha256(package).hexdigest() != found['sha256']:
                    raise No(502, 'no_update', 'The update was damaged on the way. Try again.')
                await asyncio.get_running_loop().run_in_executor(None, self.launcher.unpack, package, found['version'])
                for _ in range(600):                       # somebody may have started a batch in the meantime
                    if not self.api.busy():
                        break
                    await asyncio.sleep(1)
                else:
                    raise No(409, 'busy', 'The machine was busy for too long. Try again later.')
                self.db.note('Owner', f"Update to {found['version']}")
                self.launcher.switch(found['version'])
                self.work = 'restart'
                await asyncio.sleep(30)                    # the launcher stops this program before that
            except No as no:
                self.error = no.text
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
                self.error = 'The update could not be fetched.'
            except Exception as error:
                self.error = 'The update could not be installed.'
                print('update:', type(error).__name__, error, flush=True)
            finally:
                self.work = None
