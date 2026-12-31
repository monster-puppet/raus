#!/usr/bin/env python3
"""Makes the update package. GitHub runs this for every version tag; tools/push.py and the website use it too.

python3 tools/package.py out_folder           package and signature (needs the secret key in RAUS_SIGNING_KEY)
python3 tools/package.py out_folder --check   only checks that everything is in order
python3 tools/package.py out_folder --pinned https://example.org
                                              for a website: the package and an installer that installs exactly
                                              this package from that address. Needs no key: the installer knows
                                              the fingerprint of the package
"""
import base64
import datetime
import hashlib
import io
import json
import os
import re
import sys
import zipfile

TOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARTS = ('pi', 'pico', 'tests', 'launch.py', 'pico_first.py', 'VERSION', 'CHANGES.md', 'START_HERE.txt', 'API.md', 'DATA.md', 'openapi.json')
NEEDS = ['aiohttp', 'cryptography', 'cv2', 'numpy']       # what the software needs on the Pi, for the machine to check before it installs
SKIP = re.compile(r'(__pycache__|batches.*\.csv|calibration\.json|\.pyc$)')        # what belongs to one machine, not to the software
SAME_DAY = (2026, 1, 1, 0, 0, 0)                           # every file gets this date: the same files give the same package
TEXT = ('.py', '.json', '.md', '.txt', '.html', '.css', '.js', '.sh', 'VERSION')


def files():
    """Every file of the package, as its path from the top folder."""
    for part in PARTS:
        path = os.path.join(TOP, part)
        if os.path.isfile(path):
            yield part
        for folder, _, names in sorted(os.walk(path)):
            for name in sorted(names):
                file = os.path.relpath(os.path.join(folder, name), TOP).replace(os.sep, '/')
                if not SKIP.search(file):
                    yield file


def pack(version=None):
    """The package as bytes. `version` replaces what the file VERSION says: for versions that are only tried out."""
    package = io.BytesIO()
    with zipfile.ZipFile(package, 'w', zipfile.ZIP_DEFLATED) as archive:
        for file in files():
            with open(os.path.join(TOP, file), 'rb') as f:
                data = f.read()
            if file.endswith(TEXT):
                data = data.replace(b'\r\n', b'\n')        # a Windows PC may keep text with other line ends than GitHub does
            entry = zipfile.ZipInfo(file, SAME_DAY)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.create_system = 3                        # the next line means the same on every PC that makes the package
            entry.external_attr = 0o644 << 16
            archive.writestr(entry, version.encode() if version and file == 'VERSION' else data)
    return package.getvalue()


def version():
    with open(os.path.join(TOP, 'VERSION'), encoding='utf-8') as f:
        return f.read().strip()


def notes(version):
    """The part of CHANGES.md about this version."""
    with open(os.path.join(TOP, 'CHANGES.md'), encoding='utf-8') as f:
        about = re.search(rf'^## {re.escape(version)}\s*\n(.*?)(?=^## |\Z)', f.read(), re.M | re.S)
    if not about or not about.group(1).strip():
        sys.exit(f'CHANGES.md says nothing about version {version}.')
    return about.group(1).strip()


def public_key():
    """The public half of the signing key, as the machines know it."""
    with open(os.path.join(TOP, 'pi', 'raus', 'update.py'), encoding='utf-8') as f:
        found = re.findall(r"^KEY = '([^']+)'", f.read(), re.M)
    if len(found) != 1:
        sys.exit('pi/raus/update.py must have exactly one line KEY = ...')
    return found[0]


def installer(home=None, package=None):
    """install.sh as it is published.

    Normally it installs the newest signed release. With `home` (an address) and `package`
    (file name, bytes) it installs exactly that package from there, checked by its fingerprint.
    """
    with open(os.path.join(TOP, 'install.sh'), 'rb') as f:
        script = f.read().replace(b'\r\n', b'\n').decode()
    if "KEY='" + public_key() + "'" not in script:
        sys.exit('install.sh has another public key than pi/raus/update.py.')
    if package:
        name, data = package
        home = home.rstrip('/')
        script = fill(script, '#   curl -fsSL ', f'#   curl -fsSL {home}/install.sh | bash')
        script = fill(script, 'HOME_URL=', f'HOME_URL="${{RAUS_URL:-{home}}}"')
        script = fill(script, "PACKAGE=''", f"PACKAGE='{name}'")
        script = fill(script, "PACKAGE_SIZE=''", f"PACKAGE_SIZE='{len(data)}'")
        script = fill(script, "PACKAGE_SHA=''", f"PACKAGE_SHA='{hashlib.sha256(data).hexdigest()}'")
    return script.encode()


def fill(script, start, line):
    """Replaces the one line of install.sh that begins like this."""
    lines = script.split('\n')
    found = [i for i, old in enumerate(lines) if old.startswith(start)]
    if len(found) != 1:
        sys.exit(f'install.sh must have exactly one line that begins with {start}')
    lines[found[0]] = line
    return '\n'.join(lines)


def write(folder, files):
    os.makedirs(folder, exist_ok=True)
    for name, data in files.items():
        with open(os.path.join(folder, name), 'wb') as f:
            f.write(data)


def main():
    out = sys.argv[1]
    new = version()
    about = notes(new)
    tag = os.environ.get('GITHUB_REF_NAME')
    if not re.fullmatch(r'\d+\.\d+\.\d+', new):
        sys.exit('VERSION must look like 1.2.3')
    if tag and tag.startswith('v') and tag != 'v' + new:
        sys.exit(f'The tag is {tag}, but VERSION says {new}.')
    package = pack()
    name = f'raus-{new}.zip'
    installer()                                            # stops here if the installer has another key
    print('version', new, len(package), 'bytes')
    if '--check' in sys.argv:
        os.makedirs(out, exist_ok=True)
        return
    if '--pinned' in sys.argv:
        home = (sys.argv[sys.argv.index('--pinned') + 1:] or [''])[0]
        if not re.fullmatch(r'https?://[A-Za-z0-9.:/_-]+', home):      # it becomes a line of the installer
            sys.exit('After --pinned comes the address of the website, for example https://example.org')
        write(out, {name: package, 'install.sh': installer(home, (name, package))})
        return

    from cryptography.hazmat.primitives.asymmetric import ed25519
    manifest = json.dumps(dict(version=new, notes=about, date=datetime.date.today().isoformat(), file=name, size=len(package),
                               sha256=hashlib.sha256(package).hexdigest(), needs=NEEDS), indent=1).encode()
    key = ed25519.Ed25519PrivateKey.from_private_bytes(base64.b64decode(os.environ['RAUS_SIGNING_KEY']))
    signature = base64.b64encode(key.sign(b'raus-update-v1\n' + manifest))
    sys.path.insert(0, os.path.join(TOP, 'pi'))
    from raus.update import signed
    if not signed(manifest, signature, os.environ.get('RAUS_UPDATE_KEY') or public_key()):
        sys.exit('This secret key does not belong to the public key in pi/raus/update.py.')
    write(out, {name: package, 'update.json': manifest, 'update.json.sig': signature, 'notes.md': about.encode(),
                'install.sh': installer()})


if __name__ == '__main__':
    main()
