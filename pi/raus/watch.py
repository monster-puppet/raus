"""Watches the machine: what happens there becomes events and results, no matter who caused it."""
import asyncio
import json
import os
import shutil
import time

from .rules import No
from .who import Owner

OWN = ('target_rate', 'strict', 'stop_after')              # the settings of a batch that can be chosen from outside
PAUSE = 0.25                                               # seconds between two looks at the machine
RESULTS_EVERY = 5.0                                        # seconds: results are asked for at least this often
GIVE_UP = 10                                               # seconds before a started batch without a result counts as failed
DAY = 86400


class Watch:
    """Works for the Api: keeps its picture of the machine current, and tells what has changed.

    The sorting program knows nothing of apps and services. It only says what it is doing (/state)
    and keeps one line per finished batch (/results). This turns both into events and stored batches.
    """

    def __init__(self, api):
        self.api = api
        self.db = api.db
        self.events = api.events
        self.misses = 0                                    # looks in a row without an answer
        self.profiles = self.db.get('profiles')            # the bean profiles as they were told last
        self.condition = self.db.get('health')             # the condition of the machine as it was told last
        self.live = dict(id=None, phase=None, at=0)        # the running batch: what has been told of it so far
        self.waiting = None                                # the batch in the queue that was told to be waiting
        self.unfinished = True                             # there may be batches without a result in the database
        self.asked = None                                  # when the results were last asked for. None: ask now
        self.seen = None                                   # (state, job, batch) of the machine at that time

    async def run(self):
        """Looks at the machine four times a second, for as long as the program runs."""
        while True:
            try:
                async with self.api.lock:
                    await self.look()
            except asyncio.CancelledError:
                raise
            except No:
                pass
            except Exception as error:
                print('watch:', type(error).__name__, error, flush=True)
            await asyncio.sleep(PAUSE)

    async def look(self):
        """Asks the sorting program what it is doing, and tells everything that is new."""
        api = self.api
        try:
            state = await api.sorter.ask('GET', '/state')
        except No:
            self.misses += 1
            self.asked = None                              # it may have been started again: ask for results next time
            if self.misses == 8:
                api.state = None
                self.trouble('The sorting program does not answer.')
            return
        self.misses = 0
        api.state = state
        api.limits = {key: tuple(state['limits'][key]) for key in OWN}
        self._profiles(state)
        self._condition(state)
        self.trouble(state['error'])
        batch = state['batch_id'] if state['job'] == 'sort' else None
        if batch and api.busy():
            self.follow(state, batch)
        await self._results(state)
        if not api.busy() and self.unfinished:
            self._give_up()
        self._waiting()

    def trouble(self, message):
        """The error of the machine has changed, cleared or come up."""
        api = self.api
        if message == api.error:
            return
        if api.error:
            self.events.emit('error.cleared', dict(message=api.error))
        if message:
            self.events.emit('error.raised', dict(message=message))
        api.error = message
        self.db.set('error', message)

    def _profiles(self, state):
        new = {profile['id']: self.api.profile(profile) for profile in state['profiles']}
        if self.profiles == new:
            return
        for id in {**(self.profiles or {}), **new}:
            if self.profiles is not None and self.profiles.get(id) != new.get(id):
                self.events.emit('profile.changed', dict(new[id], deleted=False) if id in new else dict(id=id, deleted=True))
        self.profiles = new
        self.db.set('profiles', new)

    def _condition(self, state):
        condition = self.api.condition(state)
        if condition != self.condition:
            self.condition = condition
            self.db.set('health', condition)
            self.events.emit('health.changed', condition)

    def follow(self, state, batch):
        """A batch is being sorted: tells of its countdown, its start and, once a second, its progress."""
        row = self.db.one('SELECT * FROM batches WHERE id=?', batch)
        if not row:                                        # started at the machine itself
            self.api.add_batch(id=batch, name=state['batch'], profile=(state.get('using') or {}).get('id'), created=time.time())
            row = self.db.one('SELECT * FROM batches WHERE id=?', batch)
        about = dict(batch=batch, name=row['name'], profile=row['profile'], external_ref=row['ref'],
                     metadata=json.loads(row['meta']) if row['meta'] else None)
        if state['state'] == 'countdown' and self.live['id'] != batch:
            self.live = dict(id=batch, phase='countdown', at=0)
            self.events.emit('batch.countdown', dict(about, seconds=state['countdown']), row['owner'])
        if state['state'] in ('starting', 'running') and (self.live['id'], self.live['phase']) != (batch, 'run'):
            self.live = dict(id=batch, phase='run', at=0)
            if not row['started']:
                self.db.run('UPDATE batches SET started=? WHERE id=?', time.time(), batch)
                self.events.emit('batch.started', about, row['owner'])
        if state['state'] == 'running' and time.monotonic() - self.live['at'] >= 1:
            self.live['at'] = time.monotonic()
            self.events.emit('batch.progress', dict(batch=batch, **self.api.progress(state)), row['owner'], keep=False)

    async def _results(self, state):
        """Fetches the results that the sorting program has written since the last one we have.

        A result is written when a job ends, and then the state of the machine changes. So it is enough
        to ask when the state has changed, when a batch waits for its result, and every few seconds
        to be sure. Asking four times a second costs the sorting program time that it needs for sorting.
        """
        seen = state['state'], state['job'], state['batch_id']
        waits = self.unfinished and not self.api.busy()
        if self.asked is not None and seen == self.seen and not waits and time.monotonic() - self.asked < RESULTS_EVERY:
            return
        self.asked = None                                  # if this fails, the next look asks again
        for result in await self.api.sorter.ask('GET', f"/results?after={self.db.get('result', 0)}"):
            self.finish(result)
        self.asked, self.seen = time.monotonic(), seen

    def finish(self, result):
        """One line of the sorting program's results: the batch gets its outcome, and everybody is told."""
        with self.db.together():
            self._finish(result)

    def _finish(self, result):
        def stored():
            return self.db.one('SELECT * FROM batches WHERE id=?', result['batch'])

        row = stored()
        if result.get('n'):
            self.db.set('result', result['n'])
        if not row:                                        # sorted while this program was not running
            self.api.add_batch(id=result['batch'], name=result['name'], profile=result.get('profile'), created=result['started'])
            row = stored()
        if row['outcome']:
            return
        if result['outcome'] == 'cancelled':
            # stopped during the countdown: nothing was sorted, and a batch from the queue goes back to its place
            self.db.run('DELETE FROM batches WHERE id=?', row['id'])
            if row['item']:
                self.db.put('queue', **json.loads(row['item']))
                self.api.moved()
            about = dict(batch=row['id'], name=row['name'], external_ref=row['ref'],
                         metadata=json.loads(row['meta']) if row['meta'] else None)
            self.events.emit('batch.cancelled', about, row['owner'])
            return
        beans, removed = result['beans'], result['removed']
        data = dict(seconds=result['seconds'], beans=beans, removed=removed,
                    removed_percent=round(100 * removed / beans, 1) if beans else None, settings=result['settings'],
                    pictures=result['pictures'], pictures_missing=result['pictures_missing'], error=result['error'],
                    reason=result.get('reason'), weight_g=None)
        self.db.run('UPDATE batches SET outcome=?,started=?,ended=?,data=? WHERE id=?',
                    result['outcome'], result['started'], result['ended'], json.dumps(data), row['id'])
        view = self.api.batch(stored(), Owner(row['owner']))           # as its owner sees it: with everything
        self.events.emit('batch.finished', dict(batch=view.pop('id'), **view), row['owner'])
        if result['pictures']:
            pictures = dict(batch=row['id'], pictures=result['pictures'], pictures_missing=result['pictures_missing'])
            self.events.emit('pictures.ready', pictures, row['owner'])

    def _give_up(self):
        """A batch was started, the machine is not busy, and there is no result: the power went off in between."""
        for row in self.db.all('SELECT * FROM batches WHERE outcome IS NULL AND created<?', time.time() - GIVE_UP):
            self.finish(dict(batch=row['id'], name=row['name'], outcome='failed', started=row['started'] or row['created'], ended=None,
                             seconds=None, beans=None, removed=None, settings=None, pictures=0, pictures_missing=0,
                             error='Interrupted, for example by a power cut.'))
        self.unfinished = bool(self.db.one('SELECT 1 FROM batches WHERE outcome IS NULL LIMIT 1'))

    def _waiting(self):
        """Tells once when the machine is free and a batch of the queue is next."""
        queue = self.api.queue()
        first = queue[0]['id'] if queue and not self.api.busy() else None
        if first != self.waiting:
            self.waiting = first
            if first:
                self.events.emit('queue.waiting', self.api.item(queue[0]), queue[0]['owner'])

    # ---- keeping the disk free
    async def clean(self, days=30, least=2e9):
        """Forgets what is too old, and deletes pictures: after 30 days, or earlier when the disk is nearly full.

        Deleting thousands of files takes seconds, so it is done beside the rest of the program.
        """
        self.db.tidy()
        api = self.api
        api.free = shutil.disk_usage(api.folder).free      # known at once, as it is before anything is deleted
        sorting = api.state['batch_id'] if api.state and api.busy() else None
        api.free = await asyncio.get_running_loop().run_in_executor(None, sweep, api.folder, sorting, days, least)


def sweep(folder, keep, days, least):
    """Deletes the pictures of old batches, the oldest first. keep: the batch that is being sorted.

    Returns the bytes that are free on the disk afterwards.
    """
    pictures = os.path.join(folder, 'pictures')
    free = shutil.disk_usage(folder).free
    if not os.path.isdir(pictures):
        return free
    batches = []
    for name in os.listdir(pictures):
        try:
            batches.append((os.path.getmtime(os.path.join(pictures, name)), name))
        except OSError:                                    # deleted in this moment
            pass
    for changed, name in sorted(batches):
        if name != keep and (changed < time.time() - days * DAY or free < least):
            shutil.rmtree(os.path.join(pictures, name), ignore_errors=True)
            free = shutil.disk_usage(folder).free
    return free
