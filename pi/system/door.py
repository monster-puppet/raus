"""What a phone sees in the machine's own small Wi-Fi: one page for the Wi-Fi password, and a sign that leads to it."""
import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler

from where import PAGE_FOLDER
from .wifi import Trouble, clean


class Sign(BaseHTTPRequestHandler):
    """Answers every web address in the machine's own Wi-Fi with: the page is over there.

    A phone that has just joined tests if there is internet, lands here, and opens the page by itself.
    """
    url = ''
    timeout = 10

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(302)
        self.send_header('Location', self.url)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', '0')
        self.end_headers()

    do_HEAD = do_POST = do_GET


class Door(BaseHTTPRequestHandler):
    """One page, and only with the key from the QR code in its address."""
    net = None                         # the Net that opened this door
    key = ''
    timeout = 20

    def log_message(self, *args):
        pass

    def out(self, body, kind='application/json', code=200):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        for name, value in (('Content-Type', kind), ('Content-Length', str(len(body))), ('Cache-Control', 'no-store'),
                            ('X-Frame-Options', 'DENY'), ('Referrer-Policy', 'no-referrer')):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def wanted(self):
        """What is asked for behind the key: '' for the page itself. False if the key is wrong."""
        parts = self.path.split('?')[0].strip('/').split('/')
        return secrets.compare_digest(parts[0].encode(), self.key.encode()) and '/'.join(parts[1:])

    def file(self, name, kind):
        with open(os.path.join(PAGE_FOLDER, name), 'rb') as f:
            return self.out(f.read(), kind)

    def do_GET(self):
        wanted = self.wanted()
        if wanted is False:
            return self.out(b'Scan the code on the machine.', 'text/plain', 404)
        if self.net.spot:
            self.net.spot['joined'] = True                 # the touchscreen shows that the phone has arrived
        if wanted == '':
            return self.file('wifi.html', 'text/html; charset=utf-8')
        if wanted == 'list':
            return self.out([network for network in self.net.list if not network['company']])
        if wanted == 'inter.woff2':
            return self.file('inter.woff2', 'font/woff2')
        self.out(dict(error='unknown'), code=404)

    def do_POST(self):
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            self.close_connection = True
            return self.out(dict(error='not allowed'), code=403)
        body = self.rfile.read(max(0, min(length, 2000)))
        origin = self.headers.get('Origin')
        from_elsewhere = origin and origin.split('//')[-1] != self.headers.get('Host')
        if self.wanted() != '' or length > 2000 or self.headers.get('Content-Type') != 'application/json' or from_elsewhere:
            return self.out(dict(error='not allowed'), code=403)
        try:
            wish = json.loads(body)
            ssid, password = clean(wish.get('ssid'), wish.get('password'))
        except Trouble as trouble:
            return self.out(dict(error=str(trouble)), code=400)
        except (ValueError, AttributeError):
            return self.out(dict(error='not allowed'), code=400)
        self.out(dict(error=None))
        hidden = wish.get('hidden') is True

        def later():
            try:
                self.net.join(ssid, password, hidden)
            except Trouble as trouble:
                self.net.error = str(trouble)

        threading.Timer(1.5, later).start()                # let the answer reach the phone before its connection ends
