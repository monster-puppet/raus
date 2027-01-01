"""Finds the beans in one camera picture: the beans are lit in front of a black background."""
import cv2
import numpy as np

from .geometry import WIDTH

SIZES = ((384, 216), (576, 324), (768, 432))               # the pictures the owner can choose: small ones are faster. The first is the usual one
# Pictures per second of each camera, for the owner to choose, and how the chip makes them. The first is the usual one.
# For 120 the chip only reads its middle: two thirds of the width and of the height.
FRAME_RATES = {120: (1536, 864), 56: (2304, 1296)}
MIN_AREA, MAX_AREA = 100, 6000         # pixels of the largest pictures: anything smaller is dust, anything larger is no bean
NOISE = 14                             # so much brighter than the empty picture, of 255, counts as lit

cv2.setNumThreads(1)                   # every camera has its own thread already


class Finder:
    """Knows the empty picture of one camera, and finds what is new in the next one.

    It works with every size of picture. Positions are given in full pixels of the chip, sizes of beans in pixels
    of the largest pictures: so nobody else has to know how large the pictures are.
    """

    def __init__(self, size=SIZES[-1], exact=True):
        self.exact = exact                                 # the colour from every pixel of a bean, or only from some
        self.scale = WIDTH / size[0]                       # full pixels for each pixel of the picture
        self._share = (2 / self.scale) ** 2                # so many pixels are left of one pixel of the largest pictures
        self.background = None
        self.keep = None
        self._kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))

    def learn(self, frames):
        """Pictures of the empty machine. The LED strips and their reflections are masked out."""
        empty = np.median(np.stack(frames), 0).astype(np.uint8)
        # A bean must be clearly brighter than the empty picture, in at least one colour. The margin is written
        # out for each colour: older versions of OpenCV add a single number to the first colour only.
        self.background = cv2.add(empty, (NOISE, NOISE, NOISE, 0))
        lit = (empty.max(2) > 90).astype(np.uint8)
        self.keep = np.where(cv2.dilate(lit, np.ones((int(18 / self.scale) | 1,) * 2)) == 0, 255, 0).astype(np.uint8)

    def __call__(self, frame):
        """All beans in one picture (RGB): a list of (x, y, [L, a, b], size in pixels)."""
        mask = self._brighter_than_empty(frame)
        left, top, width, height = self._box(mask)
        if not width:
            return []
        # Most of the picture is black. Only the part where something is gets looked at closely.
        mask = mask[top:top + height, left:left + width]
        frame = frame[top:top + height, left:left + width]
        count, labels, stats, centres = cv2.connectedComponentsWithStats(mask, connectivity=8, ltype=cv2.CV_16U)
        beans = []
        scale, middle = self.scale, (self.scale - 1) / 2
        for i in range(1, count):
            x, y, w, h, area = (int(v) for v in stats[i])
            if not MIN_AREA * self._share <= area <= MAX_AREA * self._share:
                continue
            shape = (labels[y:y + h, x:x + w] == i).astype(np.uint8)
            colour = self._colour(frame[y:y + h, x:x + w], shape)
            two = self._two_beans(shape, w, h, area)
            if two:
                corner_x, corner_y = x + left, y + top
                found = [(mx + corner_x, my + corner_y, area / 2) for mx, my in two]
            else:
                # the middle of all its pixels, counted in the whole picture and not only in the part
                found = [((round(centres[i][0] * area) + area * left) / area,
                          (round(centres[i][1] * area) + area * top) / area, area)]
            for mx, my, size in found:
                beans.append((float(mx * scale + middle), float(my * scale + middle), list(colour), float(size / self._share)))
        return beans

    def _brighter_than_empty(self, frame):
        difference = cv2.subtract(frame, self.background)
        r, g, b = cv2.split(difference)
        brightest = cv2.max(cv2.max(r, g), b)
        mask = cv2.bitwise_and(cv2.threshold(brightest, 0, 255, cv2.THRESH_BINARY)[1], self.keep)
        return cv2.erode(mask, self._kernel)

    @staticmethod
    def _box(mask):
        """The smallest box around everything that is lit: (left, top, width, height).

        It begins at even numbers. The search for connected pixels walks through a picture in steps of two,
        and this way it takes the same steps as in the whole picture and finds the beans in the same order.
        """
        left, top, width, height = cv2.boundingRect(mask)
        return left - left % 2, top - top % 2, width + left % 2, height + top % 2

    def _colour(self, pixels, shape):
        """L, a, b of a bean: the middle of its inner pixels. The rim is left out when enough remains.

        This is most of the work on a picture with many beans. When it does not have to be exact, only every
        second pixel in both directions of a large bean is looked at: faster, but the colour is a little off.
        """
        core = cv2.erode(shape, self._kernel, iterations=round(4 / self.scale))
        count = cv2.countNonZero(core)
        if count <= 30 * self._share:
            core, count = shape, cv2.countNonZero(shape)
        if count >= 100 and not self.exact:
            pixels, core = pixels[::2, ::2], core[::2, ::2]
        inner = pixels[core > 0]
        low, high = (len(inner) - 1) // 2, len(inner) // 2
        inner.partition((low, high), 0)                    # much faster than np.median, with the same result
        rgb = ((inner[low].astype(np.uint16) + inner[high]) // 2).astype(np.uint8)
        lab = cv2.cvtColor(rgb[None, None], cv2.COLOR_RGB2LAB)[0, 0].astype(float)
        return [lab[0] / 2.55, lab[1] - 128, lab[2] - 128]

    def _two_beans(self, shape, w, h, area):
        """Perhaps two beans that touch: then the two middles, measured inside this shape. Otherwise None."""
        if not (max(w, h) > 1.6 * min(w, h) or area < 0.62 * w * h):
            return None
        distance = cv2.distanceTransform(shape, cv2.DIST_L2, 3)
        thick = (distance > 0.7 * distance.max()).astype(np.uint8)
        count, _, stats, centres = cv2.connectedComponentsWithStats(thick)
        if count == 3 and min(stats[1:, 4]) > 6 * self._share:
            return [(centres[j][0], centres[j][1]) for j in (1, 2)]
        return None
