"""Wi-Fi and switching off, with the tools of Raspberry Pi OS itself (nmcli and systemctl), as the normal user."""
import os
import re
import subprocess
import time


class Trouble(Exception):
    """Why the Wi-Fi, or switching off, did not work. The text is for the owner."""


def fields(line):
    """One line of `nmcli -t`: fields with ':' between them, and '\\:' for a real colon."""
    return [re.sub(r'\\(.)', r'\1', field) for field in re.split(r'(?<!\\)(?:\\\\)*:', line)]


def clean(ssid, password):
    """Name and password of a Wi-Fi as text, or Trouble if they cannot be right."""
    ssid, password = str(ssid or ''), str(password or '')
    if not 1 <= len(ssid.encode()) <= 32 or re.search(r'[\x00-\x1f\x7f]', ssid):
        raise Trouble('Choose a Wi-Fi first.')
    if password and (not 8 <= len(password.encode()) <= 63 or re.search(r'[\x00-\x1f\x7f]', password)):
        raise Trouble('A Wi-Fi password has 8 to 63 characters.')
    return ssid, password


class RaspberryPi:
    """The real thing."""
    NEW, GOOD, OWN = 'raus-wifi-new', 'raus-wifi', 'raus-setup'      # the names of our connections in NetworkManager

    def run(self, *arguments, give=None, wait=30, must=True):
        """Runs nmcli and returns what it prints. give: text for its input. must: an error is Trouble."""
        try:
            result = subprocess.run(['nmcli', *arguments], input=give, capture_output=True, text=True, timeout=wait,
                                    env=dict(os.environ, LC_ALL='C.UTF-8'))
        except FileNotFoundError:
            raise Trouble('This Pi has no NetworkManager. Set the Wi-Fi up in Raspberry Pi OS.')
        except subprocess.TimeoutExpired:
            raise Trouble('The Wi-Fi does not answer.')
        if must and result.returncode:
            raise Trouble('The Wi-Fi of the Pi refused this. ' + (result.stderr.strip().splitlines() or [''])[-1][:160])
        return result.stdout

    def device(self):
        """The Wi-Fi of this Pi: (its name, its state)."""
        for line in self.run('-t', '-f', 'DEVICE,TYPE,STATE', 'device').splitlines():
            device = fields(line)
            if len(device) > 2 and device[1] == 'wifi':
                return device[0], device[2]
        raise Trouble('No Wi-Fi was found on this Pi.')

    def now(self):
        """How the Pi is connected at the moment."""
        connected = dict(ssid=None, signal=None, wired=False, addresses=self.addresses())
        for line in self.run('-t', '-f', 'TYPE,STATE,CONNECTION', 'device').splitlines():
            device = fields(line)
            if device[0] == 'ethernet' and device[1] == 'connected':
                connected['wired'] = True
        for line in self.run('-t', '-f', 'ACTIVE,SSID,SIGNAL', 'device', 'wifi', 'list', '--rescan', 'no', must=False).splitlines():
            network = fields(line)
            if network[0] == 'yes':
                connected['ssid'] = network[1]
                connected['signal'] = int(network[2] or 0) if len(network) > 2 else None      # 0 to 100
        return connected

    def addresses(self):
        """The addresses of this Pi in the networks it is in, by Wi-Fi and by cable."""
        found, kind = [], None
        for line in self.run('-t', '-f', 'GENERAL.TYPE,IP4.ADDRESS', 'device', 'show', must=False).splitlines():
            name, *value = fields(line)
            if name == 'GENERAL.TYPE':
                kind = value[0]
            elif name.startswith('IP4.ADDRESS') and kind in ('wifi', 'ethernet'):
                found.append(value[0].split('/')[0])
        return found

    def scan(self):
        """The networks around, each once, the strongest first."""
        device, state = self.device()
        if state == 'unavailable':
            raise Trouble('The Wi-Fi is switched off. Set the Wi-Fi country in Raspberry Pi OS.')
        best = {}
        found = self.run('-t', '-f', 'SSID,SIGNAL,SECURITY', 'device', 'wifi', 'list', 'ifname', device, '--rescan', 'yes')
        for line in found.splitlines():
            network = fields(line)
            if len(network) > 2 and network[0] and int(network[1] or 0) > best.get(network[0], dict(signal=-1))['signal']:
                best[network[0]] = dict(ssid=network[0], signal=int(network[1] or 0), open=network[2] in ('', '--'),
                                        company='802.1X' in network[2])
        return sorted(best.values(), key=lambda network: -network['signal'])

    def join(self, ssid, password, hidden=False):
        """A new connection is tried first. The old one stays until the new one works."""
        device, _ = self.device()
        active = map(fields, self.run('-t', '-f', 'NAME,TYPE,DEVICE', 'connection', 'show', '--active').splitlines())
        old = next((c[0] for c in active if len(c) > 2 and c[2] == device and c[0] != self.OWN), None)
        self.run('connection', 'delete', self.NEW, must=False)
        commands = ['set 802-11-wireless.ssid ' + ssid]
        if hidden:
            commands.append('set 802-11-wireless.hidden yes')
        if password:
            commands += ['set 802-11-wireless-security.key-mgmt wpa-psk', 'set 802-11-wireless-security.psk ' + password]
        commands += ['save persistent', 'quit']
        # through the input, so that the password never stands in the list of running programs
        self.run('connection', 'edit', 'type', 'wifi', 'con-name', self.NEW, give='\n'.join(commands) + '\n')
        try:
            self.run('--wait', '40', 'connection', 'up', self.NEW, 'ifname', device, wait=50)
        except Trouble:
            self.run('connection', 'delete', self.NEW, must=False)
            if old:
                self.run('--wait', '20', 'connection', 'up', old, must=False)
            raise Trouble(f'Could not connect to “{ssid}”. ' + ('Is the password right?' if password else 'Does it need a password?'))
        self.run('connection', 'delete', self.GOOD, must=False)
        self.run('connection', 'modify', self.NEW, 'connection.id', self.GOOD, 'connection.autoconnect-priority', '10')

    def open(self, ssid, password):
        """Opens the machine's own Wi-Fi. Returns the address of the Pi in it."""
        device, _ = self.device()
        self.close()
        try:
            self.run('device', 'wifi', 'hotspot', 'ifname', device, 'con-name', self.OWN, 'ssid', ssid, 'password', password, wait=40)
            self.run('connection', 'modify', self.OWN, 'connection.autoconnect', 'no')
            for line in self.run('-t', '-f', 'IP4.ADDRESS', 'device', 'show', device).splitlines():
                return fields(line)[1].split('/')[0]
        except Exception:
            self.close()                                   # nothing half-open stays behind
            raise
        return '10.42.0.1'

    def close(self):
        self.run('connection', 'delete', self.OWN, must=False)

    def leads(self):
        """install.sh made every web address lead to the Pi while its own Wi-Fi is on."""
        return os.path.exists('/etc/NetworkManager/dnsmasq-shared.d/50-raus.conf')

    def off(self, again=False):
        """Switches the Pi off, or starts it again."""
        result = subprocess.run(['systemctl', 'reboot' if again else 'poweroff'], capture_output=True, text=True, timeout=20)
        if result.returncode:
            raise Trouble('The Pi did not allow this. Use the menu of Raspberry Pi OS.')


class PretendPi:
    """For trying it out on a PC: the right password is coffee123."""
    AROUND = [('Roastery', 86, 0), ('Guest', 71, 1), ('Kaffe & Bröd', 48, 0), ('Neighbour_5G', 23, 0)]      # name, signal, open

    def __init__(self):
        self.ssid = 'Roastery'
        self.log = []

    def now(self):
        return dict(ssid=self.ssid, signal=next((signal for name, signal, _ in self.AROUND if name == self.ssid), None), wired=False, addresses=['192.168.1.50'] if self.ssid else [])

    def scan(self):
        time.sleep(0.8)
        return [dict(ssid=name, signal=signal, open=bool(is_open), company=False) for name, signal, is_open in self.AROUND]

    def join(self, ssid, password, hidden=False):
        time.sleep(2)
        is_open = next((is_open for name, _, is_open in self.AROUND if name == ssid), 0)
        if not is_open and password != 'coffee123':
            raise Trouble(f'Could not connect to “{ssid}”. Is the password right?')
        self.ssid = ssid

    def leads(self):
        return False

    def open(self, ssid, password):
        time.sleep(0.6)
        self.ssid = None
        return '127.0.0.1'

    def close(self):
        self.ssid = self.ssid or 'Roastery'

    def off(self, again=False):
        self.log.append('restart' if again else 'off')
