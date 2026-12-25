"""Checks every message from outside before anything is done with it."""
import math, re, json, datetime
class No(Exception):
    """a refusal with a code for programs and a sentence for people"""
    def __init__(s, status, code, text): super().__init__(text); s.status, s.code, s.text = status, code, text
    def body(s): return dict(error=dict(code=s.code, message=s.text))
def text(v, name, most, empty=True):
    if not isinstance(v, str): raise No(400, 'invalid', f'{name} must be text.')
    v = re.sub(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]', ' ', v).strip()
    if len(v) > most: raise No(400, 'invalid', f'{name} is too long, at most {most} characters.')
    if not v and not empty: raise No(400, 'invalid', f'{name} is missing.')
    return v
def fields(b, allowed, needed=()):
    if not isinstance(b, dict): raise No(400, 'invalid', 'Send a JSON object.')
    for k in b:
        if k not in allowed: raise No(400, 'invalid', f'Unknown field: {str(k)[:40]}')       # a typing error in a setting must not be ignored
    for k in needed:
        if b.get(k) is None: raise No(400, 'invalid', f'{k} is missing.')
def command_id(v):
    if not isinstance(v, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,64}', v): raise No(400, 'invalid', 'id must be 8 to 64 letters, digits, - or _, and new for every command.')
    return v
def settings(v, limits, whole=False):
    fields(v, limits, limits if whole else ()); out = {}
    for k, x in v.items():
        a, b = limits[k]
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x): raise No(400, 'invalid', f'{k} must be a number.')
        if not a <= x <= b: raise No(400, 'out_of_range', f'{k} must be between {a:g} and {b:g}.')
        out[k] = float(x)
    return out
def extra(b):
    """external_ref and metadata: the machine only keeps them and gives them back"""
    m = b.get('metadata'); ref = b.get('external_ref')
    if m is not None and (not isinstance(m, dict) or len(json.dumps(m)) > 2048): raise No(400, 'invalid', 'metadata must be an object of at most 2 kB.')
    return text(ref, 'external_ref', 200) if ref is not None else None, m
def when(v):
    try:
        t = datetime.datetime.fromisoformat(str(v).replace('Z', '+00:00'))
        if t.tzinfo is None: raise ValueError
        return t.timestamp()
    except ValueError: raise No(400, 'invalid', 'expires_at must be a time like 2026-12-25T10:15:30Z.')
def iso(t): return None if t is None else datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
class Bucket:
    """not more than so many messages per second"""
    def __init__(s, rate, burst): s.rate, s.burst = rate, burst; s.n, s.t = {}, {}
    def ok(s, who, now):
        if len(s.n) > 5000: s.n.clear(); s.t.clear()
        n = min(s.burst, s.n.get(who, s.burst) + (now - s.t.get(who, now)) * s.rate); s.t[who] = now; s.n[who] = max(0, n - 1); return n >= 1
