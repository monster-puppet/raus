"""The Wi-Fi of the machine, as the control page uses it: one task at a time, in the background."""
import os
import secrets
import threading
import time
from http.server import ThreadingHTTPServer

from .door import Door, Sign
from .wifi import PretendPi, RaspberryPi, Trouble, clean

PORT = int(os.environ.get('RAUS_NET_PORT', '8645'))        # the page for the phone, in the machine's own Wi-Fi
SIGN_PORT = int(os.environ.get('RAUS_SIGN_PORT', '80'))    # where a phone looks for the internet


class Net:
    """The page sends a wish with ask() and reads with show() how far it is."""
    MINUTES = 5                        # so long the machine's own Wi-Fi stays open

    def __init__(self, virtual=False):
        self.pi = PretendPi() if virtual else RaspberryPi()
        self.list = []                 # the networks of the last scan
        self.work = None               # what is being done now: 'scan', 'join', 'spot' or 'stop'
        self.error = None
        self.done = None               # the name of the Wi-Fi that was joined
        self.spot = None               # the machine's own Wi-Fi while it is open: dict(ssid, password, url, joined, itself, end)
        self._lock = threading.Lock()
        self._door = self._sign = None
        self._seen = (0, None)         # when the Pi was last asked how it is connected, and its answer

    def show(self):
        if not self.work and not self.spot and time.time() - self._seen[0] > 4:
            try:
                self._seen = (time.time(), self.pi.now())
            except Trouble as trouble:
                self._seen = (time.time(), dict(ssid=None, wired=False, why=str(trouble)))
        spot = self.spot
        return dict(now=self._seen[1], list=self.list, work=self.work, error=self.error, done=self.done,
                    spot=spot and dict(ssid=spot['ssid'], password=spot['password'], url=spot['url'], joined=spot['joined'],
                                       itself=spot['itself'], left=max(0, int(spot['end'] - time.monotonic()))))

    def ask(self, wish):
        what = wish.get('do')
        if what == 'scan':
            self.scan()
        elif what == 'join':
            self.join(wish.get('ssid'), wish.get('password'), wish.get('hidden') is True)
        elif what == 'phone':
            self.phone()
        elif what == 'stop':
            self.stop()
        elif what == 'clear':
            self.error = self.done = None
        else:
            raise Trouble('Unknown.')

    def _start(self, name, task):
        with self._lock:
            if self.work:
                raise Trouble('Just a moment, still working on the Wi-Fi.')
            self.work, self.error, self.done = name, None, None

        def run():
            try:
                task()
            except Trouble as trouble:
                self.error = str(trouble)
            except Exception as error:
                self.error = 'The Wi-Fi could not be changed.'
                print('wifi:', type(error).__name__, flush=True)
            finally:
                self.work = None
                self._seen = (0, self._seen[1])            # ask the Pi again how it is connected

        threading.Thread(target=run, daemon=True).start()

    def scan(self):
        def task():
            self.list = self.pi.scan()
        self._start('scan', task)

    def join(self, ssid, password, hidden=False):
        ssid, password = clean(ssid, password)

        def task():
            self._close_spot()
            self.pi.join(ssid, password, hidden)
            self.done = ssid
        self._start('join', task)

    def phone(self):
        """Opens the machine's own Wi-Fi, with a page for the phone."""
        self._start('spot', self._open_spot)

    def stop(self):
        self._start('stop', self._close_spot)

    def _open_spot(self):
        self._close_spot()
        try:
            self.list = self.pi.scan() or self.list        # first: it cannot look around while its own Wi-Fi is on
        except Trouble:
            pass
        ssid = 'RAUS-' + ''.join(secrets.choice('23456789ABCDEFGHJKLMNPQRSTUVWXYZ') for _ in range(4))
        password = ''.join(secrets.choice('23456789abcdefghjkmnpqrstuvwxyz') for _ in range(10))
        key = secrets.token_urlsafe(12)
        address = self.pi.open(ssid, password)
        try:
            self._door = self._serve(address, PORT, type('Door', (Door,), dict(net=self, key=key)))
        except OSError:
            self.pi.close()
            raise Trouble('The page for the phone could not be opened. Try again.')
        url = (os.environ.get('RAUS_NET_URL') or f'http://{address}:{PORT}') + '/' + key
        self.spot = spot = dict(ssid=ssid, password=password, url=url, joined=False, itself=False,
                                end=time.monotonic() + self.MINUTES * 60)
        if self.pi.leads():                                # then the phone opens the page by itself
            try:
                self._sign = self._serve(address, SIGN_PORT, type('Sign', (Sign,), dict(url=url)))
                spot['itself'] = True
            except OSError:
                self._sign = None
        threading.Thread(target=self._close_later, args=(spot,), daemon=True).start()

    def _close_later(self, spot):
        """Closes this own Wi-Fi when its time is up."""
        time.sleep(max(0.0, spot['end'] - time.monotonic()))
        while self.spot is spot:
            try:
                self.stop()
            except Trouble:                                # the Wi-Fi is busy just now: then a moment later
                pass
            time.sleep(1)

    @staticmethod
    def _serve(address, port, handler):
        server = ThreadingHTTPServer((address, port), handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    def _close_spot(self):
        for server in (self._door, self._sign):
            if server:
                server.shutdown()
                server.server_close()
        self._door = self._sign = None
        if self.spot:
            self.spot = None
            self.pi.close()
