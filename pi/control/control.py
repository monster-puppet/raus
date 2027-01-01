"""One job at a time, in its own thread. The page only sends wishes and reads the state."""
import copy
import json
import math
import os
import secrets
import shutil
import threading
import time

import system
from sorter import calibrate
from sorter.beans import OWN, Profiles
from sorter.core import Stopped, load, save, write_json
from sorter.vision import FRAME_RATES, SIZES
from where import HERE, data_folder, version

from . import jobs
from .collected import Collected
from .eye import Eye
from .records import GRAM, Records

VERSION = version()
COUNTDOWN = 5                          # seconds of warning on the touchscreen when somebody starts a batch from elsewhere
REST_AFTER = 25 * 60                   # seconds of pumping after which the Pico switches the compressor off by itself
REST = 15 * 60                         # and so long no batch is started then: there would be no air
HOT_AFTER = 20 * 60                    # seconds of pumping after which the page warns
LAST_STEP = 7                          # the guided setup has the screens 0 to 7

# What the owner may set, and how far.
LOGOS = ('raus', 'ladn')                 # the first one is there from the start
LIMITS = dict(target_rate=(10, 45), strict=(-6, 6), stop_after=(5, 60), pressure=(1.0, 1.9))

# Why a job was not started: the code for programs, the text for people.
WHY = dict(
    busy='The machine is busy.',
    not_calibrated='Calibrate the machine first.',
    unknown_profile='This bean profile does not exist.',
    profile_not_ready='The machine has not seen these beans yet. Teach them first.',
    no_name='Give these beans a name.',
    compressor_resting='The compressor is too hot. It rests for up to 15 minutes.',
    used='This batch was already started.',
)


class OnlyPico:
    """For the tray test and the test of single parts: a machine without cameras."""

    def __init__(self, pico):
        self.pico = pico

    def trays(self, hz1, power1, hz2, power2):
        self.pico.tell(f'V {hz1:.1f} {power1:.3f} {hz2:.1f} {power2:.3f}')

    def fire(self, valve, on, length):
        self.pico.tell(f'F {valve} {self.pico.us(on)} {int(length * 1e6)}')

    def now(self):
        return time.clock_gettime(time.CLOCK_BOOTTIME)     # the clock that the Pico is compared with

    def halt(self):
        self.pico.halt()

    def stop(self):
        try:
            self.pico.halt()
        finally:
            self.pico.close()


class Control:
    def __init__(self, virtual=False):
        self.virtual = virtual
        self.folder = data_folder(virtual)
        suffix = '_virtual' if virtual else ''
        self.calibration_file = self._take_over('calibration.json', f'calibration{suffix}.json')
        self.records = Records(self.folder, self._take_over('batches.csv', f'batches{suffix}.csv'))
        self.cal = load(self.calibration_file)
        self.cal['pressure'] = self.clamp('pressure', self.cal['pressure'])     # an older version allowed more
        self.profiles = Profiles(os.path.join(self.folder, 'profiles.json'), self.cal)
        self.net = system.Net(virtual)
        self.screen = system.Screen(virtual, os.path.join(self.folder, 'dark'))
        self.touched = time.monotonic()        # when somebody last used a page of the machine
        self.sending = 0                       # so many downloads of collected data are under way
        self.eye = Eye(self)
        self.lock = threading.Lock()
        self.prefs = dict(standby=10, collect=False, logo='raus', size=SIZES[0][0], exact=True, fps=120)  # small things about the machine that have nothing to do with sorting
        self.collected = Collected(os.path.join(self.folder, 'collected'))     # data for working on the machine, if prefs['collect']
        self.roast = 'medium'                  # what is in the hopper of the pretend machine
        self.tray = [36.0, 0.3, 50.0, 0.6]     # the sliders of the tray test: speed and power of tray 1, then of tray 2
        self.light = False                     # the light, as the page Test wants it
        self.pumping = False                   # the compressor runs for the page Test
        self.shake = dict(on=[False, False], hz=36.0, power=1.0)     # the trays, as the page Test wants them
        self.drops = []                        # the beans of the drop test: (what was seen, its photo from each camera)
        self.drop_stays = False                # something lies in front of a camera during the drop test
        self.tests = None                      # what the page Test still wants to try. None: that job takes nothing more
        self.testing = threading.Lock()
        self.leaving = None                    # 'off' or 'restart' while the Pi is being switched off
        self.lesson = None                     # the photos of the beans that are being taught
        self.resting_until = 0.0               # the compressor was too hot: no batch before this time
        self.used = set()                      # the batches that were started already, by their id
        self.machine = None
        self.thread = None
        self.job = None
        self.stop_wanted = False
        self.state = 'idle'
        self._answered = threading.Event()
        self._ending = threading.Lock()        # for a stop that comes at the very moment a job ends
        self._over = True                      # the job has said how it ended
        self.clear()
        self.step = None if self.ready() else 0            # a new machine begins with the guided setup
        self._read_prefs()

    def _take_over(self, name, old):
        """Calibration and results stay with the machine when the software changes.
        The first time they are taken over from the program folder."""
        mine, before = os.path.join(self.folder, name), os.path.join(HERE, old)
        os.makedirs(self.folder, exist_ok=True)
        if not os.path.exists(mine) and os.path.exists(before):
            shutil.copy(before, mine)
        return mine

    def _read_prefs(self):
        try:
            with open(os.path.join(self.folder, 'prefs.json'), encoding='utf-8') as f:
                self.prefs.update({key: value for key, value in json.load(f).items() if key in self.prefs})
            self.prefs['collect'] = self.prefs['collect'] is True
            if self.prefs['logo'] not in LOGOS:
                self.prefs['logo'] = LOGOS[0]
            if self.prefs['size'] not in dict(SIZES):
                self.prefs['size'] = SIZES[0][0]
            self.prefs['exact'] = self.prefs['exact'] is not False
            if self.prefs['fps'] not in FRAME_RATES:
                self.prefs['fps'] = 120
        except (OSError, ValueError, AttributeError):
            pass
        try:
            with open(os.path.join(self.folder, 'setup.json'), encoding='utf-8') as f:
                step = json.load(f)['step']
            if step is None or isinstance(step, int):
                self.step = step
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def clear(self):
        """Forgets the job before."""
        self.lines = []                # what the job has said so far
        self.question = None           # what the owner is asked to do now
        self.error = None
        self.result = None             # the good end of a job, in words
        self.sorter = None
        self.started = time.time()
        self.ended = None
        self.batch = ''                # the name that the owner gave this batch
        self.batch_id = None
        self.by = None                 # who started it, if not the owner at the machine
        self.cal_now = None            # the calibration with the settings of this batch
        self.profile_now = None        # the bean profile of this job: dict(id, name)
        self.wrong = None              # the beans do not look like the profile: dict(looks, suggest)
        self.force = False             # sort although the beans look different
        self.photos = None             # saves the photos of what is blown out
        self.collector = None          # writes down everything about this batch, if the owner wants data
        self.countdown_end = None

    def ready(self):
        """The machine itself is calibrated."""
        return bool(self.cal.get('machine') or self.cal['colour'])

    def quiet(self):
        """For so many seconds nobody has used a page of the machine, looked at the cameras or downloaded anything."""
        if self.sending:
            return 0
        return int(min(time.monotonic() - self.touched, time.time() - self.eye.asked))

    def busy(self):
        return bool(self.thread and self.thread.is_alive())

    # ---- what the page can ask for
    def start(self, job, batch=None, id=None, by=None, use=None, profile=None, name=None, force=None):
        """Starts a job. Returns None, or why not: a key of WHY."""
        with self.lock:
            if self.busy() or self.leaving:
                return 'busy'
            self.screen.on()
            if job in ('sort', 'teach', 'colour') and not self.ready():
                return 'not_calibrated'
            chosen = None
            if job == 'sort':
                chosen = self.profiles.get(profile) if profile else self.profiles.last()
                if not chosen:
                    return 'unknown_profile' if profile else 'profile_not_ready'
                if not chosen['colour']:
                    return 'profile_not_ready'
            if job in ('teach', 'colour'):
                name = str(name or '').strip()[:60]
                chosen = self.profiles.get(profile) if profile else None
                if profile and not chosen:
                    return 'unknown_profile'
                if not chosen and not name:
                    return 'no_name'
                chosen = chosen or dict(id=None, name=name)
            if job == 'sort' and time.time() < self.resting_until:
                return 'compressor_resting'
            batch_id = str(id) if id else 'b_' + time.strftime('%Y%m%d_%H%M%S_') + secrets.token_hex(2)
            if batch_id in self.used:
                return 'used'

            # Everything that can go wrong comes first: a wish that is refused must change nothing.
            todo = jobs.JOBS[job]
            cal_now = copy.deepcopy(self.cal)
            if job == 'sort':
                cal_now.update(chosen['settings'])
                cal_now['colour'] = chosen['colour']
            for key, value in (use or {}).items():
                if key in OWN:
                    cal_now[key] = self.clamp(key, value)          # only for this batch
            if job == 'sort':
                self.profiles.choose(chosen['id'])
                self.used.add(batch_id)

            self.clear()
            if job == 'drop':
                self.drops, self.drop_stays = [], False
            self.stop_wanted = False
            self.job = job
            self.state = 'starting'
            self.batch = str(batch or '')[:60].encode('utf-8', 'replace').decode()         # only what can be written to a file
            self.batch_id = batch_id
            self.by = by
            self.cal_now = cal_now
            self.profile_now = chosen and dict(id=chosen['id'], name=chosen['name'])
            self.force = force is True
            self.lesson = None
            self._over = False
            self.thread = threading.Thread(target=self._run, args=(todo,), daemon=True)
            self.thread.start()

    def stop(self):
        self.stop_wanted = True
        self._answered.set()
        machine = self.machine
        with self._ending:
            if self.busy() and not self._over:             # a job that has just ended stays as it ended
                self.state = 'stopping'
        if machine:
            machine.halt()             # magnets, valves and compressor off now, not when the job gets round to it

    def answer(self, question):
        """The owner has done what was asked. Only for the question that is on the screen: a double tap must not skip a step."""
        if question and question == self.question:
            self.question = None
            self._answered.set()

    @staticmethod
    def clamp(key, value):
        value = float(value)
        if not math.isfinite(value):
            raise ValueError('not a number')
        low, high = LIMITS[key]
        return min(high, max(low, value))

    def settings(self, wish):
        """The air pressure is the only setting of the machine itself. Everything else belongs to the beans.
        Returns None, or why not."""
        if self.job == 'calibrate' and self.busy():
            return 'Wait until the calibration is finished.'
        if 'pressure' in wish:
            self.cal['pressure'] = self.clamp('pressure', wish['pressure'])
            save(dict(self.cal), self.calibration_file)
            machine = self.machine                         # the job may end at this very moment
            if self.job == 'sort' and self.state == 'running' and hasattr(machine, 'pico'):
                machine.pico.tell(f"P {self.cal['pressure']}")

    def profile(self, wish):
        """Name and settings of a bean profile. The colour only comes from real beans. Returns None, or why not."""
        id = wish.get('id') or ''
        settings = {key: self.clamp(key, value) for key, value in (wish.get('settings') or {}).items() if key in OWN}
        name = str(wish.get('name') or '').strip()[:60]
        if wish.get('remove'):
            return None if self.profiles.drop(id) else WHY['unknown_profile']
        if not self.profiles.get(id) and not name:
            return WHY['no_name']
        self.profiles.put(id or self.profiles.new_id(name), name or None, settings, start=self._own_settings())
        sorting_these = self.job == 'sort' and self.busy() and self.profile_now and self.profile_now['id'] == id
        if sorting_these:
            self.cal_now.update(settings)                  # moved by hand while it sorts: works at once

    def taught(self, wish):
        """The owner has put the line between good and pale. Returns None, or why not."""
        lesson = self.lesson
        if not lesson or not lesson.sorted:
            return 'These photos are gone. Teach the beans again.'
        if wish.get('discard'):
            self.lesson = None
            return
        try:
            colour = lesson.colour(int(wish['cut']))
        except ValueError as error:
            return str(error)
        self.save_colour(lesson.id, lesson.name, colour, 'photos')
        self.lesson = None

    def save_colour(self, id, name, colour, how):
        """The machine has learned what these beans look like."""
        profile = self.profiles.put(id or self.profiles.new_id(name), name, colour=colour, how=how, start=self._own_settings())
        self.profiles.choose(profile['id'])
        self.result = f"“{profile['name']}” is saved."

    def save_calibration(self):
        save(self.cal, self.calibration_file)

    def _own_settings(self):
        """What a new bean profile begins with."""
        return {key: self.cal[key] for key in OWN}

    def set_trays(self, values):
        hz1, power1, hz2, power2 = [float(value) for value in values]
        between = lambda value, low, high: min(high, max(low, value))
        self.tray = [between(hz1, 1, 100), between(power1, 0, 1), between(hz2, 1, 100), between(power2, 0, 1)]

    def test(self, wish):
        """One part on its own: the light, the trays, a puff of one valve, or the compressor for a moment.
        The first wish starts the job. Returns None, or why not."""
        what = wish.get('do')
        step = light = shake = None
        if what == 'valve' and wish.get('n') in (1, 2, 3, 4):
            step = ('valve', wish['n'])
        elif what == 'pump':
            step = ('pump', None)
        elif what == 'light' and isinstance(wish.get('on'), bool):
            light = wish['on']
        elif what == 'trays' and [type(on) for on in wish['on']] == [bool, bool]:
            shake = dict(on=wish['on'], hz=min(100.0, max(1.0, float(wish['hz']))), power=min(1.0, max(0.0, float(wish['power']))))
        else:
            raise ValueError('unknown part')
        with self.testing:
            begin = self.job != 'test' or not self.busy() or self.tests is None
            if begin:
                if shake and not any(shake['on']):         # only the sliders were moved
                    self.shake = shake
                    return
                if self.job == 'test' and self.thread:
                    self.thread.join(5)                    # the test before is just ending
                self.tests, self.light = [], False
            before = self.shake
            if step:
                self.tests.append(step)
            elif shake:
                self.shake = shake
            else:
                self.light = light
            if begin:
                why_not = self.start('test')
                if why_not:
                    self.tests, self.light, self.shake = None, False, before
                    return WHY[why_not]

    def prefer(self, wish):
        if 'standby' in wish:
            self.prefs['standby'] = int(min(240, max(0, float(wish['standby']))))
        if 'collect' in wish:
            self.prefs['collect'] = wish['collect'] is True
        if wish.get('logo') in LOGOS:
            self.prefs['logo'] = wish['logo']
        cameras = lambda: [self.prefs[key] for key in ('size', 'exact', 'fps')]
        before = cameras()
        if type(wish.get('size')) is int and wish['size'] in dict(SIZES):
            self.prefs['size'] = wish['size']
        if type(wish.get('exact')) is bool:
            self.prefs['exact'] = wish['exact']
        if type(wish.get('fps')) is int and wish['fps'] in FRAME_RATES:
            self.prefs['fps'] = wish['fps']
        if cameras() != before and not self.busy():
            self.eye.close()                               # who looks gets it in a moment. A job keeps what it began with
        write_json(os.path.join(self.folder, 'prefs.json'), self.prefs)

    def history(self):
        """The last batches for the page. Those with collected data say so."""
        rows = self.records.history(self.profiles)
        for row in rows:
            data = self.collected.about(row['batch'])
            if data:
                row['data'] = data
        return rows

    def forget_data(self):
        """Deletes all collected data, but for the batch that is running."""
        self.collected.delete(self.batch_id if self.busy() else None)

    def setup(self, wish):
        """The guided setup: which screen it is on. Kept on the disk, so that it goes on there after a power cut."""
        step = wish.get('step')
        self.step = min(LAST_STEP, max(0, int(step))) if step is not None else None
        write_json(os.path.join(self.folder, 'setup.json'), dict(step=self.step))

    def power(self, again):
        """Switches the whole machine off, or starts it again. First everything that moves stops, and the disk is written."""
        if self.leaving:
            return
        self.stop()
        self.leaving = 'restart' if again else 'off'

        def leave():
            self.eye.close()
            if self.thread:
                self.thread.join(8)
            if hasattr(os, 'sync'):
                os.sync()
            time.sleep(1.5)
            try:
                self.net.pi.off(again)
            except Exception as error:
                self.error = str(error) if isinstance(error, system.Trouble) else 'The Pi could not be switched off.'
                self.state = 'error'
                self.leaving = None
                return
            if self.virtual:
                time.sleep(3)
                self.leaving = None

        threading.Thread(target=leave, daemon=True).start()

    # ---- running a job
    def _run(self, job):
        end = 'idle'
        try:
            self._count_down()
            self.eye.close()
            job(self)
            end = 'done' if self.result else 'idle'
        except calibrate.Problem as problem:
            self.error = str(problem)
        except Exception as error:
            if not self.stop_wanted and not isinstance(error, Stopped):
                self.error = str(error) or type(error).__name__
        finally:
            try:
                self._wind_up()
            except Exception as error:                     # whatever it is, the machine must not stay on "stopping"
                self.machine = None
                self.error = self.error or str(error) or type(error).__name__
            with self._ending:
                self._over = True
                self.state = 'error' if self.error else end

    def _wind_up(self):
        """After a job, however it ended: everything off, and what there is to keep is kept."""
        self.ended = time.time()
        self.question = None
        machine = self.machine
        try:
            if machine:
                machine.stop()
        except Exception as error:
            self.error = self.error or f'Could not switch off cleanly: {error}. Pull the plug.'
        pumped = getattr(getattr(machine, 'pico', None), 'status', [0] * 4)[2]
        if pumped >= REST_AFTER:
            self.resting_until = time.time() + REST
        self.machine = None
        if self.lesson and not self.lesson.sorted:
            self.lesson = None
        self._write_down()

    def _count_down(self):
        """Started from elsewhere: nothing moves until the touchscreen has counted down."""
        if not self.by or self.job != 'sort':
            return
        self.countdown_end = time.time() + COUNTDOWN
        self.state = 'countdown'
        while time.time() < self.countdown_end:
            if self.stop_wanted:
                raise Stopped()        # countdown_end stays: that is how the batch is known to be cancelled
            time.sleep(0.02)
        self.countdown_end = None
        self.state = 'starting'

    def _write_down(self):
        """Keeps what there is to keep of the job that has just ended."""
        if self.photos:
            self.photos.close()
        outcome = self._outcome() if self.job == 'sort' else None
        if self.collector:
            try:
                self.collector.close(outcome)
            except Exception:
                pass                                       # the record of the batch is more important than this data
        writes = []
        if self.sorter:
            writes.append(lambda: self.records.note(self.batch, self.started, self.ended, self.sorter.stats, self.result))
        if outcome:
            writes.append(lambda: self.records.keep(outcome))
        for write in writes:                               # one after the other: a full disk must not lose both
            try:
                write()
            except Exception as error:                     # whatever it is, the machine must not stay on "stopping"
                self.error = self.error or f'Could not save the result: {error}'

    def _outcome(self):
        """What the connected apps hear about this batch."""
        stats = self.sorter.stats if self.sorter else dict(good=0, rejected=0)
        if self.countdown_end:
            outcome = 'cancelled'
        elif self.error:
            outcome = 'failed'
        else:
            outcome = 'finished' if self.result else 'stopped'
        result = dict(
            batch=self.batch_id, name=self.batch, by=self.by, outcome=outcome, error=self.error,
            reason='wrong_profile' if self.wrong else None, profile=self.profile_now['id'],
            started=round(self.started, 3), ended=round(self.ended, 3), seconds=round(self.ended - self.started),
            beans=stats['good'] + stats['rejected'], removed=stats['rejected'],
            settings={key: self.cal_now[key] for key in LIMITS},
            pictures=self.photos.saved if self.photos else 0, pictures_missing=self.photos.missing if self.photos else 0)
        try:
            timing = self.sorter.timing_report() if self.sorter else None
        except Exception:
            timing = None                                  # the record of the batch is more important than this readout
        if timing:                                         # how tight the timing was: for the owner, the apps do not hear it
            result['timing'] = timing
        return result

    # ---- what a job uses
    def make_machine(self, cal):
        size = self.prefs['size'], dict(SIZES)[self.prefs['size']]
        if self.virtual:
            from sorter.pretend import Pretend
            Pretend.roast = self.roast
            return Pretend(cal, size=size, rate=self.prefs['fps'])
        from sorter.machine import Machine
        return Machine(cal, size=size, exact=self.prefs['exact'], rate=self.prefs['fps'])

    def make_pico(self):
        """The machine without its cameras."""
        if self.virtual:
            return self.make_machine(self.cal)
        from sorter.machine import Pico
        return OnlyPico(Pico())

    def open_machine(self, cal, cameras=True):
        """Switches the machine on for this job. Without cameras only the Pico is needed."""
        self.machine = self.make_machine(cal) if cameras else self.make_pico()
        if self.stop_wanted:
            raise Stopped()
        self.state = 'running'
        return self.machine

    def say(self, line):
        self.lines.append(line)

    def ask(self, question):
        """Shows a question and waits until the owner has done it."""
        if self.virtual:
            self.machine.asked(question)
        self._answered.clear()
        if self.stop_wanted:           # stop came a moment ago: nobody would answer any more
            raise Stopped()
        self.question = question
        self._answered.wait()
        self.question = None
        if self.stop_wanted:
            raise Stopped()

    # ---- what the page shows
    def show(self):
        cal = self.cal
        timed_for = cal.get('machine')                     # the air pressure at which the puffs were timed
        machine = self.machine
        seeing = machine or self.eye.machine               # who has the cameras now
        lesson = self.lesson                               # the job changes these two while the page asks
        countdown_end = self.countdown_end
        state = dict(
            version=VERSION, quiet=self.quiet(), setup=self.step, leaving=self.leaving, dark=self.screen.dark, prefs=self.prefs,
            state=self.state, job=self.job, virtual=self.virtual, ready=self.ready(),
            profiles=self.profiles.show(), profile=(self.profiles.last() or {}).get('id'), using=self.profile_now,
            wrong=self.wrong, lesson=bool(lesson and lesson.sorted),
            photos=len(lesson.beans) if lesson else 0, roast=self.roast if self.virtual else None,
            retime=bool(timed_for and timed_for is not True and abs(timed_for - cal['pressure']) > 0.05),
            lines=self.lines[-30:], question=self.question, error=self.error, result=self.result,
            batch=self.batch, batch_id=self.batch_id, by=self.by,
            countdown=max(1, math.ceil(countdown_end - time.time())) if countdown_end and self.busy() else None,
            resting=time.time() < self.resting_until, tray=self.tray, light=self.light, pumping=self.pumping, shake=self.shake, set={'pressure': cal['pressure']}, limits=LIMITS,
            cams=bool(getattr(seeing, 'last', None)), eye=self.eye.error, how=seeing.how() if hasattr(seeing, 'how') else {})
        if self.drops or self.job == 'drop':
            state['drop'] = dict(stays=self.drop_stays, beans=[told for told, _ in self.drops])
        sorter = self.sorter
        if sorter:
            stats = sorter.stats
            beans = stats['good'] + stats['rejected']
            state['batch_now'] = dict(
                beans=beans, grams=round(beans * GRAM), quakers=stats['rejected'],
                rate=round(sorter.beans_per_second(machine.now(), 2)) if machine else 0,
                seconds=round((self.ended or time.time()) - self.started),
                late=stats['too_late'], miss=stats['miss'], hit=stats['hit'])
        pico = getattr(seeing, 'pico', None)
        if pico:
            state['bar'], state['hot'] = round(pico.status[0], 2), pico.status[2] > HOT_AFTER
            state['volts'] = round(pico.status[4], 2) if len(pico.status) > 4 else None
        return state

    def picture(self, cam):
        """What this camera sees now, as JPEG with a ring around every bean. None if the cameras are off."""
        import cv2
        machine = self.machine or self.eye.machine
        look = machine.look(cam) if hasattr(machine, 'look') else None
        if look is None:
            return None
        picture, beans = look
        picture = cv2.cvtColor(picture, cv2.COLOR_RGB2BGR)
        if picture.shape[1] < SIZES[-1][0]:                # the rings are thin and smooth on every size
            picture = cv2.resize(picture, SIZES[-1], interpolation=cv2.INTER_LINEAR)
        for x, y, _, size in beans:
            radius = int(max(8, (size / 3.14) ** 0.5 + 5))
            cv2.circle(picture, (int(x / 2), int(y / 2)), radius, (120, 220, 120), 1, cv2.LINE_AA)
        return cv2.imencode('.jpg', picture, [cv2.IMWRITE_JPEG_QUALITY, 75])[1].tobytes()
