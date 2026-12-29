"""Checks every message from outside before anything is done with it."""
import datetime
import json
import math
import re

from .keys import RIGHTS

# control characters, and the invisible ones that turn the direction of writing around
UNSEEN = re.compile(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]')


def named(value):
    """What a wish names a row of the database with: a text or a number. Anything else names nothing."""
    return value if isinstance(value, (str, int, float)) else None


class No(Exception):
    """A refusal, with a code for programs and a sentence for people."""

    def __init__(self, status, code, text):
        super().__init__(text)
        self.status, self.code, self.text = status, code, text

    def body(self):
        return dict(error=dict(code=self.code, message=self.text))


async def body(request):
    """The JSON object that came with a request. NaN and Infinity are not JSON: they become None."""
    if request.content_type != 'application/json':
        raise No(415, 'invalid', 'Send JSON.')
    try:
        data = json.loads(await request.text() or '{}', parse_constant=lambda name: None)
    except (ValueError, RecursionError):
        raise No(400, 'invalid', 'This is not JSON.')
    if not isinstance(data, dict):
        raise No(400, 'invalid', 'Send a JSON object.')
    return data


def text(value, name, most, empty=True):
    """A piece of text of at most so many characters, without anything invisible in it."""
    if not isinstance(value, str):
        raise No(400, 'invalid', f'{name} must be text.')
    value = UNSEEN.sub(' ', value).strip()
    if len(value) > most:
        raise No(400, 'invalid', f'{name} is too long, at most {most} characters.')
    if not value and not empty:
        raise No(400, 'invalid', f'{name} is missing.')
    return value


def fields(body, allowed, needed=()):
    """Only known fields, and all that are needed. A typing error in a setting must not be ignored."""
    if not isinstance(body, dict):
        raise No(400, 'invalid', 'Send a JSON object.')
    for key in body:
        if key not in allowed:
            raise No(400, 'invalid', f'Unknown field: {str(key)[:40]}')
    for key in needed:
        if body.get(key) is None:
            raise No(400, 'invalid', f'{key} is missing.')


def known_rights(rights):
    """A list of rights from outside, as a set. Refuses anything that is not a right."""
    if not isinstance(rights, list) or any(not isinstance(right, str) or right not in RIGHTS for right in rights):
        raise No(400, 'invalid', 'Unknown right.')
    return set(rights)


def command_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,64}', value):
        raise No(400, 'invalid', 'id must be 8 to 64 letters, digits, - or _, and new for every command.')
    return value


def settings(values, limits):
    """Settings for sorting: only the known ones, as numbers within their limits."""
    fields(values, limits)
    checked = {}
    for key, value in values.items():
        low, high = limits[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise No(400, 'invalid', f'{key} must be a number.')
        if not low <= value <= high:
            raise No(400, 'out_of_range', f'{key} must be between {low:g} and {high:g}.')
        checked[key] = float(value)
    return checked


def extra(body):
    """external_ref and metadata: the machine only keeps them and gives them back. Returns both."""
    metadata, ref = body.get('metadata'), body.get('external_ref')
    if metadata is not None and (not isinstance(metadata, dict) or len(json.dumps(metadata)) > 2048):
        raise No(400, 'invalid', 'metadata must be an object of at most 2 kB.')
    return (text(ref, 'external_ref', 200) if ref is not None else None), metadata


def when(value):
    """A time with its time zone, as seconds."""
    try:
        moment = datetime.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if moment.tzinfo is None:
            raise ValueError
        return moment.timestamp()
    except ValueError:
        raise No(400, 'invalid', 'expires_at must be a time like 2026-12-25T10:15:30Z.')


def iso(seconds):
    """Seconds as a time that every program can read: 2026-12-25T10:15:30.000Z."""
    if seconds is None:
        return None
    moment = datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc)
    return moment.isoformat(timespec='milliseconds').replace('+00:00', 'Z')


class Bucket:
    """Not more than so many messages per second from one sender, after a first handful."""

    def __init__(self, rate, burst):
        self.rate, self.burst = rate, burst
        self.left, self.last = {}, {}

    def ok(self, who, now):
        if len(self.left) > 5000:                          # never grows without end
            self.left.clear()
            self.last.clear()
        left = min(self.burst, self.left.get(who, self.burst) + (now - self.last.get(who, now)) * self.rate)
        self.last[who] = now
        self.left[who] = max(0, left - 1)
        return left >= 1
