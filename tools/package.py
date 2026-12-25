#!/usr/bin/env python3
"""Makes the update package. GitHub runs this for every version tag; tools/push.py uses it too.
python3 tools/package.py out_folder           package and signature (needs the secret key in RAUS_SIGNING_KEY)
python3 tools/package.py out_folder --check   only checks that everything is in order"""
import base64, datetime, hashlib, io, json, os, re, subprocess, sys, zipfile
TOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); PARTS = ('pi', 'pico', 'launch.py', 'pico_first.py', 'VERSION', 'START_HERE.txt', 'API.md', 'openapi.json'); NEEDS = ['aiohttp', 'cryptography', 'cv2', 'numpy']; SKIP = re.compile(r'(__pycache__|batches.*\.csv|calibration\.json|\.pyc$)')
def files():
    for p in PARTS:
        f = os.path.join(TOP, p)
        if os.path.isfile(f): yield p
        for d, _, n in sorted(os.walk(f)):
            for x in sorted(n):
                r = os.path.relpath(os.path.join(d, x), TOP).replace(os.sep, '/')
                if not SKIP.search(r): yield r
def pack(version=None):
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w', zipfile.ZIP_DEFLATED) as z:
        for r in files():
            with open(os.path.join(TOP, r), 'rb') as f: data = f.read()
            i = zipfile.ZipInfo(r, (2026, 1, 1, 0, 0, 0)); i.compress_type = zipfile.ZIP_DEFLATED; i.external_attr = 0o644 << 16; z.writestr(i, version.encode() if version and r == 'VERSION' else data)
    return b.getvalue()
def version():
    with open(os.path.join(TOP, 'VERSION'), encoding='utf-8') as f: return f.read().strip()
def notes(v):
    """the part of CHANGES.md about this version"""
    with open(os.path.join(TOP, 'CHANGES.md'), encoding='utf-8') as f: m = re.search(rf'^## {re.escape(v)}\s*\n(.*?)(?=^## |\Z)', f.read(), re.M | re.S)
    if not m or not m.group(1).strip(): sys.exit(f'CHANGES.md says nothing about version {v}.')
    return m.group(1).strip()
def installer():
    with open(os.path.join(TOP, 'install.sh'), 'rb') as f: b = f.read().replace(b'\r\n', b'\n')
    from raus.update import KEY
    if ("KEY='" + KEY + "'").encode() not in b: sys.exit('install.sh has another public key than pi/raus/update.py.')
    return b
def main():
    out = sys.argv[1]; v = version(); n = notes(v); tag = os.environ.get('GITHUB_REF_NAME')
    if not re.fullmatch(r'\d+\.\d+\.\d+', v): sys.exit('VERSION must look like 1.2.3')
    if tag and tag.startswith('v') and tag != 'v' + v: sys.exit(f'The tag is {tag}, but VERSION says {v}.')
    z = pack(); os.makedirs(out, exist_ok=True); print('version', v, len(z), 'bytes')
    if '--check' in sys.argv: return
    from cryptography.hazmat.primitives.asymmetric import ed25519
    m = json.dumps(dict(version=v, notes=n, date=datetime.date.today().isoformat(), file=f'raus-{v}.zip', size=len(z), sha256=hashlib.sha256(z).hexdigest(), needs=NEEDS), indent=1).encode(); k = ed25519.Ed25519PrivateKey.from_private_bytes(base64.b64decode(os.environ['RAUS_SIGNING_KEY'])); sig = base64.b64encode(k.sign(b'raus-update-v1\n' + m))
    sys.path.insert(0, os.path.join(TOP, 'pi')); from raus.update import signed
    if not signed(m, sig, os.environ.get('RAUS_UPDATE_KEY') or __import__('raus.update').update.KEY): sys.exit('This secret key does not belong to the public key in pi/raus/update.py.')
    for name, data in ((f'raus-{v}.zip', z), ('update.json', m), ('update.json.sig', sig), ('notes.md', n.encode()), ('install.sh', installer())):
        with open(os.path.join(out, name), 'wb') as f: f.write(data)
if __name__ == '__main__': main()
