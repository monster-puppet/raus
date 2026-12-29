"""Artificial pictures: does the finder see every bean, in the right place and colour? python tests/test_vision.py"""
import time

from helper import Checks

import cv2
import numpy as np

from sorter.vision import NOISE, Finder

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
ok.end()
