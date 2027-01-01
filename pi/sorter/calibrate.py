"""Self-calibration. Every step measures, stores the result and says in plain words what it found.

All steps take the machine (the real one or a pretend one), the calibration `cal` that they
fill in, and `say`, a function for one line of text to the owner.
"""
import numpy as np

from . import questions
from .core import DEFAULT, Sorter
from .geometry import S_JET
from .tracker import Track


class Problem(Exception):
    """Something the owner must put right. The text says what."""


TOO_FEW_BEANS = 'Too few beans seen by both cameras. Clean the lenses and check the light.'


def run(machine, sorter, seconds, tick=None):
    """Lets the machine run and hands every picture to the sorter. tick(now) is called ten times a second."""
    next_tick = machine.now()
    for cam, t, beans in machine.frames(seconds):
        sorter.frame(cam, t, beans)
        if tick and machine.now() >= next_tick:
            tick(machine.now())
            next_tick += 0.1


def air(machine, cal, say):
    """Is there enough air, does it stay, and does every valve open?"""
    pressure = machine.pump_to(cal['pressure'], 20.0)
    if pressure < cal['pressure'] - 0.2:
        raise Problem(f'Only {pressure:.1f} bar after 20 s. Look for a leak, or check the compressor.')
    loss = machine.leak(3.0)
    say(f'Air: {pressure:.1f} bar, loses {loss:.2f} bar in 3 s' + (' (too much: check the hoses)' if loss > 0.4 else ', good'))
    for valve in range(4):
        trace = machine.dip(valve, 20000)              # pressure every 0.5 ms, valve is told to open at 5 ms
        if trace is None:
            continue
        trace = np.array(trace, float)
        before = trace[:9].mean()
        noise = max(trace[:9].std(), 1e-6)
        drop = before - trace[10:80].min()
        if drop < 6 * noise:
            raise Problem(f'Valve {valve + 1} does not open (no pressure drop). Check its wire and hose.')
        opens_at = 10 + int(np.argmax(trace[10:] < before - 0.25 * drop))
        cal['latency'][valve] = float(np.clip((opens_at * 0.5 - 5) / 1000, 0.002, 0.04))
    say('Valves: all four open. First guess of the delay: ' + ', '.join(f'{1000 * x:.0f}' for x in cal['latency']) + ' ms')


def trays(machine, cal, say):
    """Looks for the speed at which each tray moves the most beans with the same small pulse."""
    sorter = Sorter(machine, cal, 'watch')
    count = lambda: sorter.tracker.count
    usual = DEFAULT['hz']
    machine.trays(usual[0], 0.30, usual[1], 0.6)
    run(machine, sorter, 4.0)
    if count() < 5:
        machine.trays(usual[0], 0.7, usual[1], 0.8)
        run(machine, sorter, 5.0)
        if count() < 5:
            raise Problem('No beans arrive. Is the hopper filled and the gate open?')
    found = []
    for tray in (1, 0):                                # tray 2 first: it must always be the faster one
        measured = []
        for hz in range(int(usual[tray]) - 8, int(usual[tray]) + 21, 3):
            speeds = [usual[0], cal['hz'][1]]
            speeds[tray] = hz
            power = [0.30, 0.45] if tray else [0.22, 0.7]
            machine.trays(speeds[0], power[0], speeds[1], power[1])
            run(machine, sorter, 0.8)                  # let the stream settle, then count for two seconds
            before = count()
            run(machine, sorter, 2.0)
            measured.append((hz, (count() - before) / 2.0))
        hz, rate = np.array(measured).T
        weight = np.clip(rate - rate.max() * 0.5, 0, None)
        peak = float((hz * weight).sum() / weight.sum()) if weight.sum() > 0 else usual[tray]
        cal['hz'][tray] = round(peak - 2.0, 1)
        found.append(f'tray {tray + 1} shakes best at {peak:.0f} per second')
    say('Trays: ' + ', '.join(found))
    cal['power'] = list(DEFAULT['power'])


def view(machine, cal, say, seconds=14.0):
    """Free fall is a perfect ruler: beans must speed up by gravity. This lines up both cameras and finds the lanes."""
    residual = None
    for step in range(3):
        sorter = Sorter(machine, cal, 'watch')
        done = []
        sorter.on_done = done.append
        few = sorter.few                               # few pictures of each bean: then more beans
        run(machine, sorter, (seconds if step else 6.0) * (2 if few else 1), sorter.flow)
        beans = [track for track in done if track.cam.count('B') >= (3 if few else 4)]
        if len(beans) < 25:
            raise Problem(TOO_FEW_BEANS)
        cal['g'] = _gravity(beans, 3 if few else 4)
        residual = _line_up_camera_a(beans, cal, residual, 2 if few else 3)
    if residual is None:
        raise Problem(TOO_FEW_BEANS)

    z = np.array([np.median(track.z) for track in beans])
    lanes = np.array(cal['lanes'])
    for _ in range(20):                                # every bean to its nearest lane, every lane to the middle of its beans
        nearest = np.argmin(np.abs(z[:, None] - lanes), 1)
        lanes = np.array([np.median(z[nearest == i]) if (nearest == i).sum() > 3 else lanes[i] for i in range(4)])
    cal['lanes'] = lanes.tolist()
    say(f'Cameras: lined up to {np.median(np.abs(residual)):.1f} mm, lanes at ' + ', '.join(f'{x:.0f}' for x in lanes) + ' mm')


def _gravity(beans, least):
    """Gravity as camera B sees it: the bend of every flight, the sharper measurements counting more."""
    measured = []
    for track in beans:
        b = np.array(track.cam) == 'B'
        t, s = np.array(track.t)[b], np.array(track.s)[b]
        near = s < S_JET + 25
        if near.sum() >= least:
            curve, error = np.polyfit(t[near] - t[near].mean(), s[near], 2, cov='unscaled')
            measured.append((2 * curve[0], 1 / (4 * error[0, 0])))
    if not measured:
        raise Problem(TOO_FEW_BEANS)
    g, weight = np.array(measured).T
    middle = np.median(g)
    sound = np.abs(g - middle) < 4 * np.median(np.abs(g - middle)) + 1
    return float((g[sound] * weight[sound]).sum() / weight[sound].sum())


def _line_up_camera_a(beans, cal, residual, least):
    """Camera B alone gives the flight of each bean. Where camera A saw the same bean must lie on it.

    Corrects cal['a_s'] and cal['a_z'] and returns how far the looks of camera A are still off, across.
    With too few pairs nothing changes.
    """
    g = cal['g']
    seen_s, flight_s, seen_z, flight_z = [], [], [], []
    for track in beans:
        b = np.array(track.cam) == 'B'
        only_b = Track(0)
        for i in np.flatnonzero(b):
            if track.s[i] < S_JET - 5:
                only_b.add('B', track.t[i], track.s[i], track.z[i], None, 0)
        fit = only_b.fit(g)
        if fit is None or len(only_b.t) < least:
            continue
        for i in np.flatnonzero(~b):
            if abs(track.t[i] - fit.t0) < 0.045:
                s, z = fit.at(track.t[i], g)
                seen_s.append(track.s[i])
                flight_s.append(s)
                seen_z.append(track.z[i])
                flight_z.append(z)
    if len(seen_s) <= 40:
        return residual
    for key, seen, flight in (('a_s', seen_s, flight_s), ('a_z', seen_z, flight_z)):
        seen, flight = np.array(seen), np.array(flight)
        sound = np.ones(len(seen), bool)
        for _ in range(4):                             # a straight line, leaving out the looks that do not fit
            line = np.polyfit(seen[sound], flight[sound], 1)
            residual = flight - np.polyval(line, seen)
            sound = np.abs(residual) < 3 * np.median(np.abs(residual[sound])) + 0.1
        old = cal[key]
        cal[key] = [float(line[1] + line[0] * old[0]), float(line[0] * old[1])]
    return residual


def timing(machine, cal, say, need=70):
    """Shoots at single beans, a bit too early and a bit too late on purpose, and watches what happens."""
    sorter = Sorter(machine, cal, 'watch')
    sorter.lead = 0.012
    if sorter.few:
        need *= 2                                      # every shot is seen less often: so more of them
    shots = [0] * 4                                    # how many test shots each valve has had
    offsets = np.linspace(-0.012, 0.012, 9)
    tried = 0
    not_shot = []                                      # beans that were left alone: they show the zero line
    sorter.on_done = lambda track: not_shot.append(track) if not track.shot else None

    def test(track, fit):
        nonlocal tried
        neighbours = [other for other in sorter.tracker.tracks
                      if other is not track and abs(other.last_seen - track.last_seen) < 0.02
                      and abs(other.s[-1] - track.s[-1]) < 45]
        valve = sorter.valves_for(fit.z0)[0]
        if neighbours or shots[valve] >= need:
            return
        shots[valve] += sorter.fire(track, fit, extra=float(offsets[tried % 9]) + 1e-9, puff=0.012)
        tried += 4

    sorter.test = test
    for _ in range(36 if sorter.few else 12):
        run(machine, sorter, 5.0, sorter.flow)
        if min(shots) >= need:
            break

    g = cal['g']
    first_guess = np.array(cal['latency'])
    seen = [[(track, shot) for track, shot in sorter.shots if shot['v'] == valve and shot.get('defl')] for valve in range(4)]
    cal['bias'] = _zero_line(sorter, not_shot)

    times = np.arange(-0.03, 0.05, 0.0005)

    def expected(track, shot, latency, reach=8.0):
        """how far a puff with this delay would have pushed the bean, at every look behind the jets"""
        fit = track.fit(g, S_JET - 9)
        t = shot['ta'] + times
        s = fit.at(t, g)[0]
        on = shot['on'] + latency
        in_jet = ((t > on) & (t < on + shot['puff'] + 0.003) & (np.abs(s - S_JET) < reach)).astype(float)
        moved = np.cumsum(np.cumsum(in_jet)) * 0.0005 ** 2 * 1e6
        return [np.interp(look[0], t, moved) for look in shot['defl']]

    best = []                                          # for each valve: (delay, push, how much of the movement that explains)
    for valve in range(4):
        if len(seen[valve]) < 12:
            raise Problem(f'Nozzle {valve + 1}: too few test shots seen ({len(seen[valve])}).')
        pushed = np.concatenate([[sorter.push_seen(track, look) for look in shot['defl']] for track, shot in seen[valve]])
        tries = []
        for latency in np.arange(0.0, 0.0365, 0.001):
            model = np.concatenate([expected(track, shot, latency) for track, shot in seen[valve]])
            push = max(0.0, (model @ pushed) / (model @ model + 1e-9))
            tries.append((np.sum(np.minimum((pushed - push * model) ** 2, 49.0)), latency, push))
        error, latency, push = min(tries)
        nothing = np.sum(np.minimum(pushed ** 2, 49.0))
        best.append((latency, push, 1 - error / nothing))
        if push * 1000 < 20 or 1 - error / nothing < 0.2:
            raise Problem(f'Nozzle {valve + 1} does not move the beans enough. More pressure, or move the nozzle bar closer.')

    # pressure and camera must agree on the differences between the valves
    by_camera = np.array([b[0] for b in best])
    step = float(np.median(by_camera - first_guess))
    agrees = np.abs(by_camera - first_guess - step) < 0.003
    latency = 0.4 * np.where(agrees, by_camera, first_guess + step) + 0.6 * (first_guess + step)
    cal['latency'] = [float(np.clip(x, 0.001, 0.04)) for x in latency]
    say('Puffs: real delay ' + ', '.join(f'{1000 * x:.0f}' for x in latency) + ' ms, push '
        + ', '.join(f'{b[1] * 1000:.0f}' for b in best) + ' m/s2')


def _zero_line(sorter, not_shot):
    """What beans do behind the jets that were NOT hit. A hit is measured against this."""
    looks = [(look[1], *sorter.where(track, look)) for track in not_shot for look in sorter.deflection(track)]
    if len(looks) <= 60:
        return [0.0] * 4
    looks = np.array(looks)
    sound = np.ones(len(looks), bool)
    for _ in range(4):
        bias = np.linalg.lstsq(looks[sound, 1:], looks[sound, 0], rcond=None)[0]
        error = looks[:, 0] - looks[:, 1:] @ bias
        sound = np.abs(error) < 3.5 * np.median(np.abs(error[sound])) + 0.05
    return [float(x) for x in bias]


def colour(machine, cal, say, ask):
    """One cup of good beans, one cup of quakers. The machine finds the line between them."""
    looks = []
    for question, name in ((questions.GOOD_BEANS, 'GOOD beans'), (questions.QUAKERS, 'QUAKERS')):
        ask(question)
        sorter = Sorter(machine, cal, 'watch')
        done = []
        sorter.on_done = done.append
        run(machine, sorter, 6.0, sorter.flow)
        for _ in range(8):
            if len(done) >= 40:
                break
            run(machine, sorter, 3.0, sorter.flow)
        seen = [track.colour(cam) for track in done for cam in 'AB' if track.cam.count(cam) >= 2]
        if len(seen) < 40:
            raise Problem(f'Only {len(seen)} looks at the {name}. Run this step again with more beans.')
        looks.append(np.array(seen))

    good, pale = looks
    spread = np.cov(good.T) + np.cov(pale.T) + np.eye(3) * 0.5
    w = np.linalg.solve(spread, pale.mean(0) - good.mean(0))       # the direction in which the two differ most clearly
    w /= np.linalg.norm(w)
    good_on_w, pale_on_w = good @ w, pale @ w
    good_middle, pale_middle = np.median(good_on_w), np.median(pale_on_w)
    good_width, pale_width = good_on_w.std(), pale_on_w.std()
    limit = good_middle + (pale_middle - good_middle) * (good_width * 1.3) / (good_width * 1.3 + pale_width)
    cal['colour'] = dict(w=w.tolist(), limit=float(limit), good=np.median(good, 0).tolist())
    gap = (pale_middle - good_middle) / (good_width + pale_width)
    say(f'Colour: line found. {np.mean(good_on_w < limit) * 100:.0f} % of the good looks and '
        f'{np.mean(pale_on_w > limit) * 100:.0f} % of the quaker looks are on the right side'
        + ('' if gap > 2 else '. The two are close together: check the light'))


def everything(machine, cal, say, ask, with_colour=True):
    """The whole calibration of a machine, in the order in which the steps need each other."""
    ask(questions.FILL_HOPPER)
    for step in (air, trays, view, timing):
        step(machine, cal, say)
    cal['machine'] = cal['pressure']                   # the puffs are timed for this air pressure
    if with_colour:
        ask(questions.RUN_EMPTY)
        colour(machine, cal, say, ask)
    return cal
