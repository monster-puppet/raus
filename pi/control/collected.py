"""The data that is collected for working on the machine: one folder for every batch. DATA.md describes what is in them."""
import json
import os
import re
import shutil
import time
import zipfile

from sorter.collect import free_mb

ROOM_TO_START = 1500                   # MB free on the disk when a batch starts. With less, the oldest batches go first
NAME = re.compile(r'[A-Za-z0-9_.-]{1,80}')


def read(path):
    try:
        with open(path, encoding='utf-8') as f:
            value = json.load(f)
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def count(value, most=10 ** 7):
    """A whole number from 0 up, as the owner typed it."""
    if type(value) is not int or not 0 <= value <= most:
        raise ValueError('not a count')
    return value


class Collected:
    def __init__(self, folder):
        self.folder = folder

    def path(self, batch):
        """The folder of one batch, or None if there cannot be one with this name."""
        if not isinstance(batch, str) or not NAME.fullmatch(batch) or batch.startswith('.'):
            return None
        return os.path.join(self.folder, batch)

    def batches(self):
        """The batches that have data, oldest first."""
        try:
            names = [name for name in os.listdir(self.folder) if os.path.isdir(os.path.join(self.folder, name))]
        except OSError:
            return []
        return sorted(names, key=lambda name: os.path.getmtime(os.path.join(self.folder, name)))

    def size(self, batch):
        """Bytes. A batch that ended properly has written it down, the others are measured."""
        summary = read(os.path.join(self.folder, batch, 'summary.json'))
        if summary and isinstance(summary.get('bytes'), int):
            return summary['bytes']
        total = 0
        for path, _, names in os.walk(os.path.join(self.folder, batch)):
            for name in names:
                try:
                    total += os.path.getsize(os.path.join(path, name))
                except OSError:
                    pass
        return total

    def make_room(self, busy=None):
        """Before a batch: deletes the oldest batches until there is room. False if there is still none."""
        os.makedirs(self.folder, exist_ok=True)
        for batch in self.batches():
            if free_mb(self.folder) >= ROOM_TO_START:
                break
            if batch != busy:
                shutil.rmtree(os.path.join(self.folder, batch), ignore_errors=True)
        return free_mb(self.folder) >= ROOM_TO_START

    # ---- for the page
    def show(self):
        """How much there is, for Settings."""
        batches = self.batches()
        try:
            free = round(free_mb(self.folder if os.path.isdir(self.folder) else os.path.dirname(self.folder)))
        except OSError:
            free = None
        return dict(batches=len(batches), mb=round(sum(self.size(batch) for batch in batches) / 1e6, 1), free_mb=free)

    def about(self, batch):
        """What History shows of one batch: dict(mb=, beans=, checked=), or None if it has no data."""
        folder = self.path(batch)
        if not folder or not os.path.isdir(folder):
            return None
        summary = read(os.path.join(folder, 'summary.json')) or {}
        checked = read(os.path.join(folder, 'checked.json'))
        return dict(mb=round(self.size(batch) / 1e6, 1), beans=summary.get('beans'),
                    checked=checked and dict(kept=checked['kept'], out=checked['out']))

    def check(self, batch, wish):
        """The owner has looked through some beans of both boxes by hand. Returns None, or why it was not kept.

        kept: [how many beans of the good box, how many of them were pale]
        out:  [how many beans of the box for pale beans, how many of them were good]
        """
        folder = self.path(batch)
        if not folder or not os.path.isdir(folder):
            return 'This batch has no data.'
        try:
            kept, out = wish['kept'], wish['out']
            if not all(isinstance(pair, list) and len(pair) == 2 and count(pair[0]) >= count(pair[1]) for pair in (kept, out)):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            return 'Give four numbers. No more wrong beans than beans.'
        with open(os.path.join(folder, 'checked.json'), 'w', encoding='utf-8') as f:
            json.dump(dict(kept=kept, out=out, at=round(time.time())), f)

    def delete(self, busy=None):
        """Everything, but for the batch that is running."""
        for batch in self.batches():
            if batch != busy:
                shutil.rmtree(os.path.join(self.folder, batch), ignore_errors=True)

    def pack(self, batch, stream):
        """Writes one batch as a zip file into a stream. Nothing is pressed: photos are small already."""
        folder = self.path(batch)
        with zipfile.ZipFile(stream, 'w', zipfile.ZIP_STORED) as packed:
            for path, _, names in sorted(os.walk(folder)):
                for name in sorted(names):
                    whole = os.path.join(path, name)
                    packed.write(whole, batch + '/' + os.path.relpath(whole, folder).replace(os.sep, '/'))
