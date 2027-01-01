"""How tight the timing of a batch was.

The sorter notes two times here: how old a picture is when it decides with it, and how much
time is left at every decision. It only notes them. What it decides stays exactly the same.
"""

STEP = 0.0001                          # seconds: the times are counted in steps of a tenth of a millisecond
LOWEST, HIGHEST = -0.05, 0.25          # what lies outside is counted at the nearest end


def missing(gap, every):
    """How many pictures are missing between two pictures that are `gap` seconds apart, when one comes every `every` seconds."""
    return max(0, int(gap / every + 0.5) - 1)


TURN_EVERY = 36                        # pictures between two corrections: a camera follows only about 9 pictures later


def turn(after, every):
    """Two cameras take turns: how long the next pictures of the second one must last. All in microseconds.

    `after` is how long after a picture of the first camera its own one came, `every` how long a picture of the first
    lasts. A little too late: shorter pictures, but the chip can hardly do that. Otherwise longer ones, until it fits.
    """
    late = (after - every / 2) % every
    if late > 1500:
        late -= every
    return every + max(-45, round(-0.7 * late / TURN_EVERY))


class Times:
    """Many times, kept as counts: a long batch needs no more room than a short one."""

    def __init__(self):
        self.counts = [0] * (round((HIGHEST - LOWEST) / STEP) + 1)
        self.number = 0
        self.least = self.most = None

    def add(self, seconds):
        if not -1000 < seconds < 1000:                     # not a number, or endless: it must never stop the sorting
            return
        step = int((seconds - LOWEST) / STEP + 0.000001)       # a time that lies exactly on a step belongs to it
        self.counts[min(max(step, 0), len(self.counts) - 1)] += 1
        self.number += 1
        if self.least is None or seconds < self.least:
            self.least = seconds
        if self.most is None or seconds > self.most:
            self.most = seconds

    def below(self, share):
        """The time that this share of all times does not go above, in seconds. Half of them: share 0.5."""
        wanted = share * self.number
        seen = 0
        for step, count in enumerate(self.counts):
            seen += count
            if count and seen >= wanted:
                return min(max(LOWEST + step * STEP, self.least), self.most)       # never outside what was really measured


class Timing:
    """What one run of the sorter notes about its timing."""

    def __init__(self, hardware):
        self.age = Times()             # of every picture with beans, at the moment the sorter decides with it
        self.left = Times()            # at every decision: how long until the puff would have had to be sent
        self.hurried = 0               # decisions that could not wait until the bean had been seen enough
        self._lost = getattr(hardware, 'lost', None)       # only a real machine counts what it loses
        self._lost_before = None

    def picture(self, age, with_beans):
        if self._lost_before is None:                      # counted from the first picture that the sorter gets
            self._lost_before = self._lost() if self._lost else (0, 0)
        if with_beans:                                     # an empty picture has no bean that could be late
            self.age.add(age)

    def decision(self, time_left, seen_enough):
        self.left.add(time_left)
        if not seen_enough:
            self.hurried += 1

    def report(self, too_late):
        """The numbers of the batch, in ms. None if no bean was decided.

        age_ms: how old the pictures were. Half of them were at most this old, 99 of 100, and the oldest.
        left_ms: the time left at a decision. Half of them had at least this much, 99 of 100, and the least.
        too_late: puffs that the Pi did not send any more. late_at_pico: puffs that reached the Pico too late.
        """
        if not self.age.number or not self.left.number:
            return None
        ms = lambda seconds: round(float(seconds) * 1000, 1)
        lost = self._lost() if self._lost else (0, 0)
        skipped, late_at_pico = (max(0, now - before) for now, before in zip(lost, self._lost_before))
        return dict(
            pictures=self.age.number, age_ms=[ms(self.age.below(0.5)), ms(self.age.below(0.99)), ms(self.age.most)],
            decisions=self.left.number, left_ms=[ms(self.left.below(0.5)), ms(self.left.below(0.01)), ms(self.left.least)],
            hurried=self.hurried, skipped=skipped, too_late=too_late, late_at_pico=late_at_pico)
