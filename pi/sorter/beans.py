"""Bean profiles: what one coffee or roast looks like, and how it should be sorted. Air, valves, trays and cameras belong to the machine, not to a profile."""
import json, os, re, time, unicodedata, numpy as np
PALE = np.array([.82, 0., .57]) / np.hypot(.82, .57)       # paler means brighter and more yellow. Photos are put in this order
OWN = ('target_rate', 'strict', 'stop_after')              # settings that belong to a profile
def slug(name): return re.sub(r'[^a-z0-9]+', '-', unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode().lower()).strip('-')[:40] or 'beans-' + str(int(time.time()))

class Profiles:
    def __init__(s, path, cal):
        s.path = path; s.d = dict(last=None, items={})
        try: s.d = json.load(open(path, encoding='utf-8'))
        except (OSError, ValueError): pass
        if not s.d['items'] and cal.get('colour'):          # from the time when the machine knew only one coffee
            c = dict(cal['colour']); s.d['items']['standard'] = dict(id='standard', name='Standard', settings={k: cal[k] for k in OWN}, colour=c, how='picked', updated=time.time()); s.d['last'] = 'standard'
    def save(s):
        os.makedirs(os.path.dirname(s.path), exist_ok=True)
        with open(s.path + '.new', 'w', encoding='utf-8') as f: json.dump(s.d, f, indent=1); f.flush(); os.fsync(f.fileno())
        os.replace(s.path + '.new', s.path)
    def get(s, id): return s.d['items'].get(id)
    def last(s):
        """the chosen one, or the first that can be used"""
        a = s.get(s.d['last'])
        return a if a and a['colour'] else next((p for p in s.d['items'].values() if p['colour']), None)
    def choose(s, id): s.d['last'] = id; s.save()
    def put(s, id, name=None, settings=None, colour=None, how=None, start=None):
        p = s.get(id) or dict(id=id, name=name or id, settings=dict(start), colour=None, how=None)
        if name: p['name'] = name
        if settings: p['settings'].update(settings)
        if colour: p['colour'], p['how'] = colour, how
        p['updated'] = time.time(); s.d['items'][id] = p; s.save(); return p
    def new_id(s, name):
        a = slug(name); i = a; n = 2
        while s.get(i): i = f'{a}-{n}'; n += 1
        return i
    def drop(s, id):
        if s.d['items'].pop(id, None) is None: return False
        if s.d['last'] == id: s.d['last'] = None
        s.save(); return True
    def show(s): return [dict(id=p['id'], name=p['name'], settings=p['settings'], ready=bool(p['colour']), how=p['how'], updated=p['updated'], good=rgb((p['colour'] or {}).get('good'))) for p in sorted(s.d['items'].values(), key=lambda p: p['name'].lower())]

def rgb(lab):
    if not lab: return None
    import cv2
    return cv2.cvtColor(np.array([[[lab[0] * 2.55, lab[1] + 128, lab[2] + 128]]]).clip(0, 255).astype(np.uint8), cv2.COLOR_LAB2RGB)[0, 0].tolist()

class Teach:
    """photos of about 300 beans, from dark to pale. The owner shows where the pale ones begin"""
    def __init__(s, id, name): s.id, s.name, s.beans, s.sorted = id, name, [], False
    def add(s, k, snap):
        L = {c: np.median([l for l, q in zip(k.lab, k.cam) if q == c], 0) for c in 'AB' if k.cam.count(c) >= 2}
        if not L: return
        import cv2
        cam = max(L, key=lambda c: L[c] @ PALE); pic = None      # the paler side counts, just like in sorting
        for c, a, _ in snap:
            if c == cam: a = a() if callable(a) else a; pic = cv2.imencode('.jpg', cv2.cvtColor(a, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()
        s.beans.append((float(L[cam] @ PALE), L[cam], np.mean(list(L.values()), 0), pic))
    def ready(s):
        s.beans.sort(key=lambda b: b[0]); v = np.array([b[0] for b in s.beans]); m = np.median(v); sd = max(1., (m - np.percentile(v, 16)))        # the dark half shows how much normal beans differ
        s.cut = int(np.searchsorted(v, m + 3. * sd)); s.sorted = True; s.sd = sd
    def show(s): return dict(id=s.id, name=s.name, cut=s.cut, beans=[rgb(b[1].tolist()) for b in s.beans], pictures=[b[3] is not None for b in s.beans]) if s.sorted else None
    def colour(s, cut):
        """cut: so many beans stay. The line goes halfway between the last one that stays and the first one that is blown out"""
        n = len(s.beans); v = [b[0] for b in s.beans]
        if not n * .5 <= cut <= n: raise ValueError('More than half of the beans would be blown out. Move the line further to the pale side.')
        lim = (v[cut - 1] + v[cut]) / 2 if cut < n else max(v[-1] + 1.5, np.median(v) + 3. * s.sd); good = np.array([b[2] for b in s.beans[:cut]])
        return dict(w=PALE.tolist(), limit=float(lim), good=np.median(good, 0).tolist(), pale=n - cut, beans=n)

class Guard:
    """compares the first beans of a batch with the profile: a wrong profile would blow out good beans, or let the pale ones pass"""
    N = 100
    def __init__(s, colour): s.c = colour; s.done = not colour.get('good'); s.w = np.array(colour['w'])
    def look(s, seen):
        """None as long as all is well, otherwise ('darker' or 'lighter', the colour of these beans)"""
        if s.done or len(seen) < s.N: return None
        s.done = True; m = np.median(np.array(seen[:s.N]), 0); d = float(s.w @ (m - np.array(s.c['good']))); room = s.c['limit'] - float(s.w @ np.array(s.c['good']))
        return ('lighter' if d > 0 else 'darker', m) if abs(d) > min(7., max(3.5, .45 * room)) else None
    @staticmethod
    def nearest(m, items, but):
        """another profile that fits these beans"""
        a = [(float(np.linalg.norm(m - np.array(p['colour']['good']))), p['id']) for p in items if p['id'] != but and p['colour'] and p['colour'].get('good')]; a = min(a, default=None); return a[1] if a and a[0] < 4.5 else None
