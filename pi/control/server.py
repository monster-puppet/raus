"""The control page and its requests.

It only listens inside the Pi itself: the touchscreen uses it directly. Phones and other
services come in through the connection program (api.py), which checks who they are.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import system
from where import ADMIN, PAGE_FOLDER, PORT

from .control import WHY

JOBS = ('sort', 'calibrate', 'colour', 'teach', 'trays', 'check', 'drop')
WISHES = ('stop', 'answer', 'settings', 'trays', 'profile', 'setup', 'power', 'prefs', 'screen', 'net', 'taught', 'choose', 'pretend',
          'collected', 'checked', 'test', 'used')
LONGEST_WISH = 4000                    # bytes
PAGE_FILE = re.compile(r'[a-z0-9_-]+\.(css|js)')
KINDS = dict(css='text/css; charset=utf-8', js='text/javascript; charset=utf-8')


def pass_on(method, path, body=None):
    """The Connections part of the page belongs to the connection program. Returns (answer, status)."""
    request = urllib.request.Request(f'http://127.0.0.1:{ADMIN}{path}', data=body, method=method,
                                     headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            return answer.read(), answer.status
    except urllib.error.HTTPError as error:
        return error.read(), error.code
    except OSError:
        return json.dumps(dict(error='The connection program is not running.', off=True)).encode(), 503


class Unknown(Exception):
    """This address does not exist here."""


def read_file(folder, name):
    with open(os.path.join(folder, name), 'rb') as f:
        return f.read()


class Page(BaseHTTPRequestHandler):
    control = None                     # the one Control of this program
    protocol_version = 'HTTP/1.1'      # the page asks often: it keeps its connection

    def log_message(self, *args):
        pass

    def out(self, body, kind='application/json', code=200):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def here(self):
        """Only this machine itself may ask, and no website that pretends to be it."""
        host = (self.headers.get('Host') or '').rsplit(':', 1)[0].lower()
        if host in ('localhost', '127.0.0.1'):
            return True
        return self.control.virtual and host.endswith('.ts.net')       # the pretend machine may also be shown over Tailscale

    # ---- what the page reads
    def do_GET(self):
        if not self.here():
            return self.out(dict(error='not here'), code=403)
        control = self.control
        path = self.path.split('?')[0]
        if path == '/':
            return self.out(read_file(PAGE_FOLDER, 'index.html'), 'text/html; charset=utf-8')
        if path == '/state':
            return self.out(control.show())
        if path == '/history':
            return self.out(control.history())
        if path == '/collected':
            return self.out(control.collected.show())
        if path.startswith('/collected/') and path.endswith('.zip'):
            return self.packed(path[11:-4])
        if path == '/results':
            try:
                after = int(self.path.partition('after=')[2] or 0)
            except ValueError:
                return self.out(dict(error='after must be a number'), code=400)
            return self.out(control.records.all(after))
        if path.startswith('/link/'):
            body, code = pass_on('GET', path)
            return self.out(body, 'image/png' if path.endswith('.png') and code == 200 else 'application/json', code=code)
        if path.startswith('/page/') and PAGE_FILE.fullmatch(path[6:]) and os.path.exists(os.path.join(PAGE_FOLDER, path[6:])):
            return self.out(read_file(PAGE_FOLDER, path[6:]), KINDS[path.rsplit('.', 1)[1]])
        if path.startswith('/films/'):
            return self.film(path[7:])
        if path == '/net':
            return self.out(control.net.show())
        if path in ('/net/wifi.png', '/net/page.png'):
            return self.code_picture(wifi='wifi' in path)
        if path == '/removed':
            return self.out(control.records.photos(control.batch_id))
        if path.startswith('/removed/'):
            photo = control.records.photo(control.batch_id, path[9:])
            return self.out(photo, 'image/jpeg') if photo is not None else self.out(dict(error='no photo'), code=404)
        if path == '/teach':
            return self.lesson()
        if path.startswith('/teach/'):
            return self.lesson_photo(path[7:])
        if path.startswith('/drop/'):                      # /drop/3A: what camera A saw of bean 3
            photo = next((photos.get(path[-1]) for told, photos in control.drops if str(told['n']) == path[6:-1]), None)
            return self.out(photo, 'image/jpeg') if photo else self.out(dict(error='no photo'), code=404)
        if path == '/inter.woff2':
            return self.out(read_file(PAGE_FOLDER, 'inter.woff2'), 'font/woff2')
        if path in ('/wall_bright.jpg', '/wall_dark.jpg'):
            return self.out(read_file(PAGE_FOLDER, path[1:]), 'image/jpeg')
        if path in ('/app/raus.png', '/app/ladn.png', '/app/raus.json', '/app/ladn.json'):        # the app on the home screen of a phone
            return self.out(read_file(PAGE_FOLDER, path[1:]), 'image/png' if path.endswith('.png') else 'application/json')
        if path == '/ladn.png':
            return self.out(read_file(PAGE_FOLDER, 'ladn.png'), 'image/png')
        if path == '/air':                                 # it then comes with /state for a few seconds
            control.eye.want_air()
            return self.out({})
        if path in ('/cam/A', '/cam/B'):
            control.eye.want(bright='bright=1' in self.path.partition('?')[2].split('&'))
            picture = control.picture(path[-1])
            return self.out(picture, 'image/jpeg') if picture else self.out(b'', code=204)
        self.out(dict(error='unknown'), code=404)

    def packed(self, batch):
        """The collected data of one batch as a zip file. It is sent while it is made, however large it is."""
        collected = self.control.collected
        folder = collected.path(batch)
        if not folder or not os.path.isdir(folder) or batch == self.control.batch_id and self.control.busy():
            return self.out(dict(error='no data'), code=404)
        self.close_connection = True                       # the length is not known before the end
        self.send_response(200)
        self.send_header('Content-Type', 'application/zip')
        self.send_header('Content-Disposition', f'attachment; filename="raus_{batch}.zip"')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Connection', 'close')
        self.end_headers()
        self.control.sending += 1
        try:
            collected.pack(batch, self.wfile)
        finally:
            self.control.sending -= 1
            self.control.touched = time.monotonic()

    def code_picture(self, wifi):
        """The QR codes of the machine's own Wi-Fi: one to join it, one that opens its page."""
        spot = self.control.net.spot
        if not spot:
            return self.out(dict(error='no code'), code=404)
        text = system.wifi_code(spot['ssid'], spot['password']) if wifi else spot['url']
        self.out(system.qr(text), 'image/png')

    def lesson(self):
        """The beans that are being taught, from dark to pale."""
        lesson = self.control.lesson
        return self.out(lesson.show()) if lesson and lesson.sorted else self.out(dict(error='no photos'), code=404)

    def lesson_photo(self, number):
        lesson = self.control.lesson
        photo = lesson and lesson.sorted and number.isdigit() and int(number) < len(lesson.beans) and lesson.beans[int(number)][3]
        return self.out(photo, 'image/jpeg') if photo else self.out(dict(error='no photo'), code=404)

    def film(self, name):
        """The short films of the guided setup. Phones ask for them in pieces."""
        path = os.path.join(PAGE_FOLDER, 'films', name)
        if not name.replace('_', '').replace('.mp4', '').isalnum() or not os.path.exists(path):
            return self.out(dict(error='unknown'), code=404)
        size = os.path.getsize(path)
        first, last = 0, size - 1
        wanted = self.headers.get('Range', '')
        try:
            if wanted.startswith('bytes=') and ',' not in wanted:
                begin, end = wanted[6:].split('-')
                if begin:
                    first, last = int(begin), min(last, int(end)) if end else last
                else:                                      # "the last so many bytes"
                    first = max(0, size - int(end))
        except ValueError:
            wanted = ''
        if first > last:
            return self.out(dict(error='range'), code=416)
        self.send_response(206 if wanted else 200)
        self.send_header('Content-Type', 'video/mp4')
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Length', str(last - first + 1))
        self.send_header('Cache-Control', 'max-age=86400')
        if wanted:
            self.send_header('Content-Range', f'bytes {first}-{last}/{size}')
        self.end_headers()
        with open(path, 'rb') as f:                        # only the piece that was asked for is read
            f.seek(first)
            self.wfile.write(f.read(last - first + 1))

    # ---- what the page asks for
    def do_POST(self):
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= LONGEST_WISH:
            self.close_connection = True
            return self.out(dict(error='too long'), code=413)
        body = self.rfile.read(length)
        origin = self.headers.get('Origin')
        from_elsewhere = origin and origin.split('//')[-1] != self.headers.get('Host')
        if not self.here() or from_elsewhere or self.headers.get('Content-Type') != 'application/json':
            return self.out(dict(error='not allowed'), code=403)
        try:
            wish = json.loads(body or b'{}')
            if self.path != '/screen' or wish.get('on') is True:           # the screen goes dark by itself
                self.control.touched = time.monotonic()
            if self.path.startswith('/link/'):
                answer, code = pass_on('POST', self.path, body)
                return self.out(answer, code=code)
            if self.path == '/start' and wish.get('job') in JOBS:
                return self.start(wish)
            if self.path[:1] != '/' or self.path[1:] not in WISHES:
                return self.out(dict(error='unknown'), code=404)
            self.out(dict(error=getattr(self, 'wish_' + self.path[1:])(wish)))
        except Unknown:
            self.out(dict(error='unknown'), code=404)
        except Exception as error:
            self.out(dict(error=str(error)), code=400)

    def start(self, wish):
        control = self.control
        why_not = control.start(wish['job'], batch=wish.get('batch'), id=wish.get('id'), by=wish.get('by'), use=wish.get('use'),
                                profile=wish.get('profile'), name=wish.get('name'), force=wish.get('force'))
        self.out(dict(error=WHY.get(why_not), code=why_not, batch=None if why_not else control.batch_id))

    # One method for every wish in WISHES. It returns None, or the reason why the wish was not done.
    def wish_stop(self, wish):
        self.control.stop()

    def wish_answer(self, wish):
        self.control.answer(wish.get('question'))

    def wish_settings(self, wish):
        return self.control.settings(wish)

    def wish_trays(self, wish):
        self.control.set_trays(wish['v'])

    def wish_used(self, wish):
        """Somebody touches a page without asking for anything. do_POST has noted it."""

    def wish_test(self, wish):
        return self.control.test(wish)

    def wish_profile(self, wish):
        return self.control.profile(wish)

    def wish_setup(self, wish):
        self.control.setup(wish)

    def wish_power(self, wish):
        self.control.screen.on()
        self.control.power(wish.get('again') is True)

    def wish_prefs(self, wish):
        self.control.prefer(wish)

    def wish_screen(self, wish):
        control = self.control
        if wish.get('on') is True:
            control.screen.on()
        elif not control.busy() and not control.question:
            control.screen.off()

    def wish_net(self, wish):
        control = self.control
        if control.busy() and wish.get('do') != 'clear':
            return 'Wait until the machine has finished.'
        try:
            control.net.ask(wish)
        except system.Trouble as trouble:
            return str(trouble)

    def wish_taught(self, wish):
        return self.control.taught(wish)

    def wish_choose(self, wish):
        profiles = self.control.profiles
        if not profiles.get(wish.get('id')):
            return WHY['unknown_profile']
        profiles.choose(wish['id'])

    def wish_collected(self, wish):
        """The button that deletes the collected data."""
        if wish.get('delete') != 'all':
            raise Unknown()
        self.control.forget_data()

    def wish_checked(self, wish):
        """What the owner counted in the two boxes of one batch."""
        return self.control.collected.check(wish.get('batch'), wish)

    def wish_pretend(self, wish):
        """Only the pretend machine: what is in its hopper."""
        if not self.control.virtual or wish.get('roast') not in ('light', 'medium', 'dark'):
            raise Unknown()
        self.control.roast = wish['roast']



def serve(control):
    """The server for the control page. Call serve_forever() on it."""
    Page.control = control
    ThreadingHTTPServer.allow_reuse_address = os.name != 'nt'
    server = ThreadingHTTPServer(('127.0.0.1', PORT), Page)
    server.daemon_threads = True
    return server
