"""What the machine can do. Every job runs in the thread that the Control gives it, and gets that Control.

A job says what it is doing with control.say(), asks the owner with control.ask(), and ends
by setting control.result. Trouble that the owner must put right is a calibrate.Problem.
"""
import copy
import os
import time

from sorter import calibrate, questions
from sorter.beans import Guard, Teach
from sorter.core import Sorter
from sorter.drop import Drop, Recorder
from where import version

LESSON_BEANS = (100, 600)              # so many beans a lesson needs at least, and at most
LESSON_RATE = 20.0                     # beans per second while photos are taken: slowly, one by one
DROPS_KEPT = 20                        # the page shows so many beans of the drop test
LIGHT_AT_MOST = 15 * 60                # seconds after which the test of single parts ends, also with the light or a tray on
TEST_PUFF = 0.05                       # seconds a valve opens when it is tested
TEST_PUMP = 5                        # seconds the compressor runs when it is tested
TEST_BAR = 1.0                         # and it stops earlier at this pressure
ALMOST_BLACK = 40                      # brightness below which camera B is looking at an empty machine, not at white paper


def sort(control):
    """Blows out the pale beans until no more beans come."""
    cal = control.cal_now
    machine = control.open_machine(cal)
    control.say('Filling with air')
    machine.pump_to(cal['pressure'], 20)
    control.say('Sorting')
    control.sorter = sorter = Sorter(machine, cal)
    _save_photos(control, machine, sorter)
    control.started = time.time()
    collector = _collect(control, machine, sorter)
    guard = Guard(cal['colour'])
    guard.done = guard.done or control.force
    done = False

    def tick(now):
        nonlocal done
        sorter.flow(now)
        if collector:
            collector.tick(now)
        done = done or sorter.finished(now)
        odd = guard.look(sorter.first_colours)
        if odd:
            _wrong_beans(control, *odd)

    while not done:
        calibrate.run(machine, sorter, 0.5, tick)
    control.result = 'No more beans. The machine switched itself off.'


def _wrong_beans(control, looks, colour):
    """These beans do not look like their profile: stop, and say which profile would fit."""
    name = control.profile_now['name']
    fitting = Guard.nearest(colour, control.profiles.all(), control.profile_now['id'])
    other = control.profiles.get(fitting)
    control.wrong = dict(looks=looks, suggest=fitting)
    raise calibrate.Problem(f'These beans look {looks} than “{name}”.' + (f" They look like “{other['name']}”." if other else ''))


def _collect(control, machine, sorter):
    """Data for working on the machine, if the owner has switched that on: everything about every bean."""
    if not control.prefs['collect']:
        return None
    try:
        from sorter import core, machine as real
        from sorter.collect import Collector
        if not control.collected.make_room():
            control.say('No data is collected: the disk is full.')
            return None
        about = dict(
            batch=control.batch_id, name=control.batch, by=control.by, profile=control.profile_now, version=version(),
            virtual=control.virtual, started=control.started, clock_at_start=sorter.started, calibration=control.cal_now,
            pictures_per_second=real.FRAME_RATE, picture_size=machine.size, jets_at=core.S_JET,
            sorter=dict(margin=sorter.MARGIN, decide_before=sorter.DECIDE_BEFORE, both_valves_within=sorter.BOTH_VALVES_WITHIN))
        control.collector = collector = Collector(control.collected.path(control.batch_id), about, machine)
        collector.watch(sorter)
        return collector
    except Exception as error:                             # sorting is more important
        control.say(f'No data is collected: {error}')
        return None


def _save_photos(control, machine, sorter):
    """A photo of every bean that is blown out."""
    try:
        from sorter.pictures import Pictures
        control.photos = photos = Pictures(os.path.join(control.folder, 'pictures', control.batch_id))
    except Exception:
        return                                             # disk full or not allowed: sorting is more important

    def snap(track):
        try:
            photos.put(machine.snap(track), machine.now() - sorter.started)
        except Exception:
            photos.missing += 1

    sorter.on_reject = snap


def calibrate_machine(control):
    """The machine measures itself. It works on a copy: a stopped calibration changes nothing."""
    cal = copy.deepcopy(control.cal)
    machine = control.open_machine(cal)
    control.ask(questions.PAPER_IN)
    while max(machine.white()) < ALMOST_BLACK:
        control.ask(questions.PAPER_NOT_SEEN)
    control.ask(questions.PAPER_OUT)
    calibrate.everything(machine, cal, control.say, control.ask, with_colour=False)
    control.cal = cal
    control.save_calibration()
    control.result = 'Calibration finished and saved.'


def colour(control):
    """Learns a bean profile from beans that were picked by hand: a cup of good ones, a cup of quakers."""
    cal = copy.deepcopy(control.cal)
    machine = control.open_machine(cal)
    control.ask(questions.RUN_EMPTY)
    calibrate.colour(machine, cal, control.say, control.ask)
    control.save_colour(control.profile_now['id'], control.profile_now['name'], cal['colour'], 'picked')


def teach(control):
    """About 300 beans walk past the cameras. Nothing is blown out; the photos are put in order from dark to pale."""
    fewest, most = LESSON_BEANS
    cal = copy.deepcopy(control.cal)
    cal['target_rate'] = min(LESSON_RATE, cal['target_rate'])
    machine = control.open_machine(cal)
    control.ask(questions.POUR_BEANS)
    control.say('Taking photos')
    control.lesson = lesson = Teach(control.profile_now['id'], control.profile_now['name'])
    sorter = Sorter(machine, cal, 'watch')
    sorter.cal['stop_after'] = 6.0
    done = False

    def seen(track):
        sorter.note_bean(machine.now())
        if track.cam.count('A') + track.cam.count('B') >= 3:
            lesson.add(track, machine.snap(track))

    def tick(now):
        nonlocal done
        sorter.flow(now)
        done = done or sorter.finished(now) or len(lesson.beans) >= most

    sorter.on_done = seen
    while not done:
        calibrate.run(machine, sorter, 0.5, tick)
    if len(lesson.beans) < fewest:
        control.lesson = None
        raise calibrate.Problem(f'Only {len(lesson.beans)} beans came past. Pour in more, at least {fewest}.')
    lesson.ready()
    control.result = 'Now show the machine where the pale beans begin.'


def trays(control):
    """The tray test: the two trays follow the sliders on the page, until stop."""
    machine = control.open_machine(control.cal, cameras=False)
    sent = None
    while not control.stop_wanted:
        if control.tray != sent:
            sent = list(control.tray)
            machine.trays(*sent)
        error = getattr(getattr(machine, 'pico', None), 'error', None)
        if error:
            raise RuntimeError(error)
        time.sleep(0.1)


def test(control):
    """Single parts on their own, as the page Test asks for them. Needs no cameras.
    It ends by itself: soon after the last part when the light and the trays are off, otherwise after LIGHT_AT_MOST."""
    try:
        machine = control.open_machine(control.cal, cameras=False)
        light = False
        pump_until = 0
        shake = None
        quiet_since = began = time.time()
        while not control.stop_wanted:
            now = time.time()
            if now - began > LIGHT_AT_MOST:
                return
            if control.light != light:
                light = control.light
                machine.pico.tell(f'L {int(light)}')
                quiet_since = now
            if control.shake != shake:
                shake = control.shake
                hz, power = shake['hz'], shake['power']
                machine.trays(hz, power * shake['on'][0], hz, power * shake['on'][1])
                quiet_since = now
            if control.tests:
                part, number = control.tests.pop(0)
                if part == 'valve':
                    machine.fire(number - 1, machine.now() + 0.03, TEST_PUFF)
                else:
                    machine.pico.tell(f'P {TEST_BAR}')
                    pump_until = now + TEST_PUMP
                    control.pumping = True
                quiet_since = now
            if pump_until and now > pump_until:
                machine.pico.tell('P 0')
                pump_until = 0
                control.pumping = False
                quiet_since = now
            if machine.pico.error:
                raise RuntimeError(machine.pico.error)
            if not pump_until and now - quiet_since > 5:
                with control.testing:                      # a wish that comes right now is not lost
                    if not control.light and not light and not any(control.shake['on']) and not any(shake['on']) and not control.tests:
                        control.tests = None
                        return
            time.sleep(0.05)
    finally:
        control.tests = None
        control.light = control.pumping = False
        control.shake = dict(control.shake, on=[False, False])


def check(control):
    """The first look at a new machine: are both boards, both cameras and the light there? Then it leaves the cameras on."""
    machine = control.open_machine(control.cal)
    control.say('Boards: both answer')
    end = time.time() + 1.5
    while time.time() < end:
        for _ in machine.frames(0.3):
            pass
    dark = []
    for cam in 'AB':
        look = machine.look(cam)
        if look is None:
            raise RuntimeError(f'Camera {cam} sends no picture. Check both ends of its cable.')
        picture = look[0]
        if (picture.max(2) > 150).mean() < 0.004:          # hardly a pixel is bright: the LED strips are not in the picture
            dark.append(cam)
    control.say('Cameras: both send pictures')
    control.say('Light: ' + ('on' if not dark else
                             'camera ' + ' and '.join(dark) + ' sees almost no light. Check the LED strip and its plug'))
    end = time.time() + 300                                # the cameras stay on, for the page to show them
    while time.time() < end and not control.stop_wanted:
        for _ in machine.frames(0.5):
            pass


def drop(control):
    """The drop test: for every single bean that falls past the cameras, how well they have seen it. Only the cameras and the light are on.
    All its pictures are kept, until the next drop test."""
    machine = control.open_machine(control.cal)

    def tell(told, photos):
        control.drops = (control.drops + [(told, photos)])[-DROPS_KEPT:]

    about = dict(version=version(), picture_size=machine.size, virtual=control.virtual, started=time.time(), calibration=control.cal)
    recorder = Recorder(os.path.join(control.folder, 'drop_test'), about, machine, tell)
    drops = Drop()
    began = time.time()
    next_bean = machine.now() + 2
    try:
        while not control.stop_wanted and time.time() - began < LIGHT_AT_MOST:
            for cam, t, beans in machine.frames(0.5):
                seen = drops.picture(cam, t, beans)
                control.drop_stays = drops.stays
                if seen:
                    recorder.keep(seen)
            recorder.check()
            if control.virtual and machine.now() > next_bean:
                machine.let_fall()
                next_bean = machine.now() + 2
    finally:
        recorder.close()


JOBS = dict(sort=sort, calibrate=calibrate_machine, colour=colour, teach=teach, trays=trays, test=test, check=check, drop=drop)
