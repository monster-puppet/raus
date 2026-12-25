#!/usr/bin/env python3
"""The sorting program with its control page. It only listens inside the Pi itself: the touchscreen uses it directly,
phones and other services come in through api.py, which checks who they are.
python3 web.py            on the Pi, together with api.py
python3 web.py virtual    a pretend machine, to try everything on any PC: http://localhost:8642
Normally launch.py, one folder up, starts both."""
import sys, os, shutil, json, time, threading, copy, csv, secrets, math, subprocess, urllib.request, urllib.error
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from sorter import calibrate as C
from sorter.core import load, save, Sorter
from sorter.beans import Profiles, Teach, Guard, OWN
import system
HERE = os.path.dirname(os.path.abspath(__file__)); PORT, HTTPS, ADMIN = [int(x) for x in os.environ.get('RAUS_PORTS', '8642,8643,8644').split(',')]
def folder(virtual): return os.environ.get('RAUS_DATA') or os.path.join(os.path.expanduser('~'), '.raus_pretend' if virtual else '.raus')     # results, pictures, keys: outside the program folder
def version():
    try: return open(os.path.join(HERE, '..', 'VERSION'), encoding='utf-8').read().strip()
    except OSError: return '0.0.0'
VERSION = version()
COUNT = 5                                                # seconds of warning on the touchscreen when somebody starts from elsewhere
GRAM = .13                                               # one roasted bean
LIMITS = dict(target_rate=(10, 45), strict=(-6, 6), stop_after=(5, 60), pressure=(1.0, 2.2))
class Stopped(Exception): pass
WHY = dict(busy='The machine is busy.', not_calibrated='Calibrate the machine first.', unknown_profile='This bean profile does not exist.', profile_not_ready='The machine has not seen these beans yet. Teach them first.', no_name='Give these beans a name.', compressor_resting='The compressor is too hot. It rests for up to 15 minutes.', used='This batch was already started.')

class Eye:
    """the cameras for whoever looks at the Cameras page: on with the first picture that is asked for, off when nobody looks any more.
    It is no job: sorting, updates and standby never wait for it"""
    def __init__(s, c): s.c = c; s.m = None; s.th = None; s.seen = 0.; s.bad = 0.; s.error = None; s.quit = False
    def want(s):
        s.seen = time.time()
        with s.c.lock:                                    # never while a job runs or begins
            if s.c.busy() or s.c.leaving or s.th and s.th.is_alive() or time.time() - s.bad < 4: return
            s.quit = False; s.th = threading.Thread(target=s._run, daemon=True); s.th.start()
    def _run(s):
        try:
            m = s.m = s.c._make(copy.deepcopy(s.c.cal)); s.error = None
            while not s.quit and time.time() - s.seen < 5:
                for _ in m.frames(.2): pass
        except Exception as e:
            if not s.quit: s.error = str(e) or type(e).__name__; s.bad = time.time()
        finally:
            m, s.m = s.m, None
            try:
                if m: m.stop()
            except Exception as e: s.error = str(e); s.bad = time.time()
    def close(s):
        s.quit = True
        if s.th: s.th.join(10)

class Control:
    """one job at a time, in its own thread. The page only sends wishes and reads the state."""
    def __init__(s, virtual=False):
        s.virtual = virtual; tag = '_virtual' if virtual else ''; s.dir = folder(virtual); s.file = s._mine('calibration.json', f'calibration{tag}.json'); s.log = s._mine('batches.csv', f'batches{tag}.csv'); s.lesson = None; s.net = system.Net(virtual); s.leaving = None; s.screen = system.Screen(virtual); s.prefs = dict(standby=10); s.roast = 'medium'; s.rest = 0.; s.used = set()
        s.cal = load(s.file); s.beans = Profiles(os.path.join(s.dir, 'profiles.json'), s.cal); s.lock = threading.Lock(); s.m = None; s.th = None; s.eye = Eye(s); s.job = None; s.halt = False; s.go = threading.Event(); s.tray = [50., .3, 50., .6]; s.clear()
        s.state = 'idle'; s.step = 0 if not s.ready() else None      # a new machine begins with the guided setup
        try: s.prefs.update({k: v for k, v in json.load(open(os.path.join(s.dir, 'prefs.json'))).items() if k in s.prefs})
        except (OSError, ValueError, AttributeError): pass
        try: s.step = json.load(open(os.path.join(s.dir, 'setup.json')))['step']
        except (OSError, ValueError, KeyError): pass
    def prefer(s, d):
        """small things about the machine that have nothing to do with sorting"""
        if 'standby' in d: s.prefs['standby'] = int(min(240, max(0, float(d['standby']))))
        with open(os.path.join(s.dir, 'prefs.json'), 'w') as f: json.dump(s.prefs, f)
    def setup(s, d):
        """the guided setup: which screen it is on. Kept on the disk, so it goes on there after a power cut"""
        n = d.get('step'); s.step = min(7, max(0, int(n))) if n is not None else None
        with open(os.path.join(s.dir, 'setup.json'), 'w') as f: json.dump(dict(step=s.step), f)
    def power(s, again):
        """switch the whole machine off, or start it again. First everything that moves stops, and the disk is written"""
        if s.leaving: return
        s.stop(); s.leaving = 'restart' if again else 'off'
        def go():
            s.eye.close()
            if s.th: s.th.join(8)
            if hasattr(os, 'sync'): os.sync()
            time.sleep(1.5)
            try: s.net.do.off(again)
            except Exception as e: s.error = str(e) if isinstance(e, system.Trouble) else 'The Pi could not be switched off.'; s.state = 'error'; s.leaving = None; return
            if s.virtual: time.sleep(3); s.leaving = None
        threading.Thread(target=go, daemon=True).start()
    def _mine(s, name, old):
        """calibration and results stay with the machine when the software changes. The first time they are taken over from the program folder"""
        p, o = os.path.join(s.dir, name), os.path.join(HERE, old); os.makedirs(s.dir, exist_ok=True)
        if not os.path.exists(p) and os.path.exists(o): shutil.copy(o, p)
        return p
    def clear(s): s.lines = []; s.question = None; s.error = None; s.sorter = None; s.t0 = time.time(); s.t1 = None; s.result = None; s.batch = ''; s.bid = None; s.by = None; s.use = None; s.prof = None; s.wrong = None; s.force = False; s.pics = None; s.count = None
    def ready(s): return bool(s.cal.get('machine') or s.cal['colour'])      # the machine itself is calibrated
    # ---- what the page can ask for
    def start(s, job, **k):
        with s.lock:
            if s.th and s.th.is_alive() or s.leaving: return 'busy'
            s.screen.on()
            if job in ('sort', 'teach', 'colour') and not s.ready(): return 'not_calibrated'
            p = None; pid = k.get('profile')
            if job == 'sort':
                p = s.beans.get(pid) if pid else s.beans.last()
                if not p: return 'unknown_profile' if pid else 'profile_not_ready'
                if not p['colour']: return 'profile_not_ready'
            if job in ('teach', 'colour'):
                name = str(k.get('name') or '').strip()[:60]; p = s.beans.get(pid) if pid else None
                if pid and not p: return 'unknown_profile'
                if not p and not name: return 'no_name'
                p = p or dict(id=None, name=name)
            if job == 'sort' and time.time() < s.rest: return 'compressor_resting'
            bid = k.get('id') or 'b_' + time.strftime('%Y%m%d_%H%M%S_') + secrets.token_hex(2)
            if bid in s.used: return 'used'
            s.clear(); s.halt = False; s.job = job; s.state = 'starting'; s.batch = str(k.get('batch') or '')[:60]; s.bid = bid; s.by = k.get('by'); s.use = copy.deepcopy(s.cal); s.prof = p and dict(id=p['id'], name=p['name']); s.force = k.get('force') is True; s.lesson = None
            if job == 'sort': s.use.update(p['settings']); s.use['colour'] = p['colour']; s.beans.choose(p['id'])
            for q, v in (k.get('use') or {}).items():
                if q in OWN: s.use[q] = s.clamp(q, v)      # only for this batch
            if job == 'sort': s.used.add(bid)
            s.th = threading.Thread(target=s._run, args=(dict(sort=s._sort, calibrate=s._calibrate, colour=s._colour, teach=s._teach, trays=s._trays, check=s._check)[job],), daemon=True); s.th.start()
    def stop(s):
        s.halt = True; s.go.set(); m = s.m
        if s.th and s.th.is_alive(): s.state = 'stopping'
        if m: m.halt()                                   # magnets, valves and compressor off now, not when the job gets round to it
    def answer(s, q):                                     # only the question that is on the screen: a double tap must not skip a step
        if q and q == s.question: s.question = None; s.go.set()
    def clamp(s, k, v):
        v = float(v)
        if not math.isfinite(v): raise ValueError('not a number')
        return min(LIMITS[k][1], max(LIMITS[k][0], v))
    def settings(s, d):
        """the air pressure is the only setting of the machine itself. Everything else belongs to the beans"""
        if s.job == 'calibrate' and s.busy(): return 'Wait until the calibration is finished.'
        if 'pressure' in d: s.cal['pressure'] = s.clamp('pressure', d['pressure']); save(dict(s.cal), s.file)
        if 'pressure' in d and s.job == 'sort' and s.state == 'running' and hasattr(s.m, 'pico'): s.m.pico.tell(f"P {s.cal['pressure']}")
    def profile(s, d):
        """name and settings of a bean profile. The colour only comes from real beans"""
        id = d.get('id') or ''; v = {k: s.clamp(k, x) for k, x in (d.get('settings') or {}).items() if k in OWN}; name = str(d.get('name') or '').strip()[:60]
        if d.get('remove'): return None if s.beans.drop(id) else WHY['unknown_profile']
        if not s.beans.get(id) and not name: return WHY['no_name']
        s.beans.put(id or s.beans.new_id(name), name or None, v, start={k: s.cal[k] for k in OWN})
        if s.job == 'sort' and s.busy() and s.prof and s.prof['id'] == id: s.use.update(v)      # moved by hand while it sorts: works at once
    def taught(s, d):
        """the owner has put the line between good and pale"""
        t = s.lesson
        if not t or not t.sorted: return 'These photos are gone. Teach the beans again.'
        if d.get('discard'): s.lesson = None; return
        try: c = t.colour(int(d['cut']))
        except ValueError as e: return str(e)
        p = s.beans.put(t.id or s.beans.new_id(t.name), t.name, colour=c, how='photos', start={k: s.cal[k] for k in OWN}); s.beans.choose(p['id']); s.lesson = None; s.result = f"“{p['name']}” is saved."
    def set_trays(s, v):
        h1, p1, h2, p2 = [float(x) for x in v]; c = lambda x, a, b: min(b, max(a, x)); s.tray = [c(h1, 20, 90), c(p1, 0, 1), c(h2, 20, 90), c(p2, 0, 1)]
    def busy(s): return bool(s.th and s.th.is_alive())
    # ---- the jobs
    def _run(s, f):
        end = 'idle'
        try: s._warn(); s.eye.close(); f(); end = 'done' if s.result else 'idle'
        except C.Problem as e: s.error = str(e)
        except Exception as e:
            if not s.halt and type(e).__name__ != 'Stopped': s.error = str(e) or type(e).__name__
        finally:
            s.t1 = time.time(); s.question = None
            try:
                if s.m: s.m.stop()
            except Exception as e: s.error = s.error or f'Could not switch off cleanly: {e}. Pull the plug.'
            p = getattr(getattr(s.m, 'pico', None), 'status', [0] * 4)[2]
            if p >= 25 * 60: s.rest = time.time() + 15 * 60                  # the Pico switches the compressor off by itself; do not start the next batch without air
            s.m = None
            if s.lesson and not s.lesson.sorted: s.lesson = None
            if s.pics: s.pics.close()
            if s.sorter: s._note()
            if s.job == 'sort': s._keep()
            s.state = 'error' if s.error else end
    def _warn(s):                                         # started from elsewhere: nothing moves until the touchscreen has counted down
        if not s.by or s.job != 'sort': return
        s.count = time.time() + COUNT; s.state = 'countdown'
        while time.time() < s.count:
            if s.halt: raise Stopped()
            time.sleep(.02)
        s.count = None; s.state = 'starting'
    def _make(s, cal):
        if s.virtual: from sorter.pretend import Pretend; Pretend.roast = s.roast; return Pretend(cal)
        from sorter.machine import Machine; return Machine(cal)
    def _open(s, cal, cams=True):
        if s.virtual or cams: s.m = s._make(cal)
        else: from sorter.machine import Pico; s.m = OnlyPico(Pico())
        if s.halt: raise Stopped()
        s.state = 'running'; return s.m
    def _say(s, m): s.lines.append(m)
    def _ask(s, m):
        if s.virtual: s.m.asked(m)
        s.go.clear(); s.question = m; s.go.wait(); s.question = None
        if s.halt: raise Stopped()
    def _sort(s):
        m = s._open(s.use); s._say('Filling with air'); m.pump_to(s.use['pressure'], 20); s._say('Sorting'); s.sorter = q = Sorter(m, s.use); s._film(m, q); s.t0 = time.time(); done = [False]
        g = Guard(s.use['colour']); g.done = g.done or s.force
        def tick(now):
            q.flow(now); done[0] = done[0] or q.finished(now); x = g.look(q.seen)
            if x: a = Guard.nearest(x[1], s.beans.d['items'].values(), s.prof['id']); b = s.beans.get(a); s.wrong = dict(looks=x[0], suggest=a); raise C.Problem(f"These beans look {x[0]} than “{s.prof['name']}”." + (f" They look like “{b['name']}”." if b else ''))
        while not done[0]: C.run(m, q, .5, tick)
        s.result = 'No more beans. The machine switched itself off.'
    def _film(s, m, q):
        try: from sorter.pictures import Pictures; s.pics = p = Pictures(os.path.join(s.dir, 'pictures', s.bid))
        except Exception: return                          # disk full or not allowed: sorting is more important
        def snap(k):
            try: p.put(m.snap(k), m.now() - q.t_start)
            except Exception: p.missing += 1
        q.on_reject = snap
    def _calibrate(s):
        cal = copy.deepcopy(s.cal); m = s._open(cal)      # works on a copy: a stopped calibration changes nothing
        if hasattr(m, 'white'):
            q = 'Push the strip of white paper up through the right chute, until it covers the picture of camera B'; s._ask(q)
            while max(m.white()) < 40: s._ask('Camera B does not see the paper yet. ' + q)      # an empty picture is almost black
            s._ask('Take the paper out')
        C.everything(m, cal, s._say, s._ask, False); s.cal = cal; save(cal, s.file); s.result = 'Calibration finished and saved.'
    def _colour(s):                                       # with beans that were picked by hand
        cal = copy.deepcopy(s.cal); m = s._open(cal); s._ask('Empty the hopper and let the trays run empty'); C.colour(m, cal, s._say, s._ask); s._saved(cal['colour'], 'picked')
    def _saved(s, colour, how):
        p = s.beans.put(s.prof['id'] or s.beans.new_id(s.prof['name']), s.prof['name'], colour=colour, how=how, start={k: s.cal[k] for k in OWN}); s.beans.choose(p['id']); s.result = f"“{p['name']}” is saved."
    def _teach(s):
        """about 300 beans walk past the cameras. Nothing is blown out; the photos are sorted from dark to pale"""
        cal = copy.deepcopy(s.cal); cal['target_rate'] = min(20., cal['target_rate']); m = s._open(cal); s._ask('Empty the hopper, then pour in about 300 beans of this roast, two small handfuls'); s._say('Taking photos'); t = Teach(s.prof['id'], s.prof['name']); s.lesson = t; q = Sorter(m, cal, 'watch'); q.cal['stop_after'] = 6.; done = [False]
        def seen(k):
            q.times.append(m.now())
            if k.cam.count('A') + k.cam.count('B') >= 3: t.add(k, m.snap(k))
        def tick(now): q.flow(now); done[0] = done[0] or q.finished(now) or len(t.beans) >= 600
        q.on_done = seen
        while not done[0]: C.run(m, q, .5, tick)
        if len(t.beans) < 100: n = len(t.beans); s.lesson = None; raise C.Problem(f'Only {n} beans came past. Pour in more, at least 100.')
        t.ready(); s.result = 'Now show the machine where the pale beans begin.'
    def _trays(s):
        m = s._open(s.cal, False); last = None; k = 0
        while not s.halt:
            if s.tray != last: last = list(s.tray); m.trays(*last)
            e = getattr(getattr(m, 'pico', None), 'error', None)
            if e: raise RuntimeError(e)
            time.sleep(.1)
    def _check(s):
        """first look at a new machine: are both boards, both cameras and the light there? Then it leaves the cameras on"""
        m = s._open(s.cal); s._say('Boards: both answer'); end = time.time() + 1.5
        while time.time() < end:
            for _ in m.frames(.3): pass
        dark = []
        for c in 'AB':
            x = getattr(m, 'last', {}).get(c)
            if x is None: raise RuntimeError(f'Camera {c} sends no picture. Check both ends of its cable.')
            a = x[0] if isinstance(x, tuple) else m.draw(x)[0]
            if (a.max(2) > 150).mean() < .004: dark.append(c)
        s._say('Cameras: both send pictures'); s._say('Light: ' + ('on' if not dark else 'camera ' + ' and '.join(dark) + ' sees almost no light. Check the LED strip and its plug')); s._look(m)
    def _look(s, m):
        end = time.time() + 300
        while time.time() < end and not s.halt:
            for _ in m.frames(.5): pass
    def _note(s):
        q = s.sorter.stat; n = q['good'] + q['rejected']
        if not n: return
        new = not os.path.exists(s.log)
        with open(s.log, 'a', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            if new: w.writerow(['start', 'name', 'beans', 'grams', 'quakers', 'seconds', 'finished'])
            name = s.batch if s.batch[:1] not in ('=', '+', '-', '@') else "'" + s.batch
            w.writerow([time.strftime('%Y-%m-%d %H:%M', time.localtime(s.t0)), name, n, round(n * GRAM), q['rejected'], round(s.t1 - s.t0), 'yes' if s.result else 'stopped'])
    def _keep(s):
        """one line per batch, safe against a power cut. api.py reads it and passes it on"""
        q = s.sorter.stat if s.sorter else dict(good=0, rejected=0); f = os.path.join(s.dir, 'results.jsonl')
        r = dict(batch=s.bid, name=s.batch, by=s.by, outcome='cancelled' if s.count else 'failed' if s.error else 'finished' if s.result else 'stopped', error=s.error, reason='wrong_profile' if s.wrong else None, profile=s.prof['id'], started=round(s.t0, 3), ended=round(s.t1, 3), seconds=round(s.t1 - s.t0),
                 beans=q['good'] + q['rejected'], removed=q['rejected'], settings={k: s.use[k] for k in LIMITS}, pictures=s.pics.saved if s.pics else 0, pictures_missing=s.pics.missing if s.pics else 0)
        try:
            os.makedirs(s.dir, exist_ok=True); r['n'] = (s.results() or [dict(n=0)])[-1]['n'] + 1
            with open(f, 'ab') as g: g.write(b'\n' + json.dumps(r).encode() + b'\n'); g.flush(); os.fsync(g.fileno())
        except OSError as e: s.error = s.error or f'Could not save the result: {e}'
    def results(s, after=0):
        out = []
        try:
            for l in open(os.path.join(s.dir, 'results.jsonl'), encoding='utf-8', errors='replace'):
                try: r = json.loads(l)
                except ValueError: continue               # an empty line, or one cut short by a power cut
                if r.get('n', 0) > after: out.append(r)
        except OSError: pass
        return out
    def removed(s):
        """up to 24 photos of what the last batch blew out, spread over the whole batch"""
        L = []
        try:
            for l in open(os.path.join(s.dir, 'pictures', s.bid or '-', 'list.jsonl'), encoding='utf-8'):
                try: L.append(json.loads(l))
                except ValueError: pass
        except OSError: pass
        one = list({x['bean']: x['id'] for x in L}.values()); n = len(one); return [one[i * n // 24] for i in range(24)] if n > 24 else one
    # ---- what the page shows
    def show(s):
        o = dict(version=VERSION, setup=s.step, leaving=s.leaving, dark=s.screen.dark, prefs=s.prefs, state=s.state, job=s.job, virtual=s.virtual, ready=s.ready(), profiles=s.beans.show(), profile=(s.beans.last() or {}).get('id'), using=s.prof, wrong=s.wrong, lesson=bool(s.lesson and s.lesson.sorted), photos=len(s.lesson.beans) if s.lesson else 0, roast=s.roast if s.virtual else None, retime=bool(s.cal.get('machine') and s.cal['machine'] is not True and abs(s.cal['machine'] - s.cal['pressure']) > .05), lines=s.lines[-30:], question=s.question, error=s.error, result=s.result, batch=s.batch, batch_id=s.bid, by=s.by, countdown=max(1, math.ceil(s.count - time.time())) if s.count and s.busy() else None, resting=time.time() < s.rest, tray=s.tray, set={'pressure': s.cal['pressure']}, limits=LIMITS, cams=bool(getattr(s.m or s.eye.m, 'last', None)), eye=s.eye.error)
        q, m = s.sorter, s.m
        if q:
            n = q.stat['good'] + q.stat['rejected']; t = [x for x in list(q.times)]; now = m.now() if m else 0
            o['batch_now'] = dict(beans=n, grams=round(n * GRAM), quakers=q.stat['rejected'], rate=round(sum(x > now - 2 for x in t) / 2) if m else 0, seconds=round((s.t1 or time.time()) - s.t0), late=q.stat['too_late'], miss=q.stat['miss'], hit=q.stat['hit'])
        p = getattr(m, 'pico', None)
        if p: o['bar'], o['hot'] = round(p.status[0], 1), p.status[2] > 20 * 60
        return o
    def history(s):
        out = []
        for r in s.results()[::-1]:
            if r['outcome'] == 'cancelled' or not r['beans']: continue
            p = s.beans.get(r.get('profile')); out.append(dict(start=time.strftime('%Y-%m-%d %H:%M', time.localtime(r['started'])), name=r['name'], beans=r['beans'], quakers=r['removed'], seconds=r['seconds'], finished='yes' if r['outcome'] == 'finished' else r['outcome'], profile=p and p['name']))
            if len(out) == 100: break
        return out
    def picture(s, cam):
        import cv2
        m = s.m or s.eye.m; x = getattr(m, 'last', {}).get(cam)
        if x is None: return None
        a, d = x if isinstance(x, tuple) else m.draw(x); a = cv2.cvtColor(a, cv2.COLOR_RGB2BGR)
        for q in d: cv2.circle(a, (int(q[0] / 2), int(q[1] / 2)), int(max(8, (q[3] / 3.14) ** .5 + 5)), (120, 220, 120), 1, cv2.LINE_AA)
        return cv2.imencode('.jpg', a, [cv2.IMWRITE_JPEG_QUALITY, 75])[1].tobytes()

class OnlyPico:                                          # tray test: no cameras needed
    def __init__(s, p): s.pico = p
    def trays(s, h1, p1, h2, p2): s.pico.tell(f'V {h1:.1f} {p1:.3f} {h2:.1f} {p2:.3f}')
    def halt(s): s.pico.halt()
    def stop(s):
        try: s.pico.halt()
        finally: s.pico.close()

def home(host):                                          # only this machine itself, and no website that pretends to be it
    h = (host or '').rsplit(':', 1)[0].lower(); return h in ('localhost', '127.0.0.1') or Page.c.virtual and h.endswith('.ts.net')     # the pretend machine may also be shown over Tailscale
def passon(method, path, body=None):                     # the Connections part of the page belongs to api.py
    r = urllib.request.Request(f'http://127.0.0.1:{ADMIN}{path}', data=body, method=method, headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(r, timeout=20) as a: return a.read(), a.status
    except urllib.error.HTTPError as e: return e.read(), e.code
    except OSError: return json.dumps(dict(error='The connection program is not running.', off=True)).encode(), 503

class Page(BaseHTTPRequestHandler):
    c = None; protocol_version = 'HTTP/1.1'
    def log_message(s, *a): pass
    def out(s, b, kind='application/json', code=200):
        b = b if isinstance(b, bytes) else json.dumps(b).encode(); s.send_response(code); s.send_header('Content-Type', kind); s.send_header('Content-Length', str(len(b))); s.send_header('Cache-Control', 'no-store'); s.end_headers(); s.wfile.write(b)
    def do_GET(s):
        if not home(s.headers.get('Host')): return s.out(dict(error='not here'), code=403)
        p = s.path.split('?')[0]
        if p == '/': return s.out(open(os.path.join(HERE, 'page.html'), 'rb').read(), 'text/html; charset=utf-8')
        if p == '/state': return s.out(s.c.show())
        if p == '/history': return s.out(s.c.history())
        if p == '/results': return s.out(s.c.results(int(s.path.partition('after=')[2] or 0)))
        if p.startswith('/link/'): b, code = passon('GET', p); return s.out(b, code=code)
        if p.startswith('/films/'): return s.film(p[7:])
        if p == '/net': return s.out(s.c.net.show())
        if p in ('/net/wifi.png', '/net/page.png'):
            o = s.c.net.spot; return s.out(system.qr(system.wifi_code(o['ssid'], o['password']) if 'wifi' in p else o['url']), 'image/png') if o else s.out(dict(error='no code'), code=404)
        if p == '/removed': return s.out(s.c.removed())
        if p.startswith('/removed/'):
            n = p[9:]; f = os.path.join(s.c.dir, 'pictures', s.c.bid or '-', n + '.jpg'); return s.out(open(f, 'rb').read(), 'image/jpeg') if n.isalnum() and os.path.exists(f) else s.out(dict(error='no photo'), code=404)
        t = s.c.lesson
        if p == '/teach': return s.out(t.show()) if t and t.sorted else s.out(dict(error='no photos'), code=404)
        if p.startswith('/teach/'):
            n = p[7:]; b = t and t.sorted and n.isdigit() and int(n) < len(t.beans) and t.beans[int(n)][3]; return s.out(b, 'image/jpeg') if b else s.out(dict(error='no photo'), code=404)
        if p in ('/inter.woff2', '/hero.jpg'): return s.out(open(os.path.join(HERE, p[1:]), 'rb').read(), 'image/jpeg' if p[-1] == 'g' else 'font/woff2')
        if p in ('/cam/A', '/cam/B'):
            s.c.eye.want(); j = s.c.picture(p[-1]); return s.out(j, 'image/jpeg') if j else s.out(b'', code=204)
        s.out(dict(error='unknown'), code=404)
    def film(s, n):
        """the short films of the guided setup. Phones ask for them in pieces"""
        f = os.path.join(HERE, 'films', n)
        if not n.replace('_', '').replace('.mp4', '').isalnum() or not os.path.exists(f): return s.out(dict(error='unknown'), code=404)
        with open(f, 'rb') as g: b = g.read()
        a, z = 0, len(b) - 1; r = s.headers.get('Range', '')
        try:
            if r.startswith('bytes=') and ',' not in r: x, y = r[6:].split('-'); a, z = (int(x), min(z, int(y)) if y else z) if x else (max(0, len(b) - int(y)), z)
        except ValueError: r = ''
        if a > z: return s.out(dict(error='range'), code=416)
        s.send_response(206 if r else 200); s.send_header('Content-Type', 'video/mp4'); s.send_header('Accept-Ranges', 'bytes'); s.send_header('Content-Length', str(z - a + 1)); s.send_header('Cache-Control', 'max-age=86400')
        if r: s.send_header('Content-Range', f'bytes {a}-{z}/{len(b)}')
        s.end_headers(); s.wfile.write(b[a:z + 1])
    def do_POST(s):
        n = int(s.headers.get('Content-Length') or 0); org = s.headers.get('Origin')
        if n > 4000: s.close_connection = True; return s.out(dict(error='too long'), code=413)
        body = s.rfile.read(n)
        if not home(s.headers.get('Host')) or (org and org.split('//')[-1] != s.headers.get('Host')) or s.headers.get('Content-Type') != 'application/json': return s.out(dict(error='not allowed'), code=403)
        try:
            d = json.loads(body or b'{}'); p = s.path; e = None
            if p.startswith('/link/'): b, code = passon('POST', p, body); return s.out(b, code=code)
            if p == '/start' and d.get('job') in ('sort', 'calibrate', 'colour', 'teach', 'trays', 'check'):
                e = s.c.start(d['job'], batch=d.get('batch'), id=d.get('id'), by=d.get('by'), use=d.get('use'), profile=d.get('profile'), name=d.get('name'), force=d.get('force')); return s.out(dict(error=WHY.get(e), code=e, batch=None if e else s.c.bid))
            elif p == '/stop': s.c.stop()
            elif p == '/answer': s.c.answer(d.get('question'))
            elif p == '/settings': e = s.c.settings(d)
            elif p == '/trays': s.c.set_trays(d['v'])
            elif p == '/profile': e = s.c.profile(d)
            elif p == '/setup': s.c.setup(d)
            elif p == '/power': s.c.screen.on(); s.c.power(d.get('again') is True)
            elif p == '/prefs': s.c.prefer(d)
            elif p == '/screen':
                if d.get('on') is True: s.c.screen.on()
                elif not s.c.busy() and not s.c.question: s.c.screen.off()
            elif p == '/net':
                if s.c.busy() and d.get('do') != 'clear': e = 'Wait until the machine has finished.'
                else:
                    try: s.c.net.ask(d)
                    except system.Trouble as x: e = str(x)
            elif p == '/taught': e = s.c.taught(d)
            elif p == '/choose':
                if s.c.beans.get(d.get('id')): s.c.beans.choose(d['id'])
                else: e = WHY['unknown_profile']
            elif p == '/pretend' and s.c.virtual and d.get('roast') in ('light', 'medium', 'dark'): s.c.roast = d['roast']
            else: return s.out(dict(error='unknown'), code=404)
            s.out(dict(error=e))
        except Exception as x: s.out(dict(error=str(x)), code=400)

if __name__ == '__main__':
    a = sys.argv[1] if len(sys.argv) > 1 else ''
    if a == 'install': sys.exit('Use launch.py install, one folder up.')
    sys.setswitchinterval(.001)                          # the page must never make a puff late
    Page.c = Control(a == 'virtual'); ThreadingHTTPServer.allow_reuse_address = os.name != 'nt'; srv = ThreadingHTTPServer(('127.0.0.1', PORT), Page); srv.daemon_threads = True
    print(f'Open http://localhost:{PORT}' + (' (pretend machine)' if a == 'virtual' else ' on this screen'))
    api = subprocess.Popen([sys.executable, os.path.join(HERE, 'api.py'), 'virtual']) if a == 'virtual' and '--alone' not in sys.argv else None
    try: srv.serve_forever()
    except KeyboardInterrupt: pass
    finally:
        if api: api.terminate()
        Page.c.stop(); Page.c.eye.close()
        if Page.c.th: Page.c.th.join(6)
