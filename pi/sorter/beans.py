"""Bean profiles: what one coffee or roast looks like, and how it should be sorted.

Air, valves, trays and cameras belong to the machine, not to a profile.
"""
import json
import os
import re
import time
import unicodedata

import numpy as np

from .core import write_json

PALE = np.array([0.82, 0.0, 0.57]) / np.hypot(0.82, 0.57)    # paler means brighter and more yellow. Photos are put in this order
OWN = ('target_rate', 'strict', 'stop_after')                # the settings that belong to a profile


def slug(name):
    """A short name for files and addresses: only small letters, digits and dashes."""
    plain = unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+', '-', plain).strip('-')[:40] or 'beans-' + str(int(time.time()))


def rgb(lab):
    """A colour for the screen, from the L, a, b that the cameras measure."""
    if not lab:
        return None
    import cv2
    pixel = np.array([[[lab[0] * 2.55, lab[1] + 128, lab[2] + 128]]]).clip(0, 255).astype(np.uint8)
    return cv2.cvtColor(pixel, cv2.COLOR_LAB2RGB)[0, 0].tolist()


class Profiles:
    """All bean profiles of this machine, kept in profiles.json.

    One profile: dict(id, name, settings, colour, how, updated). colour is None until the
    machine has seen these beans; how says where the colour comes from ('photos' or 'picked').
    """

    def __init__(self, path, cal):
        self.path = path
        self.data = dict(last=None, items={})
        try:
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get('items'), dict):       # anything else is no list of profiles
                data.setdefault('last', None)
                self.data = data
        except (OSError, ValueError):
            pass
        if not self.data['items'] and cal.get('colour'):     # from the time when the machine knew only one coffee
            self.data['items']['standard'] = dict(
                id='standard', name='Standard', settings={key: cal[key] for key in OWN},
                colour=dict(cal['colour']), how='picked', updated=time.time())
            self.data['last'] = 'standard'

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        write_json(self.path, self.data, indent=1)

    def all(self):
        return self.data['items'].values()

    def get(self, id):
        return self.data['items'].get(id)

    def last(self):
        """The chosen one, or the first that can be used."""
        chosen = self.get(self.data['last'])
        if chosen and chosen['colour']:
            return chosen
        return next((profile for profile in self.all() if profile['colour']), None)

    def choose(self, id):
        self.data['last'] = id
        self.save()

    def put(self, id, name=None, settings=None, colour=None, how=None, start=None):
        """Makes or changes a profile. start: the settings a new one begins with."""
        profile = self.get(id) or dict(id=id, name=name or id, settings=dict(start), colour=None, how=None)
        if name:
            profile['name'] = name
        if settings:
            profile['settings'].update(settings)
        if colour:
            profile['colour'], profile['how'] = colour, how
        profile['updated'] = time.time()
        self.data['items'][id] = profile
        self.save()
        return profile

    def new_id(self, name):
        base = slug(name)
        id, n = base, 2
        while self.get(id):
            id = f'{base}-{n}'
            n += 1
        return id

    def drop(self, id):
        if self.data['items'].pop(id, None) is None:
            return False
        if self.data['last'] == id:
            self.data['last'] = None
        self.save()
        return True

    def show(self):
        """For the page and the connected apps: all profiles by name, without the colour line itself."""
        by_name = sorted(self.all(), key=lambda profile: profile['name'].lower())
        return [dict(id=p['id'], name=p['name'], settings=p['settings'], ready=bool(p['colour']), how=p['how'],
                     updated=p['updated'], good=rgb((p['colour'] or {}).get('good'))) for p in by_name]


class Teach:
    """Photos of about 300 beans, from dark to pale. The owner shows where the pale ones begin.

    beans: one entry per bean, (paleness, colour of its paler side, colour of both sides, photo as JPEG or None).
    """

    def __init__(self, id, name):
        self.id, self.name = id, name
        self.beans = []
        self.sorted = False

    def add(self, track, pictures):
        """A bean that has passed. pictures: what the machine's snap() gave for it."""
        sides = {cam: track.colour(cam) for cam in 'AB' if track.cam.count(cam) >= 2}
        if not sides:
            return
        import cv2
        paler = max(sides, key=lambda cam: sides[cam] @ PALE)        # the paler side counts, just like in sorting
        photo = None
        for cam, picture, _ in pictures:
            if cam == paler:
                picture = picture() if callable(picture) else picture
                photo = cv2.imencode('.jpg', cv2.cvtColor(picture, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()
        self.beans.append((float(sides[paler] @ PALE), sides[paler], np.mean(list(sides.values()), 0), photo))

    def ready(self):
        """All beans are through: puts them in order and suggests where the pale ones begin."""
        self.beans.sort(key=lambda bean: bean[0])
        paleness = np.array([bean[0] for bean in self.beans])
        middle = np.median(paleness)
        self.spread = max(1.0, (middle - np.percentile(paleness, 16)))      # the dark half shows how much normal beans differ
        self.cut = int(np.searchsorted(paleness, middle + 3.0 * self.spread))
        self.sorted = True

    def show(self):
        if not self.sorted:
            return None
        return dict(id=self.id, name=self.name, cut=self.cut, beans=[rgb(bean[1].tolist()) for bean in self.beans],
                    pictures=[bean[3] is not None for bean in self.beans])

    def colour(self, cut):
        """cut: so many beans stay. The line goes halfway between the last one that stays and the first one that is blown out."""
        n = len(self.beans)
        paleness = [bean[0] for bean in self.beans]
        if not n * 0.5 <= cut <= n:
            raise ValueError('More than half of the beans would be blown out. Move the line further to the pale side.')
        if cut < n:
            limit = (paleness[cut - 1] + paleness[cut]) / 2
        else:
            limit = max(paleness[-1] + 1.5, np.median(paleness) + 3.0 * self.spread)
        good = np.array([bean[2] for bean in self.beans[:cut]])
        return dict(w=PALE.tolist(), limit=float(limit), good=np.median(good, 0).tolist(), pale=n - cut, beans=n)


class Guard:
    """Compares the first beans of a batch with the profile: a wrong profile would blow out good beans, or let the pale ones pass."""
    BEANS = 100

    def __init__(self, colour):
        self.colour = colour
        self.done = not colour.get('good')
        self.w = np.array(colour['w'])

    def look(self, first_colours):
        """None as long as all is well, otherwise ('darker' or 'lighter', the colour of these beans)."""
        if self.done or len(first_colours) < self.BEANS:
            return None
        self.done = True
        these = np.median(np.array(first_colours[:self.BEANS]), 0)
        good = np.array(self.colour['good'])
        difference = float(self.w @ (these - good))
        room = self.colour['limit'] - float(self.w @ good)
        if abs(difference) > min(7.0, max(3.5, 0.45 * room)):
            return ('lighter' if difference > 0 else 'darker', these)
        return None

    @staticmethod
    def nearest(colour, profiles, but):
        """Another profile that fits beans of this colour: its id, or None."""
        fitting = [(float(np.linalg.norm(colour - np.array(p['colour']['good']))), p['id']) for p in profiles
                   if p['id'] != but and p['colour'] and p['colour'].get('good')]
        best = min(fitting, default=None)
        return best[1] if best and best[0] < 4.5 else None
