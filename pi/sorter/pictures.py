"""Saves a small picture of every bean that was blown out.

Never in the way of the sorting: if it cannot keep up, it skips pictures.
"""
import json
import os
import queue
import threading

import cv2
import numpy as np

from .geometry import WIDTH

HALF = 32                              # a photo of a bean is 64 x 64 pixels


def cut(picture, x, y):
    """A photo of a bean. x, y: its place in full pixels. From a smaller picture it is blown up to the same 64 x 64."""
    height, width = picture.shape[:2]
    scale = WIDTH / width
    half = round(2 * HALF / scale)
    x = int(min(max(x / scale, half), width - half))
    y = int(min(max(y / scale, half), height - half))
    photo = np.array(picture[y - half:y + half, x - half:x + half])
    return photo if half == HALF else cv2.resize(photo, (2 * HALF, 2 * HALF), interpolation=cv2.INTER_CUBIC)


def find(recent, t, lab):
    """The picture taken at time t, and the bean with this colour in it: (picture, bean) or None.

    recent: the last pictures of one camera, each as (time, picture, beans in it).
    """
    for taken, picture, beans in list(recent):
        if taken == t:
            for bean in beans:
                if all(abs(u - v) < 1e-9 for u, v in zip(bean[2], lab)):
                    return picture, bean
    return None


class Pictures:
    """Writes the photos of one batch into its own folder, in a thread of its own.

    list.jsonl in that folder has one line per photo.
    """

    def __init__(self, folder, most=6000, waiting=300):
        self.folder = folder
        self.most = most
        self.saved = self.missing = self.beans = 0
        os.makedirs(folder, exist_ok=True)
        self._waiting = queue.Queue(waiting)
        self._thread = threading.Thread(target=self._work, daemon=True)
        self._thread.start()

    def put(self, photos, at, bean=None):
        """One bean. photos: a list of (camera, a picture in RGB or a function that makes it, [L, a, b]).
        bean: its number, if it has one already. Otherwise the beans are counted here."""
        self.beans += 1
        number = self.beans if bean is None else bean
        for cam, picture, lab in photos:
            try:
                if self.saved > self.most:
                    raise queue.Full
                self._waiting.put_nowait((number, cam, picture, lab, at))
            except queue.Full:
                self.missing += 1

    def _work(self):
        try:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 15)      # Linux: this thread only gets what is left over
        except Exception:
            pass
        with open(os.path.join(self.folder, 'list.jsonl'), 'a', encoding='utf-8') as listing:
            while True:
                item = self._waiting.get()
                if item is None:
                    return
                bean, cam, picture, lab, at = item
                try:
                    picture = picture() if callable(picture) else picture
                    name = f'{bean:05d}{cam}'
                    _, jpeg = cv2.imencode('.jpg', cv2.cvtColor(picture, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 88])
                    with open(os.path.join(self.folder, name + '.jpg'), 'wb') as f:
                        f.write(jpeg.tobytes())
                    line = dict(id=name, bean=bean, camera=cam, at=round(at, 2), colour=[round(float(v), 1) for v in lab])
                    listing.write(json.dumps(line) + '\n')
                    listing.flush()                    # the page may show the photos while the batch still runs
                    self.saved += 1
                except Exception:
                    self.missing += 1

    def close(self):
        """Writes what is still waiting, then ends the thread."""
        try:
            self._waiting.put(None, timeout=5)
        except queue.Full:
            pass
        self._thread.join(20)
