"""Artificial pictures: does the finder see every bean, in the right place and colour? python tests/test_vision.py"""
import time

from helper import Checks

import cv2
import numpy as np

from sorter.pictures import cut
from sorter.vision import NOISE, SIZES, Finder

ok = Checks()
random = np.random.default_rng(3)
WIDTH, HEIGHT = 1536, 864              # what the lens sees; the chip delivers half of it


def empty_machine():
    """Black, with the two LED strips at the sides."""
    picture = np.full((HEIGHT, WIDTH, 3), 9, np.float32)
    picture[:, 20:75] = 235
    picture[:, 1400:1470] = 225
    return picture


def from_the_chip(picture):
    """With the noise of the chip, at half size."""
    noisy = np.clip(picture + random.normal(0, 3.5, picture.shape), 0, 255).astype(np.uint8)
    return cv2.resize(noisy, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)


def with_beans():
    """One picture with 1 to 5 beans. Returns it and where they are: [(x, y, is a quaker)]."""
    picture = empty_machine()
    beans = []
    for _ in range(random.integers(1, 6)):
        x, y = random.uniform(140, 1330), random.uniform(70, HEIGHT - 70)
        if any(abs(x - other[0]) < 130 and abs(y - other[1]) < 130 for other in beans):
            continue
        quaker = random.random() < 0.3
        colour = np.array((196, 150, 92) if quaker else (96, 62, 40), np.float32) * random.uniform(0.88, 1.12)
        long, short = random.uniform(38, 58), random.uniform(28, 42)
        angle = random.uniform(0, 180)
        shape = np.zeros((HEIGHT, WIDTH), np.uint8)
        cv2.ellipse(shape, (int(x), int(y)), (int(long), int(short)), angle, 0, 360, 1, -1)
        rows, columns = np.nonzero(shape)
        shade = 0.75 + 0.35 * (1 - ((columns - x) ** 2 + (rows - y) ** 2) / long ** 2).clip(0, 1)      # brighter in the middle
        picture[rows, columns] = colour * shade[:, None]
        cv2.line(picture, (int(x - 25), int(y)), (int(x + 25), int(y)), (colour * 0.5).tolist(), 5)    # the crease of the bean
        beans.append((int(x), int(y), quaker))
    return from_the_chip(cv2.GaussianBlur(picture, (5, 5), 1.2)), beans


# ---- every bean, in the right place and colour
finder = Finder()
empty = [from_the_chip(empty_machine()) for _ in range(9)]
finder.learn(empty)
middle = np.median(np.stack(empty), 0).astype(np.uint8)
ok('a bean must be brighter than the empty picture in a colour, whichever it is',
   np.array_equal(finder.background, np.minimum(middle.astype(int) + NOISE, 255).astype(np.uint8)))

beans = missed = false = 0
off, brightness, seconds = [], [], []
for _ in range(150):
    picture, truth = with_beans()
    began = time.perf_counter()
    found = finder(picture)
    seconds.append(time.perf_counter() - began)
    used = set()
    for x, y, quaker in truth:
        beans += 1
        nearest = min(((np.hypot(fx - x, fy - y), i) for i, (fx, fy, _, _) in enumerate(found)), default=(99, None))
        if nearest[0] > 12:
            missed += 1
            continue
        used.add(nearest[1])
        off.append(nearest[0])
        brightness.append((quaker, found[nearest[1]][2][0]))
    false += len(found) - len(used)
good = [light for quaker, light in brightness if not quaker]
pale = [light for quaker, light in brightness if quaker]
print(f'    {beans} beans, missed {missed}, false {false}, place error {np.median(off):.1f} px, brightness good '
      f'{np.mean(good):.0f}+-{np.std(good):.0f}, quaker {np.mean(pale):.0f}+-{np.std(pale):.0f}, {1000 * np.median(seconds):.1f} ms per picture')
ok('sees every bean', beans == 400 and missed == 0, (beans, missed))
ok('and nothing that is no bean', false == 0, false)
ok('in the right place, to a pixel', np.median(off) < 1 and max(off) < 4, (np.median(off), max(off)))
ok('quakers are clearly paler than good beans', min(pale) - max(good) > 15, (max(good), min(pale)))
ok('positions and sizes are plain numbers', all(type(value) is float for x, y, _, size in found for value in (x, y, size)))


# ---- only the lit part of a picture is looked at closely: that must change nothing
class WholePicture(Finder):
    """Looks at the whole picture, as the software did up to version 1.9."""

    @staticmethod
    def _box(mask):
        return (0, 0, mask.shape[1], mask.shape[0]) if cv2.countNonZero(mask) else (0, 0, 0, 0)


whole = WholePicture()
whole.background, whole.keep = finder.background, finder.keep
HALF_WIDTH, HALF_HEIGHT = WIDTH // 2, HEIGHT // 2
different = with_bean = without = 0
for number in range(1200):
    picture = np.clip(9 + random.normal(0, 3.5, (HALF_HEIGHT, HALF_WIDTH, 3)), 0, 255).astype(np.uint8)
    picture[:, 10:37] = 235
    picture[:, 700:735] = 225
    for _ in range(int(random.integers(0, 7)) if number % 9 else 0):
        x, y = int(random.integers(-20, HALF_WIDTH + 20)), int(random.integers(-20, HALF_HEIGHT + 20))       # also over the edge
        colour = tuple(int(value) for value in random.integers(40, 230, 3))
        kind = random.integers(0, 5)
        if kind == 0:                                      # dust
            cv2.circle(picture, (x, y), int(random.integers(1, 5)), colour, -1)
        elif kind == 1:                                    # two beans that touch
            distance, angle = int(random.integers(14, 30)), random.uniform(0, 6.28)
            cv2.circle(picture, (x, y), 13, colour, -1)
            cv2.circle(picture, (int(x + distance * np.cos(angle)), int(y + distance * np.sin(angle))), 13, colour, -1)
        elif kind == 2:                                    # too large for a bean
            cv2.rectangle(picture, (x, y), (x + int(random.integers(60, 200)), y + int(random.integers(60, 200))), colour, -1)
        else:
            cv2.ellipse(picture, (x, y), (int(random.integers(8, 30)), int(random.integers(6, 22))), float(random.uniform(0, 180)),
                        0, 360, colour, -1)
    if number % 50 == 7:                                   # one single bright pixel
        picture[int(random.integers(0, HALF_HEIGHT)), int(random.integers(40, 690))] = (255, 255, 255)
    found = finder(picture)
    different += found != whole(picture)
    with_bean += bool(found)
    without += not found
ok(f'the same beans as in the whole picture, to the last digit ({with_bean} pictures with beans, {without} without)',
   different == 0 and with_bean > 600 and without > 100, (different, with_bean, without))
# ---- the drop test: one bean at a time, on a machine that is not calibrated
from sorter.drop import Drop, report, whole_fall


def fall(times, drops, t0, cams='AB', speed=19000.0, along=True):
    """A bean falls past the cameras. Returns what the drop test tells about it."""
    told = []
    for i in range(times + 20):
        for cam in 'AB':
            t = t0 + i / 120 + (0.004 if cam == 'B' else 0)
            way = 100 + speed * i / 120
            bean = [((way, 400.0) if along else (400.0, way)) + ([30.0, 10.0, 15.0], 900.0)] if i < times and cam in cams else []
            seen = drops.picture(cam, t, bean)
            if seen:
                told.append(report(seen))
    return told


drops = Drop()
told = fall(8, drops, 10.0)
ok('drop test: one bean gives one result, seen in every picture, with its colour and speed', len(told) == 1 and told[0]['good']
   and all(told[0][cam]['pictures'] == 8 and told[0][cam]['light'] == 30.0 and told[0][cam]['along'] and abs(told[0][cam]['speed'] - 1.8) < 0.1 for cam in 'AB'), told)
told = fall(8, drops, 20.0, cams='B')
ok('a camera that does not see it is named', len(told) == 1 and told[0]['A'] is None and not told[0]['good'], told)
told = fall(8, drops, 30.0, along=False)
ok('a camera that is turned the wrong way is noticed', len(told) == 1 and told[0]['A']['along'] is False, told)
ok('a speck in a single picture is no bean', fall(1, drops, 40.0, cams='A') == [])
ok('a hand that stays in view is no bean either, and the next bean counts again',
   fall(300, drops, 50.0, speed=1.0) == [] and len(fall(8, drops, 60.0)) == 1)
one, two = np.zeros((4, 4, 3), np.uint8), np.zeros((4, 4, 3), np.uint8)
one[0], two[3] = 90, 120
ok('the whole fall is in one picture, and the pictures stay as they were', whole_fall([one, two])[:, 0, 0].tolist() == [90, 0, 0, 120] and not one[3].any())

# ---- smaller pictures: the same beans in the same places
largest = np.full((HEIGHT // 2, WIDTH // 2, 3), 9, np.uint8)
places = [(200, 120, 0), (400, 300, 40), (620, 200, 90)]
for x, y, turned in places:
    cv2.ellipse(largest, (x, y), (29, 20), turned, 0, 360, (110, 80, 60), -1)
told = {}
for size in SIZES:
    small = Finder(size)
    small.learn([np.full((size[1], size[0], 3), 9, np.uint8)] * 3)
    picture = cv2.resize(largest, size, interpolation=cv2.INTER_AREA)
    told[size] = sorted(small(picture))
    ok(f'{size[0]} x {size[1]}: every bean in its place, with its colour and size', len(told[size]) == 3 and all(
        abs(bean[0] - 2 * x) < 3 and abs(bean[1] - 2 * y) < 3 and np.abs(np.subtract(bean[2], told[size][0][2])).max() < 1
        and abs(bean[3] / (np.pi * 29 * 20) - 1) < 0.25 for bean, (x, y, _) in zip(told[size], places)), told[size])
    photo = cut(picture, *told[size][0][:2])
    ok('its photo is always as large, with the bean in the middle', photo.shape == (64, 64, 3) and photo[32, 32, 0] > 90 and photo[2, 2, 0] < 20)

# ---- the colour: exactly the middle of the inner pixels, or nearly, and faster
rng = np.random.default_rng(3)
spotted = np.full((216, 384, 3), 9, np.uint8)
bean = np.zeros((216, 384), np.uint8)
cv2.ellipse(bean, (200, 100), (17, 12), 30, 0, 360, 1, -1)
spotted[bean > 0] = np.clip(rng.normal((110, 80, 60), 12, (int(bean.sum()), 3)), 30, 255)
answers = {}
for exact in (True, False):
    small = Finder(SIZES[0], exact)
    small.learn([np.full((216, 384, 3), 9, np.uint8)] * 3)
    answers[exact] = small(spotted)[0]
    if exact:
        shape = cv2.erode((spotted.max(2) > 9 + NOISE).astype(np.uint8), np.ones((3, 3), np.uint8))      # the finder takes off one pixel
        core = cv2.erode(shape, np.ones((3, 3), np.uint8), iterations=round(4 / small.scale))
        rgb = np.median(spotted[core > 0], 0).astype(np.uint8)
        lab = cv2.cvtColor(rgb[None, None], cv2.COLOR_RGB2LAB)[0, 0].astype(float)
        ok('exact: the median of every inner pixel', np.allclose(answers[True][2], [lab[0] / 2.55, lab[1] - 128, lab[2] - 128]), (answers[True], lab))
ok('fast: the same bean in the same place, with nearly the same colour', answers[True][:2] == answers[False][:2] and answers[True][3] == answers[False][3]
   and np.linalg.norm(np.subtract(answers[True][2], answers[False][2])) < 5, answers)
ok.end()
