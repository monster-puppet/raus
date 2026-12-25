import sys, numpy as np, time, copy
from sorter.twin import Twin; from sorter import calibrate as C; from sorter.core import DEFAULT, Sorter
def one(seed, verbose=True, **k):
    tw = Twin(seed, **k); cal = copy.deepcopy(DEFAULT); say = (lambda m: print('   ', m)) if verbose else (lambda m: None)
    def ask(m):
        if 'GOOD' in m: tw.kind = 0; tw.empty = False
        elif 'QUAKERS' in m: tw.kind = 1; tw.empty = False
        elif 'Empty' in m: tw.empty = True; [None for _ in tw.frames(.6)]
    def score(c, sec=40):
        tw.kind = None; tw.empty = False; tw.out = []; s = Sorter(tw, c); C.run(tw, s, sec, s.flow); o = np.array([x[:3] for x in tw.out[60:]], float); q = o[:, 1] == 1; return f'quakers removed {int(o[q, 2].sum())}/{int(q.sum())}, good kept {int((~q).sum() - o[~q, 2].sum())}/{int((~q).sum())}, {len(o) / (o[-1, 0] - o[0, 0]):.0f} beans/s, shots {s.stat}'
    print('machine', seed, 'true delays', np.round(tw.lat * 1000, 1), 'tray resonance', np.round(tw.res, 1))
    before = copy.deepcopy(cal); 
    try: C.everything(tw, cal, say, ask)
    except C.Problem as e: print('    STOPPED:', e); return
    before['colour'] = cal['colour']; tw.p = 1.5; print('    before calibration:', score(before)); print('    after calibration: ', score(cal))
if __name__ == '__main__':
    t = time.time()
    for s in map(int, sys.argv[1].split(',')): one(s)
    if len(sys.argv) > 2: print('DEAD VALVE 2'); one(50, dead=(1,)); print('AIR LEAK'); one(51, leak=.2)
    print('sec', round(time.time() - t))
