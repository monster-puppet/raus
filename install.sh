#!/bin/bash
# Sets up a fresh Raspberry Pi 5 as a RAUS machine. On the Pi, open a terminal and paste:
#   curl -fsSL https://github.com/monster-puppet/raus/releases/latest/download/install.sh | bash
# It may be run again at any time. Beans, settings and results stay.
set -euo pipefail
main() {
KEY='SQUh96f4JXfTqARLcpVtBQX+5gLqG+wBf89BaVAcK80='
HOME_URL="${RAUS_URL:-https://github.com/monster-puppet/raus/releases/latest/download}"
UF2='https://micropython.org/resources/firmware/RPI_PICO-20260824-v1.29.0.uf2'
UF2_SHA='e1160e602e277d85920adb5fe741435edccba9ba6ecadc85fdab75252eeff4e9'
TEST="${RAUS_TEST:-}"                                       # for the automatic tests: no real Pi there
say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
note() { printf '  %s\n' "$*"; }
stop() { printf '\n\033[1;31m%s\033[0m\n' "$*" >&2; exit 1; }
answer() { local a=''; if [ -r /dev/tty ] && [ -z "$TEST" ]; then read -r -p "  $1 " a < /dev/tty || true; fi; printf '%s' "$a"; }

say 'RAUS: setting up this Raspberry Pi'
[ "$(id -u)" -ne 0 ] || stop 'Please run this as your normal user, without sudo in front.'
command -v sudo > /dev/null || stop 'This user cannot install programs.'
if [ -z "$TEST" ]; then
  grep -q 'Raspberry Pi 5' /proc/device-tree/model 2> /dev/null || stop 'This is made for a Raspberry Pi 5.'
  [ "$(dpkg --print-architecture)" = arm64 ] || stop 'Please use the 64-bit version of Raspberry Pi OS.'
  command -v labwc > /dev/null || command -v startx > /dev/null || stop 'Please use Raspberry Pi OS with desktop, not the Lite version.'
fi
note 'It installs programs and changes a few settings of this Pi:'
note '- cameras, Wi-Fi, switching off and the Pico may be used by your user'
note '- the desktop opens without a password, and the machine page starts by itself, full screen'
note '- programs of normal users may open web pages on port 80 (for setting up Wi-Fi with a phone)'
sudo -v || stop 'Without your password it cannot install anything.'

say '1. Programs'
sudo apt-get update -qq
P='python3-opencv python3-serial python3-aiohttp python3-cryptography network-manager'
[ -n "$TEST" ] || P="$P python3-picamera2"
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq $P > /dev/null
for p in wlopm chromium; do sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$p" > /dev/null 2>&1 || note "$p is not available, going on without it"; done

say '2. RAUS software'
T="$(mktemp -d)"; trap 'rm -r "$T"' EXIT
curl -fsSL "$HOME_URL/update.json" -o "$T/update.json" && curl -fsSL "$HOME_URL/update.json.sig" -o "$T/sig" || stop 'The software could not be downloaded. Is the Pi online?'
F="$(python3 - "$T" "$KEY" <<'PY'
import base64, json, re, sys
from cryptography.hazmat.primitives.asymmetric import ed25519
d = sys.argv[1]; raw = open(d + '/update.json', 'rb').read()
try: ed25519.Ed25519PublicKey.from_public_bytes(base64.b64decode(sys.argv[2])).verify(base64.b64decode(open(d + '/sig').read()), b'raus-update-v1\n' + raw)
except Exception: sys.exit(1)
f = json.loads(raw)['file']; assert re.fullmatch(r'raus-\d+\.\d+\.\d+\.zip', f); print(f)
PY
)" || stop 'The download is not signed by RAUS. Nothing was installed.'
curl -fsSL "$HOME_URL/$F" -o "$T/raus.zip"
python3 - "$T" <<'PY' || stop 'The download is damaged. Please try again.'
import hashlib, json, os, sys, zipfile
d = sys.argv[1]; m = json.load(open(d + '/update.json')); b = open(d + '/raus.zip', 'rb').read()
if len(b) != m['size'] or hashlib.sha256(b).hexdigest() != m['sha256']: sys.exit(1)
z = zipfile.ZipFile(d + '/raus.zip')
if any(n.startswith('/') or '..' in n.split('/') or '\\' in n for n in z.namelist()): sys.exit(1)
z.extractall(d + '/new')
PY
[ -f "$T/new/launch.py" ] || stop 'This version cannot be installed this way.'
if [ -d "$HOME/raus" ]; then
  mkdir -p "$HOME/.raus"
  for f in calibration.json batches.csv; do if [ -f "$HOME/raus/pi/$f" ] && [ ! -f "$HOME/.raus/$f" ]; then cp "$HOME/raus/pi/$f" "$HOME/.raus/$f"; fi; done
  O="$HOME/raus_before_$(date +%Y%m%d_%H%M%S)"; mv "$HOME/raus" "$O"; note "The old folder is kept as $O"
fi
mv "$T/new" "$HOME/raus"; note "Version $(cat "$HOME/raus/VERSION")"

say '3. Settings of the Pi'
for g in video input dialout netdev; do if getent group "$g" > /dev/null; then sudo usermod -aG "$g" "$USER"; fi; done
sudo install -d /etc/polkit-1/rules.d /etc/NetworkManager/dnsmasq-shared.d
sudo tee /etc/polkit-1/rules.d/50-raus.rules > /dev/null <<RULES
// RAUS: this user may change the Wi-Fi and switch the Pi off, without a password
polkit.addRule(function(action, subject) {
  if (subject.user == "$USER" && (action.id.indexOf("org.freedesktop.NetworkManager.") == 0 ||
      ["org.freedesktop.login1.power-off", "org.freedesktop.login1.power-off-multiple-sessions", "org.freedesktop.login1.reboot", "org.freedesktop.login1.reboot-multiple-sessions"].indexOf(action.id) >= 0))
    return polkit.Result.YES;
});
RULES
# only while the machine opens its own small Wi-Fi: every web address leads to the machine, so the phone opens its page by itself
echo 'address=/#/10.42.0.1' | sudo tee /etc/NetworkManager/dnsmasq-shared.d/50-raus.conf > /dev/null
echo 'net.ipv4.ip_unprivileged_port_start=80' | sudo tee /etc/sysctl.d/50-raus.conf > /dev/null
sudo sysctl -q -p /etc/sysctl.d/50-raus.conf 2> /dev/null || note 'Port 80 will be ready after a restart'
if command -v raspi-config > /dev/null; then
  if [ -z "$(sudo raspi-config nonint get_wifi_country 2> /dev/null || true)" ]; then
    C="$(answer 'In which country is the Pi? Two letters, for example SE:' | tr '[:lower:]' '[:upper:]')"; [[ "$C" =~ ^[A-Z]{2}$ ]] || C=SE
    sudo raspi-config nonint do_wifi_country "$C" || note 'The Wi-Fi country could not be set'
  fi
  sudo raspi-config nonint do_boot_behaviour B4 || note 'Please switch on automatic login in the settings of the Pi'
  sudo raspi-config nonint do_blanking 1 || true                # RAUS has its own standby
fi

say '4. The Pico'
if [ -z "$TEST" ]; then python3 "$HOME/raus/pico_first.py" "$UF2" "$UF2_SHA" || note 'You can run this installer again later to set up the Pico.'; else note 'skipped in the test'; fi

say '5. Starting by itself'
python3 "$HOME/raus/launch.py" install

say 'Done.'
note 'After a restart, the guided setup opens on the touchscreen.'
if [ -z "$TEST" ] && [ "$(answer 'Restart now? (y/n)')" = y ]; then sudo reboot; fi
}
main "$@"
