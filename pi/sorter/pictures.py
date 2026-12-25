"""Saves a small picture of every bean that was blown out. Never in the way of the sorting: if it cannot keep up, it skips pictures."""
import os, json, queue, threading, cv2
class Pictures:
    def __init__(s, folder, most=6000):
        s.dir = folder; s.q = queue.Queue(300); s.saved = s.missing = s.n = 0; s.most = most; os.makedirs(folder, exist_ok=True); s.th = threading.Thread(target=s._work, daemon=True); s.th.start()
    def put(s, cuts, at):
        """cuts: list of (camera, a function or a picture in RGB, [L, a, b])"""
        s.n += 1
        for cam, pic, lab in cuts:
            try:
                if s.saved > s.most: raise queue.Full
                s.q.put_nowait((s.n, cam, pic, lab, at))
            except queue.Full: s.missing += 1
    def _work(s):
        try: os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 15)          # Linux: this thread only gets what is left over
        except Exception: pass
        with open(os.path.join(s.dir, 'list.jsonl'), 'a', encoding='utf-8') as f:
            while True:
                x = s.q.get()
                if x is None: return
                n, cam, pic, lab, at = x
                try:
                    a = pic() if callable(pic) else pic; name = f'{n:05d}{cam}'; ok, j = cv2.imencode('.jpg', cv2.cvtColor(a, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 88])
                    with open(os.path.join(s.dir, name + '.jpg'), 'wb') as g: g.write(j.tobytes())
                    f.write(json.dumps(dict(id=name, bean=n, camera=cam, at=round(at, 2), colour=[round(float(v), 1) for v in lab])) + '\n'); s.saved += 1
                except Exception: s.missing += 1
    def close(s):
        try: s.q.put(None, timeout=5)
        except queue.Full: pass
        s.th.join(20)
R = 32
def cut(a, x, y):
    """64 x 64 pixels around a bean"""
    import numpy as np
    h, w = a.shape[:2]; x = int(min(max(x, R), w - R)); y = int(min(max(y, R), h - R)); return np.array(a[y - R:y + R, x - R:x + R])
def find(ring, t, lab):
    """the picture taken at time t, and the bean with this colour in it"""
    for q in list(ring):
        if q[0] == t:
            for d in q[2]:
                if all(abs(u - v) < 1e-9 for u, v in zip(d[2], lab)): return q[1], d
    return None
def newest(k):
    """the last look of each camera at a bean: (camera, time, colour)"""
    return [(c, k.t[i], k.lab[i]) for c in 'AB' if c in k.cam for i in [len(k.cam) - 1 - k.cam[::-1].index(c)]]
